"""Integraciones de Calendar sin uso hace mas de 90 dias, contra Postgres real con el rol platform_admin.

Cubre los bordes (89, 90 y 91 dias), dos negocios, que no se exponga ninguna credencial y que el rol de solo
lectura de plataforma lea la fecha de uso pero no la credencial.
"""

import asyncio
import contextlib
import uuid
from contextlib import asynccontextmanager

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

from admin_backend.tests.soporte import app_de_prueba, bearer, http  # noqa: E402

RUTA = "/integraciones/calendar-sin-uso"


class _PoolDeUnaConexion:
    def __init__(self, conn):
        self._conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self._conn


@pytest.fixture
async def admin_id(db_superuser):
    admin = uuid.uuid4()
    await db_superuser.execute(
        "insert into auth.users (id, email) values ($1, $2)", admin, f"{admin.hex[:12]}@prueba.invalid"
    )
    await db_superuser.execute("insert into public.platform_admins (auth_user_id) values ($1)", admin)
    try:
        yield admin
    finally:
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.audit_log where actor_id = $1", admin)
            await db_superuser.execute("delete from public.platform_admins where auth_user_id = $1", admin)
            await db_superuser.execute("delete from auth.users where id = $1", admin)


@pytest.fixture
async def app(conectar_como):
    admin = await conectar_como("platform_admin")
    app, _, _ = app_de_prueba(pool=_PoolDeUnaConexion(admin))
    return app


async def _negocio(db, nombre):
    tenant = uuid.uuid4()
    await db.execute(
        "insert into public.tenants (id, name, slug) values ($1, $2, $3)", tenant, nombre, f"it-uso-{tenant.hex[:10]}"
    )
    return tenant


async def _integracion(db, tenant, antiguedad, *, tipo="google_calendar", con_profesional=True, con_secreto=True):
    """Crea una integracion con `last_used_at` = ahora - `antiguedad` (un `timedelta`).

    Con `con_secreto=False` queda sin credencial (como tras la baja de un profesional o la purga de un negocio)."""
    profesional = None
    if con_profesional:
        profesional = uuid.uuid4()
        await db.execute(
            "insert into public.professionals (id, tenant_id, name) values ($1, $2, 'Prof uso')", profesional, tenant
        )
    integracion = uuid.uuid4()
    secreto = None
    if con_secreto:
        secreto = await db.fetchval("select vault.create_secret('cred-prueba', $1)", f"it-uso-{integracion.hex}")
    config = '{"webhook_key": "k-' + integracion.hex + '"}' if tipo == "telegram_bot" else "{}"
    await db.execute(
        "insert into public.tenant_integrations"
        " (id, tenant_id, integration_type, professional_id, secret_id, config, last_used_at)"
        " values ($1, $2, $3, $4, $5, $6::jsonb, now() - $7::interval)",
        integracion,
        tenant,
        tipo,
        profesional,
        secreto,
        config,
        antiguedad,
    )
    return integracion


@pytest.fixture
async def limpiar(db_superuser):
    tenants: list[uuid.UUID] = []
    yield tenants
    for t in tenants:
        async with db_superuser.transaction():
            await db_superuser.execute("alter table public.audit_log disable trigger audit_log_solo_agregar_row")
            await db_superuser.execute("delete from public.audit_log where tenant_id = $1", t)
            await db_superuser.execute("alter table public.audit_log enable trigger audit_log_solo_agregar_row")
            secretos = await db_superuser.fetch(
                "select secret_id from public.tenant_integrations where tenant_id = $1 and secret_id is not null", t
            )
            await db_superuser.execute("delete from public.tenant_integrations where tenant_id = $1", t)
            for fila in secretos:
                await db_superuser.execute("delete from vault.secrets where id = $1", fila["secret_id"])
            await db_superuser.execute("delete from public.professionals where tenant_id = $1", t)
            await db_superuser.execute("delete from vault.secrets where name like 'it-uso-%'")
            await db_superuser.execute("delete from public.tenants where id = $1", t)


def _dias(dias, horas=0):
    import datetime

    return datetime.timedelta(days=dias, hours=horas)


