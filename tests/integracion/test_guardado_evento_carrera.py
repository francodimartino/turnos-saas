"""Guardar el id del evento de Calendar contra Postgres real: el bot y el dashboard no pisan lo que guardó otro.

Los tres que sincronizan Calendar (bot, dashboard y enviador) crean el evento con el mismo id determinístico y guardan
su id solo si el turno sigue con el que leyeron. Acá se prueban las sentencias de `UPDATE` del bot y del dashboard.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from dashboard_backend import turnos as turnos_dashboard
from turnos_bot.cambios import calendario as cambios_bot
from turnos_bot.reserva import calendario as reserva_bot

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")
UTC = timezone.utc  # noqa: UP017


@pytest.fixture
async def turno(db_superuser):
    d = {k: uuid.uuid4() for k in ("tenant", "prof", "servicio", "cliente", "booking")}
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug) values ($1, 'E', $2)", d["tenant"], f"it-ev-{d['tenant'].hex[:8]}"
    )
    await db_superuser.execute(
        "insert into public.professionals (id, tenant_id, name) values ($1, $2, 'P')", d["prof"], d["tenant"]
    )
    await db_superuser.execute(
        "insert into public.services (id, tenant_id, name, duration_minutes, price) values ($1, $2, 'S', 30, 10)",
        d["servicio"],
        d["tenant"],
    )
    await db_superuser.execute(
        "insert into public.end_customers (id, tenant_id) values ($1, $2)", d["cliente"], d["tenant"]
    )
    inicio = datetime(2031, 3, 1, 10, tzinfo=UTC)
    await db_superuser.execute(
        "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status) "
        "values ($1, $2, $3, $4, $5, tstzrange($6, $7), 'confirmed')",
        d["booking"],
        d["tenant"],
        d["cliente"],
        d["servicio"],
        d["prof"],
        inicio,
        inicio + timedelta(minutes=30),
    )
    try:
        yield d
    finally:
        for tabla in ("bookings", "end_customers", "services", "professionals"):
            await db_superuser.execute(f"delete from public.{tabla} where tenant_id = $1", d["tenant"])
        await db_superuser.execute("delete from public.tenants where id = $1", d["tenant"])


async def _evento(db, d):
    return await db.fetchval("select google_calendar_event_id from public.bookings where id = $1", d["booking"])


async def test_el_bot_guarda_su_id_si_el_turno_sigue_sin_evento(db_superuser, turno):
    await db_superuser.execute(
        cambios_bot.SQL_GUARDAR_EVENTO, turno["booking"], turno["tenant"], "evento-del-bot", None, turno["prof"]
    )
    assert await _evento(db_superuser, turno) == "evento-del-bot"


async def test_el_bot_no_pisa_el_evento_que_guardo_el_enviador(db_superuser, turno):
    await db_superuser.execute(
        "update public.bookings set google_calendar_event_id = 'evento-del-enviador' where id = $1", turno["booking"]
    )
    # el bot había leído "sin evento": su guardado no pisa el del enviador
    await db_superuser.execute(
        cambios_bot.SQL_GUARDAR_EVENTO, turno["booking"], turno["tenant"], "evento-del-bot", None, turno["prof"]
    )
    assert await _evento(db_superuser, turno) == "evento-del-enviador"


async def test_el_bot_cambia_el_id_que_leyo_y_lo_borra_al_cancelar(db_superuser, turno):
    await db_superuser.execute(
        "update public.bookings set google_calendar_event_id = 'viejo' where id = $1", turno["booking"]
    )
    await db_superuser.execute(
        cambios_bot.SQL_GUARDAR_EVENTO, turno["booking"], turno["tenant"], None, "viejo", turno["prof"]
    )
    assert await _evento(db_superuser, turno) is None


async def test_el_dashboard_no_pisa_el_evento_que_guardo_otro(db_superuser, turno):
    await db_superuser.execute(
        "update public.bookings set google_calendar_event_id = 'evento-del-enviador' where id = $1", turno["booking"]
    )
    await db_superuser.execute(
        turnos_dashboard.SQL_GUARDAR_EVENTO,
        turno["tenant"],
        turno["booking"],
        "evento-del-dashboard",
        None,
        turno["prof"],
    )
    assert await _evento(db_superuser, turno) == "evento-del-enviador"
    await db_superuser.execute(
        turnos_dashboard.SQL_GUARDAR_EVENTO,
        turno["tenant"],
        turno["booking"],
        "nuevo",
        "evento-del-enviador",
        turno["prof"],
    )
    assert await _evento(db_superuser, turno) == "nuevo"


async def test_ninguno_guarda_su_id_si_el_turno_ya_es_de_otra_persona(db_superuser, turno):
    anterior = uuid.uuid4()  # la persona que se había leído; ahora el turno es de `turno["prof"]`
    booking, tenant = turno["booking"], turno["tenant"]
    await db_superuser.execute(cambios_bot.SQL_GUARDAR_EVENTO, booking, tenant, "del-bot", None, anterior)
    await db_superuser.execute(reserva_bot._GUARDAR_EVENTO, booking, tenant, "de-la-reserva", anterior)
    await db_superuser.execute(turnos_dashboard.SQL_GUARDAR_EVENTO, tenant, booking, "del-panel", None, anterior)
    assert await _evento(db_superuser, turno) is None
    await db_superuser.execute(reserva_bot._GUARDAR_EVENTO, booking, tenant, "de-la-reserva", turno["prof"])
    assert await _evento(db_superuser, turno) == "de-la-reserva"
