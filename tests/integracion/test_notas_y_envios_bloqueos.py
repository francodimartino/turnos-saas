"""Notas de la ficha y envíos manuales mientras otra conexión anonimiza o une la ficha (pgTAP corre en una sola).

En los dos órdenes: si la anonimización llega primero, la escritura espera y se rechaza; si llega primero la escritura,
la anonimización espera y la borra. Ninguna combinación deja datos en una ficha anonimizada ni termina en
interbloqueo (40P01).
"""

import asyncio
import uuid

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

CLAVE_HMAC = "channel_user_hmac_key"
ANONIMIZAR = "select public.anonymize_end_customer($1)"
UNIR = "select public.unir_end_customers($1, $2)"
ANOTAR = "update public.end_customers set notas = 'Prefiere la tarde' where id = $1"
ENVIAR = "insert into public.envios_manuales (end_customer_id, tipo, booking_id) values ($1, 'recordatorio', $2)"


@pytest.fixture
async def clave_hmac(db_superuser):
    existente = await db_superuser.fetchval("select id from vault.secrets where name = $1", CLAVE_HMAC)
    creada = None
    if existente is None:
        creada = await db_superuser.fetchval("select vault.create_secret($1, $2)", "clave-de-prueba", CLAVE_HMAC)
    try:
        yield
    finally:
        if creada is not None:
            await db_superuser.execute("delete from vault.secrets where id = $1", creada)


@pytest.fixture
async def escenario(db_superuser, clave_hmac):
    """Un negocio con su dueña y dos fichas; la segunda (`ficha`) tiene un turno futuro."""
    sufijo = uuid.uuid4().hex[:8]
    ids = {n: uuid.uuid4() for n in ("tenant", "cuenta", "servicio", "profesional", "otra", "ficha", "turno")}
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug) values ($1, 'Notas', $2)", ids["tenant"], f"it-no-{sufijo}"
    )
    await db_superuser.execute(
        "insert into auth.users (id, email) values ($1, $2)", ids["cuenta"], f"notas-{sufijo}@ejemplo.com"
    )
    await db_superuser.execute(
        "insert into public.tenant_users (tenant_id, auth_user_id, is_owner, aceptada_at) values ($1, $2, true, now())",
        ids["tenant"],
        ids["cuenta"],
    )
    await db_superuser.execute(
        "insert into public.services (id, tenant_id, name, duration_minutes, price) values ($1, $2, 'Corte', 30, 100)",
        ids["servicio"],
        ids["tenant"],
    )
    await db_superuser.execute(
        "insert into public.professionals (id, tenant_id, name) values ($1, $2, 'Pro')",
        ids["profesional"],
        ids["tenant"],
    )
    for nombre in ("otra", "ficha"):
        await db_superuser.execute(
            "insert into public.end_customers (id, tenant_id, name) values ($1, $2, $3)",
            ids[nombre],
            ids["tenant"],
            nombre,
        )
    await db_superuser.execute(
        "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
        "status) values ($1, $2, $3, $4, $5, tstzrange(now() + interval '3 days', now() + interval '3 days 30 mins'), "
        "'confirmed')",
        ids["turno"],
        ids["tenant"],
        ids["ficha"],
        ids["servicio"],
        ids["profesional"],
    )
    try:
        yield ids
    finally:
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.audit_log where tenant_id = $1", ids["tenant"])
            await db_superuser.execute("set local session_replication_role = origin")
            for tabla in ("envios_manuales", "bookings", "end_customers", "professionals", "services"):
                await db_superuser.execute(f"delete from public.{tabla} where tenant_id = $1", ids["tenant"])  # noqa: S608
            # la base no deja borrar a la última dueña: sin disparadores
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.tenant_users where tenant_id = $1", ids["tenant"])
            await db_superuser.execute("set local session_replication_role = origin")
            await db_superuser.execute("delete from public.tenants where id = $1", ids["tenant"])
            await db_superuser.execute("delete from auth.users where id = $1", ids["cuenta"])


