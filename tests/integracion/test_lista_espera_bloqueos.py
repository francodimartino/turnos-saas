"""Orden de bloqueo entre confirmar un aviso de hueco y anonimizar o unir la ficha del pedido.

Quien confirma toma el aviso y después el pedido. Anonimizar y unir toman lo mismo en ese orden: si lo invirtieran, las
dos transacciones se esperarían entre sí (40P01). pgTAP no lo puede probar porque corre en una sola conexión.
"""

import asyncio
import uuid

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

CLAVE_HMAC = "channel_user_hmac_key"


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
    """Un negocio con dos fichas; la segunda tiene un pedido activo con un aviso vigente."""
    sufijo = uuid.uuid4().hex[:8]
    ids = {n: uuid.uuid4() for n in ("tenant", "servicio", "profesional", "otra", "ficha", "pedido", "aviso")}
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug) values ($1, 'Espera', $2)", ids["tenant"], f"it-le-{sufijo}"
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
        "insert into public.lista_espera (id, tenant_id, end_customer_id, service_id, dia, franja) "
        "values ($1, $2, $3, $4, current_date + 3, 'cualquiera')",
        ids["pedido"],
        ids["tenant"],
        ids["ficha"],
        ids["servicio"],
    )
    await db_superuser.execute(
        "insert into public.avisos_hueco (id, tenant_id, lista_espera_id, professional_id, time_range, token_hash, "
        "vence_at) values ($1, $2, $3, $4, tstzrange(now() + interval '3 days', now() + interval '73 hours'), $5, "
        "now() + interval '3 days')",
        ids["aviso"],
        ids["tenant"],
        ids["pedido"],
        ids["profesional"],
        uuid.uuid4().hex + uuid.uuid4().hex,
    )
    try:
        yield ids
    finally:
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.audit_log where tenant_id = $1", ids["tenant"])
            await db_superuser.execute("set local session_replication_role = origin")
            for tabla in ("avisos_hueco", "lista_espera", "end_customers", "professionals", "services"):
                await db_superuser.execute(f"delete from public.{tabla} where tenant_id = $1", ids["tenant"])  # noqa: S608
            await db_superuser.execute("delete from public.tenants where id = $1", ids["tenant"])


async def _contexto(conn, tenant):
    tx = conn.transaction()
    await tx.start()
    await conn.execute("select set_config('app.current_tenant_id', $1, true)", str(tenant))
    await conn.execute("select set_config('app.current_actor_id', $1, true)", str(uuid.uuid4()))
    return tx


async def _en_transaccion(conn, tenant, sql, *args):
    tx = await _contexto(conn, tenant)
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
    pytest.fail("la operación del panel no llegó a esperar por el aviso")


@pytest.mark.parametrize(
    ("sql", "fichas"),
    [
        ("select public.anonymize_end_customer($1)", ("ficha",)),
        ("select public.unir_end_customers($1, $2)", ("otra", "ficha")),
    ],
    ids=["anonimizar", "unir"],
)
async def test_confirmar_un_aviso_a_la_vez_no_produce_interbloqueo(conectar_como, db_superuser, escenario, sql, fichas):
    web = await conectar_como("web_reservas")
    panel = await conectar_como("dashboard_service")
    tx = await _contexto(web, escenario["tenant"])
    await web.execute("select 1 from public.avisos_hueco where id = $1 for update", escenario["aviso"])
    otra = asyncio.create_task(_en_transaccion(panel, escenario["tenant"], sql, *[escenario[f] for f in fichas]))
    try:
        await _esperar_bloqueo(db_superuser, panel.get_server_pid())
        await web.execute("update public.avisos_hueco set usado_at = now() where id = $1", escenario["aviso"])
        await web.execute("update public.lista_espera set estado = 'cumplido' where id = $1", escenario["pedido"])
        await tx.commit()
        await asyncio.wait_for(otra, timeout=30)
    finally:
        if not otra.done():
            otra.cancel()
