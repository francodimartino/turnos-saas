"""Evento de Google Calendar de un turno que nació `confirmed` (ARCHITECTURE.md §7.1).

Corre DESPUÉS del commit de la reserva (`ctx.despues_del_commit`): una API externa no puede ser parte de la
transacción ni hacer fallar la reserva. Un `pending` nunca llega acá (solo se agenda para `auto`) y, por las
dudas, se vuelve a leer el estado del booking: solo un `confirmed` sin evento se sincroniza. Si Calendar no está
configurado, el profesional no conectó el suyo o Google falla, la reserva queda igual y solo se deja un log sin
datos del cliente.
"""

import logging
import uuid

from platform_calendar import AccionSync, ErrorCalendar, ErrorConfiguracionCalendar
from platform_tenancy import tenant_tx
from turnos_negocio.calendario import evento_de_turno, id_para_crear
from turnos_negocio.calendario_traspaso import retirar_del_anterior, ya_es_de_otra_persona

from turnos_bot.compartido import accion_de_calendario
from turnos_bot.despachador import AccionPosterior, Recursos
from turnos_bot.identidad.calendario import fabrica_calendario_deshabilitada

logger = logging.getLogger("bot.reserva.calendario")

_LEER_BOOKING = """
select b.id, b.status, b.professional_id, b.google_calendar_event_id, b.calendar_id_traspaso,
       lower(b.time_range) as inicio, upper(b.time_range) as fin,
       s.name as servicio, ec.name as cliente
from public.bookings b
join public.services s on s.id = b.service_id
join public.end_customers ec on ec.id = b.end_customer_id
where b.id = $1 and b.tenant_id = $2
"""

# `is null`: si otra sincronización ya guardó un evento, no se pisa.
_GUARDAR_EVENTO = (
    "update public.bookings set google_calendar_event_id = $3 "
    "where id = $1 and tenant_id = $2 and google_calendar_event_id is null and professional_id = $4"
)
_EVENTO_GUARDADO = "select google_calendar_event_id from public.bookings where tenant_id = $1 and id = $2"


async def _sincronizar(recursos: Recursos, tenant_id: uuid.UUID, booking_id: uuid.UUID, cliente_http) -> None:
    fabrica = recursos.fabrica_calendario or fabrica_calendario_deshabilitada
    # El almacén de secretos usa la conexión: la transacción con el contexto de tenant sigue abierta.
    # El error se relanza afuera: dentro, el ROLLBACK se llevaría lo anotado para limpiar.
    fallo = None
    async with tenant_tx(recursos.pool, tenant_id) as conn:
        fila = await conn.fetchrow(_LEER_BOOKING, booking_id, tenant_id)
        if fila is None or fila["status"] != "confirmed" or fila["google_calendar_event_id"]:
            return
        try:
            servicio = fabrica(conn, cliente_http)
        except ErrorConfiguracionCalendar:
            logger.warning("calendario_no_configurado")
            return
        evento = evento_de_turno(
            servicio=fila["servicio"],
            cliente_nombre=fila["cliente"],
            cliente_anonimizado=False,
            inicio=fila["inicio"],
            fin=fila["fin"],
            id_a_crear=id_para_crear(
                booking_id, fila["calendar_id_traspaso"]
            ),  # el mismo id que usan el dashboard y el enviador
        )
        persona = fila["professional_id"]
        try:
            resultado = await servicio.sincronizar_evento(persona, evento)
        except ErrorCalendar as error:
            # Google pudo crearlo aunque la respuesta no haya llegado.
            if await ya_es_de_otra_persona(conn, tenant_id, booking_id, persona):
                await retirar_del_anterior(conn, servicio, tenant_id, booking_id, persona, evento.id_a_crear)
            fallo = error
        else:
            if resultado.accion is AccionSync.CREADO and resultado.event_id:
                hecho = await conn.execute(_GUARDAR_EVENTO, booking_id, tenant_id, resultado.event_id, persona)
                sobra = await ya_es_de_otra_persona(conn, tenant_id, booking_id, persona)
                if not sobra and hecho == "UPDATE 0":
                    sobra = await conn.fetchval(_EVENTO_GUARDADO, tenant_id, booking_id) != resultado.event_id
                if sobra:
                    await retirar_del_anterior(conn, servicio, tenant_id, booking_id, persona, resultado.event_id)
    if fallo is not None:
        raise fallo


def sincronizar_reserva(tenant_id: uuid.UUID, booking_id: uuid.UUID) -> AccionPosterior:
    """Acción para `ctx.despues_del_commit`: crea el evento del turno confirmado y guarda su id."""

    async def sincronizar(recursos: Recursos, cliente_http) -> None:
        await _sincronizar(recursos, tenant_id, booking_id, cliente_http)

    return accion_de_calendario(sincronizar, logger)
