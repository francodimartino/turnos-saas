"""Enlaces de turno, confirmación y código corto con varias conexiones a la vez (pgTAP corre en una sola).

El orden de bloqueo es ficha, turno y después enlace o confirmación: confirmar mientras el panel anonimiza o une la
ficha no puede terminar en interbloqueo (40P01). Dos altas simultáneas no pueden quedarse con el mismo código. Y el
relleno de la migración tiene que resolver los códigos repetidos entre turnos existentes.
"""

import asyncio
import re
import uuid
from pathlib import Path

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

CLAVE_HMAC = "channel_user_hmac_key"
MIGRACION = (
    Path(__file__).resolve().parents[2] / "supabase/migrations/20260103005540_enlaces_de_turno_y_codigo_corto.sql"
)
SQL_ALTA = (
    "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status) "
    "values ($1, $2, $3, $4, $5, tstzrange(now() + make_interval(days => $6), "
    "now() + make_interval(days => $6, mins => 30)), 'confirmed')"
)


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
    """Un negocio con dos fichas; la segunda tiene un turno futuro con su enlace."""
    sufijo = uuid.uuid4().hex[:8]
    ids = {n: uuid.uuid4() for n in ("tenant", "servicio", "profesional", "profesional2", "otra", "ficha", "turno")}
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug) values ($1, 'Enlaces', $2)", ids["tenant"], f"it-en-{sufijo}"
    )
    await db_superuser.execute(
        "insert into public.services (id, tenant_id, name, duration_minutes, price) values ($1, $2, 'Corte', 30, 100)",
        ids["servicio"],
        ids["tenant"],
    )
    for nombre in ("profesional", "profesional2"):
        await db_superuser.execute(
            "insert into public.professionals (id, tenant_id, name) values ($1, $2, $3)",
            ids[nombre],
            ids["tenant"],
            nombre,
        )
    for nombre in ("otra", "ficha"):
        await db_superuser.execute(
            "insert into public.end_customers (id, tenant_id, name) values ($1, $2, $3)",
            ids[nombre],
            ids["tenant"],
            nombre,
        )
    await db_superuser.execute(
        SQL_ALTA, ids["turno"], ids["tenant"], ids["ficha"], ids["servicio"], ids["profesional"], 3
    )
    await db_superuser.execute(
        "insert into public.enlaces_turno (booking_id, token_hash, vence_at) "
        "select id, $2, lower(time_range) from public.bookings where id = $1",
        ids["turno"],
        uuid.uuid4().hex + uuid.uuid4().hex,
    )
    try:
        yield ids
    finally:
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.audit_log where tenant_id = $1", ids["tenant"])
            await db_superuser.execute("set local session_replication_role = origin")
            for tabla in (
                "confirmaciones_turno",
                "enlaces_turno",
                "bookings",
                "end_customers",
                "professionals",
                "services",
            ):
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
    pytest.fail("la segunda operación no llegó a esperar por el turno")


@pytest.mark.parametrize(
    ("sql", "fichas"),
    [
        ("select public.anonymize_end_customer($1)", ("ficha",)),
        ("select public.unir_end_customers($1, $2)", ("otra", "ficha")),
    ],
    ids=["anonimizar", "unir"],
)
async def test_confirmar_a_la_vez_no_produce_interbloqueo(conectar_como, db_superuser, escenario, sql, fichas):
    web = await conectar_como("web_reservas")
    panel = await conectar_como("dashboard_service")
    confirmar = "insert into public.confirmaciones_turno (booking_id) values ($1)"
    tx = await _contexto(web, escenario["tenant"])
    # la confirmación deja el turno tomado hasta el commit
    await web.execute(confirmar, escenario["turno"])
    otra = asyncio.create_task(_en_transaccion(panel, escenario["tenant"], sql, *[escenario[f] for f in fichas]))
    try:
        await _esperar_bloqueo(db_superuser, panel.get_server_pid())
        await tx.commit()
        await asyncio.wait_for(otra, timeout=30)
    finally:
        if not otra.done():
            otra.cancel()
    vigentes = await db_superuser.fetchval(
        "select count(*) from public.enlaces_turno where booking_id = $1 and revocado_at is null", escenario["turno"]
    )
    assert vigentes == 0
    if fichas == ("ficha",):
        assert await _confirmaciones(db_superuser, escenario["turno"]) == 0