async def _contexto(conn, escenario):
    tx = conn.transaction()
    await tx.start()
    await conn.execute("select set_config('app.current_tenant_id', $1, true)", str(escenario["tenant"]))
    await conn.execute("select set_config('app.current_actor_id', $1, true)", str(escenario["cuenta"]))
    return tx


async def _en_transaccion(conn, escenario, sql, *args):
    tx = await _contexto(conn, escenario)
    try:
        await conn.execute(sql, *args)
    except asyncpg.PostgresError:
        await tx.rollback()
        raise
    await tx.commit()


async def _esperar_bloqueo(db, pid):
    for _ in range(100):
        if await db.fetchval("select wait_event_type from pg_stat_activity where pid = $1", pid) == "Lock":
            return
        await asyncio.sleep(0.1)
    pytest.fail("la segunda operación no llegó a esperar por la ficha")


async def _en_orden(conectar_como, db_superuser, escenario, primera, segunda):
    """Corre `primera` sin confirmar, lanza `segunda` en otra conexión, espera que quede bloqueada y confirma.

    Cada operación es (sql, args). Devuelve la tarea de la segunda, ya terminada."""
    uno = await conectar_como("dashboard_service")
    dos = await conectar_como("dashboard_service")
    tx = await _contexto(uno, escenario)
    await uno.execute(primera[0], *primera[1])
    tarea = asyncio.create_task(_en_transaccion(dos, escenario, segunda[0], *segunda[1]))
    try:
        await _esperar_bloqueo(db_superuser, dos.get_server_pid())
        await tx.commit()
        await asyncio.wait({tarea}, timeout=30)
    finally:
        if not tarea.done():
            tarea.cancel()
    return tarea


async def _lo_que_queda(db, ficha):
    return (
        await db.fetchval("select notas from public.end_customers where id = $1", ficha),
        await db.fetchval("select count(*) from public.envios_manuales where end_customer_id = $1", ficha),
    )


def _escritura(cual, escenario):
    if cual == "nota":
        return ANOTAR, (escenario["ficha"],)
    return ENVIAR, (escenario["ficha"], escenario["turno"])


def _baja(cual, escenario):
    if cual == "anonimizar":
        return ANONIMIZAR, (escenario["ficha"],)
    return UNIR, (escenario["otra"], escenario["ficha"])


@pytest.mark.parametrize("baja", ["anonimizar", "unir"])
@pytest.mark.parametrize("escritura", ["nota", "envio"])
async def test_escribir_mientras_la_ficha_se_da_de_baja_espera_y_se_rechaza(
    conectar_como, db_superuser, escenario, escritura, baja
):
    tarea = await _en_orden(
        conectar_como, db_superuser, escenario, _baja(baja, escenario), _escritura(escritura, escenario)
    )
    with pytest.raises(asyncpg.CheckViolationError):
        tarea.result()
    assert await _lo_que_queda(db_superuser, escenario["ficha"]) == (None, 0)


@pytest.mark.parametrize("baja", ["anonimizar", "unir"])
@pytest.mark.parametrize("escritura", ["nota", "envio"])
async def test_la_baja_espera_a_una_escritura_en_curso_y_no_la_deja_en_la_ficha(
    conectar_como, db_superuser, escenario, escritura, baja
):
    tarea = await _en_orden(
        conectar_como, db_superuser, escenario, _escritura(escritura, escenario), _baja(baja, escenario)
    )
    tarea.result()
    assert await _lo_que_queda(db_superuser, escenario["ficha"]) == (None, 0)
    if baja == "unir":
        # lo escrito justo antes de unir queda en la principal
        esperado = ("Prefiere la tarde", 0) if escritura == "nota" else (None, 1)
        assert await _lo_que_queda(db_superuser, escenario["otra"]) == esperado
