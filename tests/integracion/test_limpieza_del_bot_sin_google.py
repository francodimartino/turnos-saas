"""Contra Postgres real: lo que el bot anota para limpiar la agenda anterior queda confirmado aunque Google esté caído,
y la limpieza diaria no pisa un id que cambió mientras decidía."""

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest
from platform_calendar import ErrorApiCalendar
from turnos_bot.cambios import calendario as cambios_bot
from turnos_bot.despachador import Recursos

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")
UTC = timezone.utc  # noqa: UP017


class _Pool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self.conn


@pytest.fixture
async def negocio(db_superuser):
    d = {k: uuid.uuid4() for k in ("tenant", "anterior", "nueva", "servicio", "cliente", "booking")}
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug) values ($1, 'L', $2)", d["tenant"], f"it-lb-{d['tenant'].hex[:8]}"
    )
    for persona in ("anterior", "nueva"):
        await db_superuser.execute(
            "insert into public.professionals (id, tenant_id, name) values ($1, $2, 'P')", d[persona], d["tenant"]
        )
    await db_superuser.execute(
        "insert into public.services (id, tenant_id, name, duration_minutes, price) values ($1, $2, 'S', 30, 10)",
        d["servicio"],
        d["tenant"],
    )
    await db_superuser.execute(
        "insert into public.end_customers (id, tenant_id) values ($1, $2)", d["cliente"], d["tenant"]
    )
    inicio = datetime.now(UTC) + timedelta(days=30)
    await db_superuser.execute(
        "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status, "
        "google_calendar_event_id) values ($1, $2, $3, $4, $5, tstzrange($6, $7), 'confirmed', 'compartido')",
        d["booking"],
        d["tenant"],
        d["cliente"],
        d["servicio"],
        d["anterior"],
        inicio,
        inicio + timedelta(minutes=30),
    )
    d["secretos"] = []
    try:
        yield d
    finally:
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.notification_outbox where tenant_id = $1", d["tenant"])
            await db_superuser.execute("delete from public.audit_log where tenant_id = $1", d["tenant"])
            await db_superuser.execute("delete from public.tenant_integrations where tenant_id = $1", d["tenant"])
            await db_superuser.execute("delete from public.bookings where tenant_id = $1", d["tenant"])
            await db_superuser.execute("delete from public.end_customers where tenant_id = $1", d["tenant"])
            await db_superuser.execute("delete from public.services where tenant_id = $1", d["tenant"])
            await db_superuser.execute("delete from public.professionals where tenant_id = $1", d["tenant"])
            await db_superuser.execute("delete from public.tenants where id = $1", d["tenant"])
            await db_superuser.execute("delete from vault.secrets where id = any($1::uuid[])", d["secretos"])


async def test_la_anotacion_del_bot_queda_confirmada_con_google_caido(conectar_como, db_superuser, negocio):
    class Caido:
        async def sincronizar_evento(self, profesional_id, evento):
            await db_superuser.execute(
                "update public.bookings set professional_id = $2, google_calendar_event_id = null where id = $1",
                negocio["booking"],
                negocio["nueva"],
            )
            raise ErrorApiCalendar(503)

        async def retirar_evento(self, profesional_id, id_externo):
            raise ErrorApiCalendar(503)

    recursos = Recursos(
        pool=_Pool(await conectar_como("bot_service")),
        cliente_http=object(),
        fabrica_calendario=lambda conn, http: Caido(),
    )
    await cambios_bot.sincronizar_cambio(negocio["tenant"], negocio["booking"])(recursos)
    fila = await db_superuser.fetchrow(
        "select metadata from public.audit_log where tenant_id = $1 and action = 'calendar_scrub_pending'",
        negocio["tenant"],
    )
    assert fila is not None
    datos = json.loads(fila["metadata"])
    assert (datos["event_id"], datos["professional_id"]) == ("compartido", str(negocio["anterior"]))


async def test_la_limpieza_no_pisa_un_id_que_cambio_mientras_decidia(conectar_como, db_superuser, negocio):
    secreto = await db_superuser.fetchval(
        "select vault.create_secret($1, $2)", '{"refresh_token":"r"}', f"it-lb-{negocio['tenant']}"
    )
    negocio["secretos"].append(secreto)
    await db_superuser.execute(
        "insert into public.tenant_integrations (tenant_id, integration_type, professional_id, secret_id) "
        "values ($1, 'google_calendar', $2, $3)",
        negocio["tenant"],
        negocio["nueva"],
        secreto,
    )
    await db_superuser.execute(
        "update public.bookings set professional_id = $2 where id = $1", negocio["booking"], negocio["nueva"]
    )
    await db_superuser.execute(
        "select public.audit_log_append($1, 'system', null, 'calendar_scrub_pending', 'bookings', $2, $3::jsonb)",
        negocio["tenant"],
        negocio["booking"],
        json.dumps(
            {
                "event_id": "compartido",
                "booking_id": str(negocio["booking"]),
                "professional_id": str(negocio["anterior"]),
                "motivo": "traspaso",
            }
        ),
    )
    purga = await conectar_como("purge_job")
    pid = purga.get_server_pid()
    cambio = db_superuser.transaction()
    await cambio.start()
    await db_superuser.execute(
        "update public.bookings set google_calendar_event_id = 'recien-guardado' where id = $1", negocio["booking"]
    )
    decision = asyncio.ensure_future(
        purga.fetchval("select public.calendar_scrub_debe_limpiarse($1, 'compartido')", negocio["tenant"])
    )
    try:
        for _ in range(200):
            if await db_superuser.fetchval("select cardinality(pg_blocking_pids($1)) > 0", pid):
                break
            await asyncio.sleep(0.05)
    finally:
        await cambio.commit()
    assert await asyncio.wait_for(decision, 20) == "borrar"
    assert (
        await db_superuser.fetchval(
            "select google_calendar_event_id from public.bookings where id = $1", negocio["booking"]
        )
        == "recien-guardado"
    )
