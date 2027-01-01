"""Orden de los candados al conectar, desconectar y retirar un Google Calendar, con dos sesiones contra Postgres real.

Conectar, desconectar y retirar se serializan por profesional con un candado de transacción. Conectar toma antes las
pertenencias que va a mirar: quitar un permiso, el rol de owner o dar de baja toman primero `tenant_users` y después
ese candado, y al revés las dos operaciones se cortarían entre sí.
"""

import asyncio
import uuid

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

_TOMAR_CANDADO = "select pg_advisory_xact_lock(hashtextextended('google_calendar:' || $1::uuid::text, 0))"
_PROBAR_CANDADO = "select pg_try_advisory_xact_lock(hashtextextended('google_calendar:' || $1::uuid::text, 0))"
_BORRAR_DEL_NEGOCIO = (
    "delete from public.audit_log where tenant_id = $1",
    "delete from public.professionals where tenant_id = $1",
    "delete from public.tenant_users where tenant_id = $1",
    "delete from public.tenants where id = $1",
)
_CONECTAR = (
    "select public.store_professional_integration("
    """'google_calendar', $1::uuid, '{"calendar_id": "primary"}'::jsonb, '{}')"""
)


@pytest.fixture
async def negocio(db_superuser):
    """Un negocio con su owner y el perfil vinculado a esa cuenta."""
    d = {"tenant": uuid.uuid4(), "auth": uuid.uuid4()}
    await db_superuser.execute(
        "insert into auth.users (id, email) values ($1, $2)", d["auth"], f"{d['auth'].hex[:12]}@prueba.invalid"
    )
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug) values ($1, 'Candados', $2)",
        d["tenant"],
        f"it-candados-{d['tenant'].hex[:8]}",
    )
    d["ficha"] = await db_superuser.fetchval(
        "insert into public.tenant_users (tenant_id, auth_user_id, is_owner, aceptada_at) "
        "values ($1, $2, true, now()) returning id",
        d["tenant"],
        d["auth"],
    )
    d["perfil"] = await db_superuser.fetchval(
        "insert into public.professionals (tenant_id, name, tenant_user_id) values ($1, 'Perfil', $2) returning id",
        d["tenant"],
        d["ficha"],
    )
    try:
        yield d
    finally:
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            for sentencia in _BORRAR_DEL_NEGOCIO:
                await db_superuser.execute(sentencia, d["tenant"])
            await db_superuser.execute("delete from auth.users where id = $1", d["auth"])


async def _con_contexto(conn, negocio):
    await conn.execute(
        "select set_config('app.current_tenant_id', $1, true), set_config('app.current_actor_id', $2, true)",
        str(negocio["tenant"]),
        str(negocio["auth"]),
    )


async def _quedo_esperando(observador, pid, tarea) -> bool:
    for _ in range(200):
        if await observador.fetchval("select cardinality(pg_blocking_pids($1)) > 0", pid):
            return True
        if tarea.done():
            return False
        await asyncio.sleep(0.05)
    return False


@pytest.mark.parametrize("operacion", ["conectar", "desconectar", "retirar"])
async def test_espera_el_candado_del_calendario_del_profesional(
    operacion, db_superuser, db_superuser_aparte, conectar_como, negocio
):
    if operacion == "retirar":
        otra, sql, args = db_superuser_aparte, "select public.iniciar_retiro_calendar($1, $2)", ("tenant", "perfil")
    else:
        otra = await conectar_como("dashboard_service")
        sql = _CONECTAR if operacion == "conectar" else "select public.desconectar_calendar_en_cola($1)"
        args = ("perfil",)
    pid = await otra.fetchval("select pg_backend_pid()")
    ocupado, suya = db_superuser.transaction(), otra.transaction()
    await ocupado.start()
    await suya.start()
    tarea = None
    try:
        await db_superuser.execute(_TOMAR_CANDADO, negocio["perfil"])
        await _con_contexto(otra, negocio)
        tarea = asyncio.create_task(otra.execute(sql, *(negocio[a] for a in args)))
        espero = await _quedo_esperando(db_superuser, pid, tarea)
    finally:
        await ocupado.rollback()
        if tarea is not None:
            await asyncio.wait([tarea])
        await suya.rollback()

    assert espero, f"{operacion} no esperó el candado"
    tarea.result()


async def test_conectar_toma_las_pertenencias_antes_que_el_candado(db_superuser, conectar_como, negocio):
    """Con la pertenencia tomada por otra operación (una baja en curso), conectar espera sin retener el candado: si no,
    esa operación no podría tomarlo y las dos se cortarían."""
    panel = await conectar_como("dashboard_service")
    pid = await panel.fetchval("select pg_backend_pid()")
    baja, suya = db_superuser.transaction(), panel.transaction()
    await baja.start()
    await suya.start()
    tarea = None
    try:
        await db_superuser.execute("select 1 from public.tenant_users where id = $1 for update", negocio["ficha"])
        await _con_contexto(panel, negocio)
        tarea = asyncio.create_task(panel.execute(_CONECTAR, negocio["perfil"]))
        espero = await _quedo_esperando(db_superuser, pid, tarea)
        libre = await db_superuser.fetchval(_PROBAR_CANDADO, negocio["perfil"])
    finally:
        await baja.rollback()
        if tarea is not None:
            await asyncio.wait([tarea])
        await suya.rollback()

    assert espero, "conectar no esperó a la baja"
    assert libre, "conectar retiene el candado del calendario mientras espera la pertenencia"
    tarea.result()