async def test_bordes_89_90_y_91_dias_con_dos_negocios(app, admin_id, db_superuser, limpiar):
    a, b = await _negocio(db_superuser, "Uso A"), await _negocio(db_superuser, "Uso B")
    limpiar.extend([a, b])
    i89 = await _integracion(db_superuser, a, _dias(89))
    # 90 dias menos una hora: todavia no pasaron mas de 90 dias
    i90 = await _integracion(db_superuser, a, _dias(90) - _dias(0, 1))
    i91 = await _integracion(db_superuser, a, _dias(91))
    b200 = await _integracion(db_superuser, b, _dias(200))
    async with http(app) as c:
        r = await c.get(RUTA + "?limit=500", headers=bearer(user_id=admin_id))
    assert r.status_code == 200
    por_id = {f["integration_id"]: f for f in r.json()}
    assert str(i89) not in por_id and str(i90) not in por_id
    assert por_id[str(i91)]["tenant_id"] == str(a) and por_id[str(i91)]["dias_sin_uso"] == 91
    assert por_id[str(b200)]["tenant_id"] == str(b) and por_id[str(b200)]["dias_sin_uso"] == 200


async def test_dias_configurable_y_primero_el_mas_viejo(app, admin_id, db_superuser, limpiar):
    a = await _negocio(db_superuser, "Uso orden")
    limpiar.append(a)
    ids = [await _integracion(db_superuser, a, _dias(d)) for d in (40, 400, 120)]
    async with http(app) as c:
        r = await c.get(RUTA + "?dias=30&limit=500", headers=bearer(user_id=admin_id))
    propias = [f["integration_id"] for f in r.json() if f["tenant_id"] == str(a)]
    assert propias == [str(ids[1]), str(ids[2]), str(ids[0])]


async def test_solo_calendar_con_profesional_y_sin_credenciales(app, admin_id, db_superuser, limpiar):
    a = await _negocio(db_superuser, "Uso tipos")
    limpiar.append(a)
    bot = await _integracion(db_superuser, a, _dias(300), tipo="telegram_bot", con_profesional=False)
    cal = await _integracion(db_superuser, a, _dias(300))
    async with http(app) as c:
        r = await c.get(RUTA + "?limit=500", headers=bearer(user_id=admin_id))
    ids = {f["integration_id"] for f in r.json()}
    assert str(cal) in ids and str(bot) not in ids
    texto = r.text
    for prohibido in ("secret", "token", "config", "webhook_key"):
        assert prohibido not in texto


async def test_una_fila_sin_credencial_no_se_lista_aunque_sea_vieja(app, admin_id, db_superuser, limpiar):
    """Tras la baja de un profesional o la purga de un negocio la fila queda sin credencial: no hay permiso vivo."""
    a = await _negocio(db_superuser, "Uso sin credencial")
    limpiar.append(a)
    sin = await _integracion(db_superuser, a, _dias(500), con_secreto=False)
    con = await _integracion(db_superuser, a, _dias(500))
    async with http(app) as c:
        r = await c.get(RUTA + "?limit=500", headers=bearer(user_id=admin_id))
    ids = {f["integration_id"] for f in r.json()}
    assert str(con) in ids and str(sin) not in ids


async def test_sin_integraciones_viejas_devuelve_lista_sin_error(app, admin_id, db_superuser, limpiar):
    a = await _negocio(db_superuser, "Uso vacio")
    limpiar.append(a)
    await _integracion(db_superuser, a, _dias(1))
    async with http(app) as c:
        r = await c.get(RUTA + "?dias=3650&limit=500", headers=bearer(user_id=admin_id))
    assert r.status_code == 200
    assert all(f["tenant_id"] != str(a) for f in r.json())


async def test_el_rol_de_solo_lectura_lee_la_fecha_pero_no_la_credencial(conectar_como, db_superuser, limpiar):
    a = await _negocio(db_superuser, "Uso readonly")
    limpiar.append(a)
    integracion = await _integracion(db_superuser, a, _dias(100))
    ro = await conectar_como("platform_admin_readonly")
    async with ro.transaction(readonly=True):
        await ro.execute("select set_config('app.current_tenant_id', $1, true)", str(a))
        fila = await ro.fetchrow("select last_used_at from public.tenant_integrations where id = $1", integracion)
    assert fila is not None and fila["last_used_at"] is not None
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        async with ro.transaction(readonly=True):
            await ro.fetch("select secret_id from public.tenant_integrations")
    with pytest.raises(asyncpg.PostgresError):
        async with ro.transaction(readonly=True):
            await ro.execute("update public.tenant_integrations set last_used_at = now()")


# --- Concurrencia: leer la credencial (que registra el uso) mientras otra transaccion toca la misma fila ----------


async def _abrir(conectar_como, tenant):
    """Conexion de `dashboard_service` con una transaccion abierta y el contexto del negocio."""
    conn = await conectar_como("dashboard_service")
    tx = conn.transaction()
    await tx.start()
    await conn.execute("select set_config('app.current_tenant_id', $1, true)", str(tenant))
    return conn, tx


