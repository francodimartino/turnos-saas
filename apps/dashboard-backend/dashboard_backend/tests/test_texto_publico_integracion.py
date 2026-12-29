"""Dirección pública del local contra Postgres real como `dashboard_service` (RLS, grants y triggers) con dos negocios.

Un texto con HTML o links se rechaza con 422 `texto_publico_invalido` sin tocar la base; uno normal se guarda; lo que ya
estaba guardado con un link se sigue leyendo (la web lo muestra como texto); y lo de un negocio no se ve ni se pisa
desde el otro. Ningún caso termina en 500.
"""

import asyncio
import json
import uuid

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from dashboard_backend.tests.soporte import ORIGEN, app_de_prueba, http, token  # noqa: E402
from dashboard_backend.tests.test_logo_aislamiento_integracion import _borrar, _PoolDeVarias  # noqa: E402

CON_ENLACE = [
    "<b>Calle 1</b>",
    "https://ejemplo.com",
    "HTTP://EJEMPLO.COM",
    "www.ejemplo.com",
    "ejemplo.com",
    "mailto:a@ejemplo.com",
    "ｗｗｗ．ｅｊｅｍｐｌｏ．ｃｏｍ",
    "аpp.com",
]


@pytest.fixture
async def escenario(db_superuser):
    sufijo = uuid.uuid4().hex[:8]
    tenants = {"a": uuid.uuid4(), "b": uuid.uuid4()}
    usuarios = {"a": uuid.uuid4(), "b": uuid.uuid4()}
    for n, t in tenants.items():
        await db_superuser.execute(
            "insert into public.tenants (id, name, slug) values ($1, $2, $3)", t, n.upper(), f"it-txt-{n}-{sufijo}"
        )
        await db_superuser.execute(
            "insert into auth.users (id, email) values ($1, $2)", usuarios[n], f"{usuarios[n].hex[:12]}@prueba.invalid"
        )
        await db_superuser.execute(
            "insert into public.tenant_users (tenant_id, auth_user_id, is_owner, aceptada_at) "
            "values ($1, $2, true, now())",
            t,
            usuarios[n],
        )
    try:
        yield {"tenant": tenants, "usuario": usuarios}
    finally:
        ids = list(tenants.values())
        await _borrar(db_superuser, "delete from public.audit_log where tenant_id = any($1::uuid[])", ids)
        await _borrar(db_superuser, "delete from public.tenant_users where tenant_id = any($1::uuid[])", ids)
        await _borrar(db_superuser, "delete from public.tenants where id = any($1::uuid[])", ids)
        await _borrar(db_superuser, "delete from auth.users where id = any($1::uuid[])", list(usuarios.values()))


@pytest.fixture
async def app(conectar_como):
    conns = [await conectar_como("dashboard_service") for _ in range(2)]
    assert [await c.fetchval("select session_user") for c in conns] == ["dashboard_service"] * 2
    app, _, _ = app_de_prueba(pool=_PoolDeVarias(conns))
    return app


class _Cliente:
    def __init__(self, app, escenario, negocio):
        self._http = http(app)
        self.tenant = escenario["tenant"][negocio]
        self._headers = {
            "Origin": ORIGEN,
            "Cookie": "__Host-dash_acceso="
            + token(user_id=escenario["usuario"][negocio], tenant_id=self.tenant, is_owner=True, aal="aal2"),
        }

    async def patch(self, settings):
        return await self._http.request("PATCH", "/local/settings", json={"settings": settings}, headers=self._headers)

    async def leer(self):
        return await self._http.request("GET", "/local/settings", headers=self._headers)


@pytest.fixture
def a(app, escenario):
    return _Cliente(app, escenario, "a")


@pytest.fixture
def b(app, escenario):
    return _Cliente(app, escenario, "b")


async def _direccion(db, tenant):
    return await db.fetchval("select settings ->> 'local_direccion' from public.tenants where id = $1", tenant)


