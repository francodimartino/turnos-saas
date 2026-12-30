"""Anticipación máxima de reserva contra Postgres real como `dashboard_service` (grants, RLS y trigger de la base),
con dos negocios: la lectura única del dominio (clave ausente, valor guardado por el owner, un 30.0 que la base
acepta), el aislamiento entre negocios, el permiso de owner y los casos de borde, sin ningún 500."""

import asyncio
import json
import uuid
from contextlib import asynccontextmanager

import pytest
from turnos_dominio.limites import (
    CODIGO_NEGOCIO_INEXISTENTE,
    AnticipacionMaximaNoDisponible,
    anticipacion_maxima_dias,
)

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from dashboard_backend.tests.soporte import ORIGEN, app_de_prueba, http, token  # noqa: E402

CLAVE = "booking_max_advance_days"


class _PoolDeVarias:
    """Pool mínimo con conexiones reales distintas: lo que hace falta para pedidos realmente simultáneos."""

    def __init__(self, conns):
        self._libres: asyncio.Queue = asyncio.Queue()
        for c in conns:
            self._libres.put_nowait(c)

    @asynccontextmanager
    async def acquire(self):
        conn = await self._libres.get()
        try:
            yield conn
        finally:
            self._libres.put_nowait(conn)


async def _borrar(conn, sql, *args):
    """DELETE de limpieza sin triggers ni FKs (las invariantes de último owner las frenarían)."""
    await conn.execute("set session_replication_role = replica")
    try:
        await conn.execute(sql, *args)
    finally:
        await conn.execute("set session_replication_role = origin")


@pytest.fixture
async def escenario(db_superuser):
    """Dos negocios activos, cada uno con su owner, y un empleado de `a` con permiso de agenda pero sin ser owner."""
    sufijo = uuid.uuid4().hex[:8]
    tenants = {"a": uuid.uuid4(), "b": uuid.uuid4()}
    usuarios = {"a": uuid.uuid4(), "b": uuid.uuid4(), "empleado": uuid.uuid4()}
    for n, t in tenants.items():
        await db_superuser.execute(
            "insert into public.tenants (id, name, slug) values ($1, $2, $3)", t, n.upper(), f"it-antic-{n}-{sufijo}"
        )
    for n, (tenant, es_owner) in {"a": ("a", True), "b": ("b", True), "empleado": ("a", False)}.items():
        await db_superuser.execute(
            "insert into auth.users (id, email) values ($1, $2)", usuarios[n], f"{usuarios[n].hex[:12]}@prueba.invalid"
        )
        fila = await db_superuser.fetchval(
            "insert into public.tenant_users (tenant_id, auth_user_id, is_owner, aceptada_at) "
            "values ($1, $2, $3, now()) returning id",
            tenants[tenant],
            usuarios[n],
            es_owner,
        )
        if not es_owner:
            await db_superuser.execute(
                "insert into public.tenant_user_permissions (tenant_user_id, permission_key) "
                "values ($1, 'manage_schedule')",
                fila,
            )
    try:
        yield {"tenant": tenants, "usuario": usuarios}
    finally:
        ids = list(tenants.values())
        await _borrar(db_superuser, "delete from public.audit_log where tenant_id = any($1::uuid[])", ids)
        await _borrar(db_superuser, "delete from public.tenant_user_permissions where tenant_id = any($1::uuid[])", ids)
        await _borrar(db_superuser, "delete from public.tenant_users where tenant_id = any($1::uuid[])", ids)
        await _borrar(db_superuser, "delete from public.tenants where id = any($1::uuid[])", ids)
        await _borrar(db_superuser, "delete from auth.users where id = any($1::uuid[])", list(usuarios.values()))


@pytest.fixture
async def app(conectar_como):
    conns = [await conectar_como("dashboard_service") for _ in range(2)]
    app, _, _ = app_de_prueba(pool=_PoolDeVarias(conns))
    return app


class _Cliente:
    def __init__(self, app, escenario, tenant, usuario, *, es_owner):
        self._http = http(app)
        self.tenant = escenario["tenant"][tenant]
        extra = {"is_owner": True, "aal": "aal2"} if es_owner else {}
        self._headers = {
            "Origin": ORIGEN,
            "Cookie": "__Host-dash_acceso="
            + token(user_id=escenario["usuario"][usuario], tenant_id=self.tenant, **extra),
        }

    async def __call__(self, metodo, ruta, cuerpo=None):
        return await self._http.request(metodo, ruta, json=cuerpo, headers=self._headers)

    async def fijar(self, valor):
        return await self("PATCH", "/local/settings", {"settings": {CLAVE: valor}})


@pytest.fixture
def a(app, escenario):
    return _Cliente(app, escenario, "a", "a", es_owner=True)


@pytest.fixture
def b(app, escenario):
    return _Cliente(app, escenario, "b", "b", es_owner=True)


@pytest.fixture
def empleado(app, escenario):
    return _Cliente(app, escenario, "a", "empleado", es_owner=False)


async def _guardado(db, tenant):
    return await db.fetchval("select settings ->> $2 from public.tenants where id = $1", tenant, CLAVE)


async def test_clave_ausente_rige_el_default_de_90(a, db_superuser):
    assert await anticipacion_maxima_dias(db_superuser, a.tenant) == 90
    lectura = await a("GET", "/local/settings")
    assert lectura.status_code == 200, lectura.text
    assert lectura.json()["settings"][CLAVE] == 90
    assert await _guardado(db_superuser, a.tenant) is None  # el default no se guarda


