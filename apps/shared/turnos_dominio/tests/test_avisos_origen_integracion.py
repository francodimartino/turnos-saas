"""El origen de la acción contra Postgres real, con los roles reales y de punta a punta hasta el enviador.

Una acción del bot sobre una ficha con Telegram y email verificados termina con un solo destinatario (el email);
la misma acción desde la web o el panel termina con los dos. Una persona que solo tiene Telegram lo recibe igual.
"""

import uuid
from datetime import datetime, timezone

import pytest

from turnos_dominio import encolar_aviso_segun_canales

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

UTC = timezone.utc  # noqa: UP017
INICIO = datetime(2031, 3, 4, 13, 0, tzinfo=UTC)


@pytest.fixture
async def negocio(db_superuser):
    """Un negocio con un turno y dos fichas: una con Telegram y email verificados, otra solo con Telegram."""
    sufijo = uuid.uuid4().hex[:8]
    tenant, profesional, servicio, turno = (uuid.uuid4() for _ in range(4))
    ambos, solo_telegram = uuid.uuid4(), uuid.uuid4()
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug) values ($1, 'Origen', $2)", tenant, f"it-origen-{sufijo}"
    )
    for ficha in (ambos, solo_telegram):
        await db_superuser.execute("insert into public.end_customers (id, tenant_id) values ($1, $2)", ficha, tenant)
    for ficha, canal, identificador in (
        (ambos, "telegram", f"tg-{sufijo}-1"),
        (ambos, "email", f"origen-{sufijo}@mail.test"),
        (solo_telegram, "telegram", f"tg-{sufijo}-2"),
    ):
        await db_superuser.execute(
            "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
            "values ($1, $2, $3, $4, now())",
            tenant,
            ficha,
            canal,
            identificador,
        )
    await db_superuser.execute(
        "insert into public.professionals (id, tenant_id, name) values ($1, $2, 'Ana')", profesional, tenant
    )
    await db_superuser.execute(
        "insert into public.services (id, tenant_id, name, duration_minutes, price) values ($1, $2, 'Corte', 30, 100)",
        servicio,
        tenant,
    )
    await db_superuser.execute(
        "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status) "
        "values ($1, $2, $3, $4, $5, tstzrange('2031-03-04 13:00+00', '2031-03-04 13:30+00'), 'cancelled')",
        turno,
        tenant,
        ambos,
        servicio,
        profesional,
    )
    try:
        yield {"tenant": tenant, "turno": turno, "ambos": ambos, "solo_telegram": solo_telegram}
    finally:
        await db_superuser.execute("delete from public.notification_outbox where tenant_id = $1", tenant)
        await db_superuser.execute("delete from public.bookings where tenant_id = $1", tenant)
        await db_superuser.execute("delete from public.services where tenant_id = $1", tenant)
        await db_superuser.execute("delete from public.professionals where tenant_id = $1", tenant)
        await db_superuser.execute("delete from public.canales_cliente where tenant_id = $1", tenant)
        await db_superuser.execute("delete from public.end_customers where tenant_id = $1", tenant)
        await db_superuser.execute("delete from public.tenants where id = $1", tenant)


async def _encolar(conectar_como, rol, negocio, ficha, origen) -> uuid.UUID:
    conn = await conectar_como(rol)
    async with conn.transaction():
        await conn.execute("select set_config('app.current_tenant_id', $1, true)", str(negocio["tenant"]))
        aviso = await encolar_aviso_segun_canales(
            conn,
            end_customer_id=negocio[ficha],
            plantilla="turno_cancelado",
            booking_id=negocio["turno"],
            inicio=INICIO,
            origen=origen,
        )
    assert aviso.outbox_id is not None
    return aviso.outbox_id


async def _canales_del_enviador(conectar_como, negocio, outbox_id) -> list[str]:
    enviador = await conectar_como("enviador")
    async with enviador.transaction():
        await enviador.execute("select set_config('app.current_tenant_id', $1, true)", str(negocio["tenant"]))
        filas = await enviador.fetch("select channel from public.resolve_outbox_delivery($1)", outbox_id)
    return sorted(f["channel"] for f in filas if f["channel"] is not None)


async def test_una_accion_del_bot_con_telegram_y_email_avisa_solo_por_email(conectar_como, negocio):
    outbox_id = await _encolar(conectar_como, "bot_service", negocio, "ambos", "bot")
    assert await _canales_del_enviador(conectar_como, negocio, outbox_id) == ["email"]


@pytest.mark.parametrize(("rol", "origen"), [("web_reservas", "web"), ("dashboard_service", "panel")])
async def test_la_misma_accion_desde_la_web_o_el_panel_avisa_por_los_dos_canales(conectar_como, negocio, rol, origen):
    outbox_id = await _encolar(conectar_como, rol, negocio, "ambos", origen)
    assert await _canales_del_enviador(conectar_como, negocio, outbox_id) == ["email", "telegram"]


async def test_una_accion_del_bot_sobre_una_ficha_solo_con_telegram_igual_avisa_por_telegram(conectar_como, negocio):
    outbox_id = await _encolar(conectar_como, "bot_service", negocio, "solo_telegram", "bot")
    assert await _canales_del_enviador(conectar_como, negocio, outbox_id) == ["telegram"]


async def test_sin_origen_el_aviso_va_por_todos_los_canales(conectar_como, negocio):
    conn = await conectar_como("bot_service")
    async with conn.transaction():
        await conn.execute("select set_config('app.current_tenant_id', $1, true)", str(negocio["tenant"]))
        aviso = await encolar_aviso_segun_canales(
            conn,
            end_customer_id=negocio["ambos"],
            plantilla="turno_cancelado",
            booking_id=negocio["turno"],
            inicio=INICIO,
        )
    assert await _canales_del_enviador(conectar_como, negocio, aviso.outbox_id) == ["email", "telegram"]