async def _profesional_conectado(db, tenant):
    integracion = await _integracion(db, tenant, _dias(100))
    profesional = await db.fetchval("select professional_id from public.tenant_integrations where id = $1", integracion)
    return integracion, profesional


async def _deshacer(*transacciones):
    for tx in transacciones:
        with contextlib.suppress(Exception):  # ya confirmada o cerrada: da igual al limpiar
            await tx.rollback()


async def _esperar_bloqueada(tarea):
    """La tarea tiene que seguir esperando el lock de la fila: si ya terminó, no hubo concurrencia real."""
    await asyncio.sleep(0.5)
    assert not tarea.done()


async def test_dos_lecturas_simultaneas_de_una_integracion_vieja_devuelven_la_credencial(
    conectar_como, db_superuser, limpiar
):
    a = await _negocio(db_superuser, "Uso concurrente")
    limpiar.append(a)
    integracion, _ = await _profesional_conectado(db_superuser, a)
    c1, t1 = await _abrir(conectar_como, a)
    c2, t2 = await _abrir(conectar_como, a)
    leer = "select public.get_integration_secret($1)"
    try:
        primera = await c1.fetchval(leer, integracion)  # toma el lock de la fila al registrar el uso
        segunda = asyncio.create_task(c2.fetchval(leer, integracion))
        await _esperar_bloqueada(segunda)
        await t1.commit()
        resultado = await asyncio.wait_for(segunda, timeout=10)  # sin bloqueo persistente
        await t2.commit()
    except BaseException:
        await _deshacer(t1, t2)
        raise
    assert primera == "cred-prueba" and resultado == "cred-prueba"
    uso = await db_superuser.fetchval("select last_used_at from public.tenant_integrations where id = $1", integracion)
    assert (await db_superuser.fetchval("select now() - $1::timestamptz < interval '1 minute'", uso)) is True


async def test_lectura_simultanea_con_la_reconexion_del_profesional(conectar_como, db_superuser, limpiar):
    a = await _negocio(db_superuser, "Uso reconexion")
    limpiar.append(a)
    integracion, profesional = await _profesional_conectado(db_superuser, a)
    c1, t1 = await _abrir(conectar_como, a)
    c2, t2 = await _abrir(conectar_como, a)
    try:
        devuelta = await c1.fetchval(
            "select public.store_professional_integration('google_calendar', $1, '{}'::jsonb, 'cred-nueva')",
            profesional,
        )
        lectura = asyncio.create_task(c2.fetchval("select public.get_integration_secret($1)", integracion))
        await _esperar_bloqueada(lectura)
        await t1.commit()
        credencial = await asyncio.wait_for(lectura, timeout=10)
        await t2.commit()
    except BaseException:
        await _deshacer(t1, t2)
        raise
    assert devuelta == integracion
    assert credencial in ("cred-prueba", "cred-nueva")
    fila = await db_superuser.fetchrow(
        "select now() - last_used_at < interval '1 minute' as reciente, secret_id is not null as con_secreto "
        "from public.tenant_integrations where id = $1",
        integracion,
    )
    assert fila["reciente"] is True and fila["con_secreto"] is True


async def test_lectura_simultanea_con_la_desconexion_del_profesional(conectar_como, db_superuser, limpiar):
    a = await _negocio(db_superuser, "Uso desconexion")
    limpiar.append(a)
    integracion, profesional = await _profesional_conectado(db_superuser, a)
    c1, t1 = await _abrir(conectar_como, a)
    c2, t2 = await _abrir(conectar_como, a)
    try:
        borrada = await c1.fetchval("select public.delete_professional_integration($1)", profesional)
        lectura = asyncio.create_task(c2.fetchval("select public.get_integration_secret($1)", integracion))
        await _esperar_bloqueada(lectura)
        await t1.commit()
        # la integracion ya no existe: la lectura termina (sin error ni bloqueo) y no devuelve ninguna credencial
        try:
            credencial = await asyncio.wait_for(lectura, timeout=10)
        except asyncpg.InsufficientPrivilegeError:
            credencial = None  # tambien es valido: "integracion inexistente"
        await t2.rollback()
    except BaseException:
        await _deshacer(t1, t2)
        raise
    assert borrada is True
    assert credencial in (None, "cred-prueba")
    assert (
        await db_superuser.fetchval("select count(*) from public.tenant_integrations where id = $1", integracion) == 0
    )