async def test_el_valor_guardado_por_el_owner_lo_lee_el_dominio_y_el_panel(a, db_superuser):
    r = await a.fijar(45)
    assert r.status_code == 200, r.text
    assert r.json()["settings"][CLAVE] == 45
    assert await anticipacion_maxima_dias(db_superuser, a.tenant) == 45
    assert (await a("GET", "/local/settings")).json()["settings"][CLAVE] == 45


async def test_dos_negocios_con_valores_distintos_no_se_pisan(a, b, db_superuser):
    assert (await a.fijar(10)).status_code == 200
    assert await anticipacion_maxima_dias(db_superuser, b.tenant) == 90
    assert (await b.fijar(200)).status_code == 200
    assert await anticipacion_maxima_dias(db_superuser, a.tenant) == 10
    assert await anticipacion_maxima_dias(db_superuser, b.tenant) == 200
    assert (await a.fijar(None)).status_code == 200
    assert await anticipacion_maxima_dias(db_superuser, a.tenant) == 90
    assert await anticipacion_maxima_dias(db_superuser, b.tenant) == 200
    assert (await b("GET", "/local/settings")).json()["settings"][CLAVE] == 200


@pytest.mark.parametrize("guardado", ["30.0", "30.00"])
async def test_un_decimal_entero_guardado_se_interpreta_como_entero(a, db_superuser, guardado):
    # La base acepta 30.0 (es entero); no puede caer al default por la forma en que se guardó.
    await db_superuser.execute(
        "update public.tenants set settings = settings || $2::jsonb where id = $1",
        a.tenant,
        f'{{"{CLAVE}": {guardado}}}',
    )
    assert await anticipacion_maxima_dias(db_superuser, a.tenant) == 30
    assert (await a("GET", "/local/settings")).json()["settings"][CLAVE] == 30


async def test_el_panel_guarda_siempre_un_entero(a, db_superuser):
    assert (await a.fijar(30)).status_code == 200
    assert await _guardado(db_superuser, a.tenant) == "30"
    r = await a.fijar(30.0)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "anticipacion_maxima_invalida"
    assert await _guardado(db_superuser, a.tenant) == "30"


async def test_negocio_inexistente_no_cae_al_default(db_superuser):
    with pytest.raises(AnticipacionMaximaNoDisponible) as error:
        await anticipacion_maxima_dias(db_superuser, uuid.uuid4())
    assert error.value.codigo == CODIGO_NEGOCIO_INEXISTENTE


async def test_un_empleado_con_agenda_pero_sin_ser_owner_recibe_403(empleado, a, db_superuser):
    assert (await a.fijar(40)).status_code == 200
    for valor in (5, None):
        r = await empleado.fijar(valor)
        assert r.status_code == 403, r.text
    assert await anticipacion_maxima_dias(db_superuser, a.tenant) == 40
    # el resto de los settings sigue siendo suyo y la lectura le muestra el valor vigente
    editado = await empleado("PATCH", "/local/settings", {"settings": {"local_direccion": "Calle 1"}})
    assert editado.status_code == 200, editado.text
    assert (await empleado("GET", "/local/settings")).json()["settings"][CLAVE] == 40


@pytest.mark.parametrize("valor", [0, -5, 366, 10**15, 12.5, "30", "", True, [], {}])
async def test_valor_invalido_es_422_con_codigo_y_no_cambia_nada(a, db_superuser, valor):
    assert (await a.fijar(60)).status_code == 200
    r = await a.fijar(valor)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["codigo"] == "anticipacion_maxima_invalida"
    assert await anticipacion_maxima_dias(db_superuser, a.tenant) == 60


@pytest.mark.parametrize("valor", [1, 365])
async def test_los_bordes_del_rango_se_guardan(a, db_superuser, valor):
    assert (await a.fijar(valor)).status_code == 200
    assert await anticipacion_maxima_dias(db_superuser, a.tenant) == valor


async def test_el_trigger_de_la_base_sigue_siendo_la_ultima_palabra(a, db_superuser):
    with pytest.raises(Exception, match=CLAVE):
        await db_superuser.execute(
            "update public.tenants set settings = settings || $2::jsonb where id = $1",
            a.tenant,
            json.dumps({CLAVE: 366}),
        )


async def test_pedidos_simultaneos_del_mismo_negocio_dejan_uno_de_los_valores(a, db_superuser):
    respuestas = await asyncio.gather(*(a.fijar(valor) for valor in (11, 22, 33, 44)))
    assert [r.status_code for r in respuestas] == [200] * 4, [r.text for r in respuestas]
    assert await anticipacion_maxima_dias(db_superuser, a.tenant) in (11, 22, 33, 44)


async def test_el_cambio_se_audita_con_el_nombre_del_campo_y_sin_el_valor(a, b, db_superuser):
    assert (await a.fijar(173)).status_code == 200
    filas = await db_superuser.fetch(
        "select action, metadata from public.audit_log where tenant_id = $1 order by created_at", a.tenant
    )
    assert [f["action"] for f in filas] == ["settings_updated"]
    metadata = filas[0]["metadata"]
    metadata = json.loads(metadata) if isinstance(metadata, str) else metadata
    assert metadata == {"claves": [CLAVE]}
    assert await db_superuser.fetch("select 1 from public.audit_log where tenant_id = $1", b.tenant) == []