async def test_una_direccion_normal_se_guarda_y_la_del_otro_negocio_no_cambia(a, b, db_superuser):
    assert (await b.patch({"local_direccion": "Calle B 2"})).status_code == 200

    r = await a.patch({"local_direccion": "Av. Corrientes 1234, piso 2"})

    assert r.status_code == 200, r.text
    assert await _direccion(db_superuser, a.tenant) == "Av. Corrientes 1234, piso 2"
    assert await _direccion(db_superuser, b.tenant) == "Calle B 2"
    assert (await b.leer()).json()["settings"]["local_direccion"] == "Calle B 2"


@pytest.mark.parametrize("texto", CON_ENLACE)
async def test_html_o_links_son_422_con_codigo_propio_y_no_tocan_la_base(texto, a, b, db_superuser):
    assert (await a.patch({"local_direccion": "Calle A 1"})).status_code == 200
    assert (await b.patch({"local_direccion": "Calle B 2"})).status_code == 200

    r = await a.patch({"local_direccion": texto})

    assert r.status_code == 422, r.text
    assert r.json()["detail"]["codigo"] == "texto_publico_invalido"
    assert "local_direccion" in r.json()["detail"]["mensaje"] and texto not in r.text
    assert await _direccion(db_superuser, a.tenant) == "Calle A 1"
    assert await _direccion(db_superuser, b.tenant) == "Calle B 2"


async def test_el_rechazo_en_un_negocio_no_afecta_al_otro_que_guarda_lo_mismo_valido(a, b, db_superuser):
    r_a = await a.patch({"local_direccion": "http://ejemplo.com"})
    r_b = await b.patch({"local_direccion": "Calle B 2"})

    assert r_a.status_code == 422 and r_b.status_code == 200
    assert await _direccion(db_superuser, a.tenant) is None
    assert await _direccion(db_superuser, b.tenant) == "Calle B 2"


async def test_lo_guardado_antes_con_un_link_se_sigue_leyendo_como_texto_y_se_puede_reemplazar(a, b, db_superuser):
    await db_superuser.execute(
        "update public.tenants set settings = $2::jsonb where id = $1",
        a.tenant,
        json.dumps({"local_direccion": "Visitá https://viejo.example"}),
    )

    leido = await a.leer()
    assert leido.status_code == 200
    assert leido.json()["settings"]["local_direccion"] == "Visitá https://viejo.example"
    # Otros cambios del mismo negocio no tocan la dirección vieja (la regla rige para lo que se envía).
    assert (await a.patch({"booking_max_per_hour": 5})).status_code == 200
    assert await _direccion(db_superuser, a.tenant) == "Visitá https://viejo.example"
    # El negocio la reemplaza por una válida o la borra.
    assert (await a.patch({"local_direccion": "Calle 1"})).status_code == 200
    assert (await a.patch({"local_direccion": None})).status_code == 200
    assert await _direccion(db_superuser, a.tenant) is None


async def test_bordes_vacio_largo_maximo_y_uno_mas_sin_500(a, db_superuser):
    for texto, esperado in (("", 200), ("x" * 500, 200), ("x" * 501, 422), ("   ", 200), ("\u200b", 200)):
        r = await a.patch({"local_direccion": texto})
        assert r.status_code == esperado, (len(texto), r.text)
        assert r.status_code < 500


async def test_pedidos_simultaneos_con_y_sin_link_ninguno_es_500_y_queda_un_valor_valido(a, db_superuser):
    textos = ["Calle 1", "http://x.com", "Calle 2", "www.x.com", "Calle 3", "<b>x</b>"] * 2

    respuestas = await asyncio.gather(*(a.patch({"local_direccion": t}) for t in textos))

    assert all(r.status_code in (200, 422) for r in respuestas), [r.status_code for r in respuestas]
    assert [r.status_code for r in respuestas] == [200 if t.startswith("Calle") else 422 for t in textos]
    assert await _direccion(db_superuser, a.tenant) in {"Calle 1", "Calle 2", "Calle 3"}