async def _confirmaciones(db, turno):
    return await db.fetchval("select count(*) from public.confirmaciones_turno where booking_id = $1", turno)


async def test_confirmar_mientras_se_anonimiza_espera_y_se_rechaza(conectar_como, db_superuser, escenario):
    web = await conectar_como("web_reservas")
    panel = await conectar_como("dashboard_service")
    tx = await _contexto(panel, escenario["tenant"])
    await panel.execute("select public.anonymize_end_customer($1)", escenario["ficha"])
    confirmacion = asyncio.create_task(
        _en_transaccion(
            web,
            escenario["tenant"],
            "insert into public.confirmaciones_turno (booking_id) values ($1)",
            escenario["turno"],
        )
    )
    try:
        await _esperar_bloqueo(db_superuser, web.get_server_pid())
        await tx.commit()
        with pytest.raises(asyncpg.CheckViolationError):
            await asyncio.wait_for(confirmacion, timeout=30)
    finally:
        if not confirmacion.done():
            confirmacion.cancel()
    assert await _confirmaciones(db_superuser, escenario["turno"]) == 0


async def test_dos_altas_simultaneas_no_toman_el_mismo_codigo(conectar_como, db_superuser, escenario):
    """Las dos conexiones sortean con la misma semilla: la segunda no ve el turno sin confirmar, pero sí su bloqueo.

    Son de profesionales distintos: las altas de un mismo profesional ya se ordenan por la agenda."""
    conexiones = [await conectar_como("web_reservas"), await conectar_como("web_reservas")]
    ids = [uuid.uuid4(), uuid.uuid4()]
    transacciones = []
    profesionales = (escenario["profesional"], escenario["profesional2"])
    for dias, (conn, turno, profesional) in enumerate(zip(conexiones, ids, profesionales, strict=True), start=10):
        transacciones.append(await _contexto(conn, escenario["tenant"]))
        await conn.execute("select setseed(0.125)")
        await conn.execute(
            SQL_ALTA,
            turno,
            escenario["tenant"],
            escenario["ficha"],
            escenario["servicio"],
            profesional,
            dias,
        )
    for tx in transacciones:
        await tx.commit()
    codigos = await db_superuser.fetch("select codigo from public.bookings where id = any($1::uuid[])", ids)
    assert len({f["codigo"] for f in codigos}) == 2


async def test_el_relleno_de_la_migracion_resuelve_codigos_repetidos(db_superuser, escenario):
    bloque = re.search(r"do \$relleno\$.*?\$relleno\$;", MIGRACION.read_text(encoding="utf-8"), re.DOTALL)
    assert bloque, "falta el bloque de relleno en la migración"
    ids = [uuid.uuid4() for _ in range(3)]
    tx = db_superuser.transaction()
    await tx.start()
    try:
        for dias, turno in enumerate(ids, start=20):
            await db_superuser.execute(
                SQL_ALTA,
                turno,
                escenario["tenant"],
                escenario["ficha"],
                escenario["servicio"],
                escenario["profesional"],
                dias,
            )
        # el estado que ve la migración: sin disparadores, dos turnos futuros repetidos y uno sin código
        await db_superuser.execute("set local session_replication_role = replica")
        await db_superuser.execute("alter table public.bookings alter column codigo drop not null")
        await db_superuser.execute("update public.bookings set codigo = 'AAAA' where id = any($1::uuid[])", ids[:2])
        await db_superuser.execute("update public.bookings set codigo = null where id = $1", ids[2])
        await db_superuser.execute(bloque.group(0))
        filas = await db_superuser.fetch("select codigo from public.bookings where id = any($1::uuid[])", ids)
    finally:
        await tx.rollback()
    codigos = [f["codigo"] for f in filas]
    assert all(re.fullmatch(r"[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{4}", c or "") for c in codigos)
    assert len(set(codigos)) == 3
    assert codigos.count("AAAA") == 1
