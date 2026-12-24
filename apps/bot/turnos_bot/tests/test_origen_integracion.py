"""El origen de la acción del bot, de punta a punta contra Postgres real.

Cuando la persona reserva, cancela o mueve un turno desde el bot, la respuesta ya le llegó por el chat: el aviso del
outbox queda marcado con origen `bot` y, si la ficha tiene un email verificado, el enviador lo manda solo por email.
Una ficha que solo tiene Telegram sigue recibiendo su aviso por Telegram. Telegram simulado; datos inventados.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from turnos_bot.reserva import flujo as flujo_reserva
from turnos_bot.tests import test_cambios_integracion as cambios
from turnos_bot.tests import test_reserva_integracion as base

pytestmark = pytest.mark.integracion

pool_bot = base.pool_bot
escenarios = base.escenarios
clave_hmac = base.clave_hmac
locales = base.locales
Bot = base.Bot
TEL_1 = base.TEL_1


async def _agregar_email(db, e, usuario: str) -> None:
    persona = await cambios._cliente(db, e, usuario)
    await db.execute(
        "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
        "values ($1, $2, 'email', $3, now())",
        e.tenant_id,
        persona,
        f"{uuid.uuid4().hex[:8]}@example.test",
    )


async def _avisos_al_cliente(db, tenant_id) -> list:
    return await db.fetch(
        "select id, template, status, origen from public.notification_outbox "
        "where tenant_id = $1 and destino = 'cliente' order by created_at, id",
        tenant_id,
    )


async def _canales_de_envio(conectar_como, tenant_id, outbox_id) -> list[str]:
    enviador = await conectar_como("enviador")
    async with enviador.transaction():
        await enviador.execute("select set_config('app.current_tenant_id', $1, true)", str(tenant_id))
        filas = await enviador.fetch("select channel from public.resolve_outbox_delivery($1)", outbox_id)
    return sorted(f["channel"] for f in filas if f["channel"] is not None)


def _mensajes(llamadas: list[dict]) -> list[str]:
    return [ll["cuerpo"]["text"] for ll in llamadas if ll["url"].endswith("/sendMessage")]


async def _limpiar_outbox(db, tenants) -> None:
    await db.execute("delete from public.notification_outbox where tenant_id = any($1::uuid[])", tenants)


async def _accion_del_bot(pool_bot, db, e, la, accion: str, usuario: str):
    """Hace `accion` desde el bot y devuelve las llamadas a Telegram de su último paso."""
    bot = Bot(pool_bot)
    inicio, _ = base._dia_de_atencion()
    if accion == "reservar":
        await base.hasta_confirmar(bot, e, usuario, la.s_auto, la.profesional, inicio)
        return await bot.boton(e, usuario, "rsv:ok")
    turno = await cambios._sembrar_turno(db, e, la, usuario, la.s_auto, inicio)
    if accion == "cancelar":
        return await bot.boton(e, usuario, f"cam:cc:{turno}")
    _, epoch = await cambios._elegir_horario(bot, e, usuario, turno)
    await bot.boton(e, usuario, f"cam:h:{epoch}")
    return await bot.boton(e, usuario, "cam:ok")


@pytest.mark.parametrize("accion", ["reservar", "cancelar", "mover"])
async def test_la_accion_del_bot_sobre_una_persona_con_telegram_y_email_avisa_solo_por_email(
    pool_bot, db_superuser, conectar_como, locales, accion
):
    (a, la), _ = locales
    try:
        bot = Bot(pool_bot)
        await bot.alta(a, "6001", TEL_1)
        await _agregar_email(db_superuser, a, "6001")
        llamadas = await _accion_del_bot(pool_bot, db_superuser, a, la, accion, "6001")

        assert len(_mensajes(llamadas)) == 1  # una sola respuesta en el chat
        (aviso,) = await _avisos_al_cliente(db_superuser, a.tenant_id)
        assert aviso["origen"] == "bot" and aviso["status"] == "pending"
        assert await _canales_de_envio(conectar_como, a.tenant_id, aviso["id"]) == ["email"]
    finally:
        await _limpiar_outbox(db_superuser, [a.tenant_id])


@pytest.mark.parametrize("accion", ["reservar", "cancelar", "mover"])
async def test_la_accion_del_bot_sobre_una_persona_solo_con_telegram_igual_avisa_por_telegram(
    pool_bot, db_superuser, locales, accion
):
    (a, la), _ = locales
    try:
        bot = Bot(pool_bot)
        await bot.alta(a, "6002", TEL_1)
        llamadas = await _accion_del_bot(pool_bot, db_superuser, a, la, accion, "6002")

        assert len(_mensajes(llamadas)) >= 1
        (aviso,) = await _avisos_al_cliente(db_superuser, a.tenant_id)
        # con un único Telegram la respuesta del chat es el aviso: se envió y la fila quedó cerrada
        assert (aviso["origen"], aviso["status"]) == ("bot", "sent")
    finally:
        await _limpiar_outbox(db_superuser, [a.tenant_id])


async def test_confirmar_dos_veces_la_reserva_no_duplica_el_aviso_ni_la_respuesta(
    pool_bot, db_superuser, conectar_como, locales
):
    (a, la), _ = locales
    try:
        bot = Bot(pool_bot)
        await bot.alta(a, "6003", TEL_1)
        await _agregar_email(db_superuser, a, "6003")
        inicio, _ = base._dia_de_atencion()
        await base.hasta_confirmar(bot, a, "6003", la.s_auto, la.profesional, inicio)
        primera = await bot.boton(a, "6003", "rsv:ok")
        segunda = await bot.boton(a, "6003", "rsv:ok")

        assert flujo_reserva.TEXTO_CONFIRMADO in "\n".join(_mensajes(primera))
        assert flujo_reserva.TEXTO_CONFIRMADO not in "\n".join(_mensajes(segunda))
        assert len(await _avisos_al_cliente(db_superuser, a.tenant_id)) == 1
        assert len(await base.bookings(db_superuser, a.tenant_id)) == 1
    finally:
        await _limpiar_outbox(db_superuser, [a.tenant_id])


async def test_el_aviso_de_la_accion_del_bot_de_un_negocio_no_cambia_los_de_otro(
    pool_bot, db_superuser, conectar_como, locales
):
    (a, la), (b, _) = locales
    try:
        bot = Bot(pool_bot)
        await bot.alta(a, "6004", TEL_1)
        await _agregar_email(db_superuser, a, "6004")
        await _accion_del_bot(pool_bot, db_superuser, a, la, "reservar", "6004")
        assert await _avisos_al_cliente(db_superuser, b.tenant_id) == []
    finally:
        await _limpiar_outbox(db_superuser, [a.tenant_id, b.tenant_id])


# --- el aviso de vencimiento al cliente cuyo turno pendiente se libera ---------------------------------------------


async def _liberar_desde_el_bot(pool_bot, db, e, la, accion: str, dueno: str, actor: str) -> None:
    """El cliente `actor` reserva o mueve un turno sobre el horario de un pendiente vencido de `dueno`."""
    bot = Bot(pool_bot)
    inicio, _ = base._dia_de_atencion()
    if accion == "reservar":
        await base._pendiente_de(db, e, la, dueno, inicio, timedelta(minutes=-5))
        await base.hasta_confirmar(bot, e, actor, la.s_auto, la.profesional, inicio)
        await bot.boton(e, actor, "rsv:ok")
        return
    turno = await cambios._sembrar_turno(db, e, la, actor, la.s_auto, inicio)
    _, epoch = await cambios._elegir_horario(bot, e, actor, turno)
    nuevo = datetime.fromtimestamp(epoch, timezone.utc)  # noqa: UP017
    await base._pendiente_de(db, e, la, dueno, nuevo, timedelta(minutes=-5))
    await bot.boton(e, actor, f"cam:h:{epoch}")
    await bot.boton(e, actor, "cam:ok")


async def _aviso_de_vencimiento(db, tenant_id):
    filas = [f for f in await _avisos_al_cliente(db, tenant_id) if f["template"] == "turno_vencido"]
    assert len(filas) == 1
    return filas[0]


@pytest.mark.parametrize("accion", ["reservar", "mover"])
async def test_el_aviso_al_liberado_por_el_bot_lleva_origen_bot_y_con_email_no_se_repite_por_telegram(
    pool_bot, db_superuser, conectar_como, locales, accion
):
    (a, la), _ = locales
    try:
        bot = Bot(pool_bot)
        await bot.alta(a, "6101", TEL_1)
        await bot.alta(a, "6102", base.TEL_2)
        await _agregar_email(db_superuser, a, "6101")
        await _liberar_desde_el_bot(pool_bot, db_superuser, a, la, accion, "6101", "6102")

        aviso = await _aviso_de_vencimiento(db_superuser, a.tenant_id)
        assert aviso["origen"] == "bot" and aviso["status"] == "pending"
        assert await _canales_de_envio(conectar_como, a.tenant_id, aviso["id"]) == ["email"]
    finally:
        await _limpiar_outbox(db_superuser, [a.tenant_id])


@pytest.mark.parametrize("accion", ["reservar", "mover"])
async def test_el_aviso_al_liberado_por_el_bot_con_solo_telegram_igual_se_envia_por_telegram(
    pool_bot, db_superuser, locales, accion
):
    (a, la), _ = locales
    try:
        bot = Bot(pool_bot)
        await bot.alta(a, "6103", TEL_1)
        await bot.alta(a, "6104", base.TEL_2)
        await _liberar_desde_el_bot(pool_bot, db_superuser, a, la, accion, "6103", "6104")

        aviso = await _aviso_de_vencimiento(db_superuser, a.tenant_id)
        assert (aviso["origen"], aviso["status"]) == ("bot", "sent")
    finally:
        await _limpiar_outbox(db_superuser, [a.tenant_id])
