"""Evento de Google Calendar de un turno cancelado o movido por el cliente (ARCHITECTURE.md §7.1).

Corre DESPUÉS del commit (`ctx.despues_del_commit`): una API externa no puede ser parte de la transacción ni hacer
fallar el cambio. Vuelve a leer el turno y aplica su estado: `cancelled` borra el evento (si lo había), `confirmed`
lo reescribe en el horario nuevo (o lo crea si el turno todavía no tenía); un `pending` no toca nada, porque un
turno sin aprobar nunca va al calendario, y un cambio que quedó pendiente de aprobación tampoco: el evento sigue
en el horario original. Si Calendar no está configurado, el profesional no conectó el suyo o Google falla, el cambio
queda igual y solo se deja un log sin datos del cliente.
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

logger = logging.getLogger("bot.cambios.calendario")

SQL_LEER_TURNO = """
select b.id, b.status, b.professional_id, b.google_calendar_event_id, b.calendar_id_traspaso,
       lower(b.time_range) as inicio, upper(b.time_range) as fin,
       s.name as servicio, ec.name as cliente, (ec.deleted_at is not null) as anonimizado
from public.bookings b
join public.services s on s.tenant_id = b.tenant_id and s.id = b.service_id
join public.end_customers ec on ec.tenant_id = b.tenant_id and ec.id = b.end_customer_id
where b.id = $1 and b.tenant_id = $2
"""

# El id solo se guarda si el turno sigue con el que se leyó ($4, nulo si no tenía): otra sincronización concurrente (el
# enviador) que ya guardó el suyo no se pisa.
SQL_GUARDAR_EVENTO = (
    "update public.bookings set google_calendar_event_id = $3::text "
    "where id = $1 and tenant_id = $2 and google_calendar_event_id is not distinct from $4::text "
    "and google_calendar_event_id is distinct from $3::text and professional_id = $5"
)
SQL_EVENTO_GUARDADO = "select google_calendar_event_id from public.bookings where tenant_id = $1 and id = $2"


async def _sincronizar(recursos: Recursos, tenant_id: uuid.UUID, booking_id: uuid.UUID, cliente_http) -> None:
    fabrica = recursos.fabrica_calendario or fabrica_calendario_deshabilitada
    # El almacén de secretos usa la conexión: la transacción con el contexto de tenant sigue abierta.
    # El error se relanza afuera: dentro, el ROLLBACK se llevaría lo anotado para limpiar.
    fallo = None
    async with tenant_tx(recursos.pool, tenant_id) as conn:
        fila = await conn.fetchrow(SQL_LEER_TURNO, booking_id, tenant_id)
        if fila is None:
            return
        evento_actual = fila["google_calendar_event_id"]
        estado = fila["status"]
        if estado == "cancelled" and not evento_actual:
            return
        if estado not in ("cancelled", "confirmed"):
            return
        try:
            servicio = fabrica(conn, cliente_http)
        except ErrorConfiguracionCalendar:
            logger.warning("calendario_no_configurado")
            return
        persona = fila["professional_id"]
        propio = id_para_crear(booking_id, fila["calendar_id_traspaso"])
        try:
            if estado == "cancelled":
                resultado = await servicio.retirar_evento(persona, evento_actual)
            else:
                evento = evento_de_turno(
                    servicio=fila["servicio"],
                    cliente_nombre=fila["cliente"],
                    cliente_anonimizado=fila["anonimizado"],
                    inicio=fila["inicio"],
                    fin=fila["fin"],
                    id_externo=evento_actual,
                    id_a_crear=propio,  # el mismo id que usan el dashboard y el enviador
                )
                resultado = await servicio.sincronizar_evento(persona, evento)
        except ErrorCalendar as error:
            # Google pudo escribir aunque la respuesta no haya llegado.
            if estado == "confirmed" and await ya_es_de_otra_persona(conn, tenant_id, booking_id, persona):
                posible = evento_actual or propio
                await retirar_del_anterior(conn, servicio, tenant_id, booking_id, persona, posible)
            fallo = error
        else:
            if resultado.accion in (AccionSync.SIN_CONEXION, AccionSync.IGNORADO):
                return
            guardado = True
            if resultado.event_id != evento_actual:
                hecho = await conn.execute(
                    SQL_GUARDAR_EVENTO, booking_id, tenant_id, resultado.event_id, evento_actual, persona
                )
                guardado = hecho != "UPDATE 0"
            if not resultado.event_id:
                return
            sobra = await ya_es_de_otra_persona(conn, tenant_id, booking_id, persona)
            if not sobra and not guardado and resultado.accion is AccionSync.CREADO:
                sobra = await conn.fetchval(SQL_EVENTO_GUARDADO, tenant_id, booking_id) != resultado.event_id
            if sobra:
                await retirar_del_anterior(conn, servicio, tenant_id, booking_id, persona, resultado.event_id)
    if fallo is not None:
        raise fallo


def sincronizar_cambio(tenant_id: uuid.UUID, booking_id: uuid.UUID) -> AccionPosterior:
    """Acción para `ctx.despues_del_commit`: deja el evento del turno como quedó (borrado, movido o creado)."""

    async def sincronizar(recursos: Recursos, cliente_http) -> None:
        await _sincronizar(recursos, tenant_id, booking_id, cliente_http)

    return accion_de_calendario(sincronizar, logger)
