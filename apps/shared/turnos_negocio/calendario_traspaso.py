"""El turno pasó a otra persona mientras se escribía su evento en Google Calendar.

Quien escribe el evento (el panel y el bot; el enviador tiene su propio camino) lo hizo en la agenda de quien atendía
cuando leyó el turno. El traspaso pudo sacar ese evento antes de que la escritura llegara, y reescribir un evento
borrado lo revive. Por eso, después de hablar con Google, se vuelve a mirar quién atiende y, si es otra persona, se
retira el evento de la agenda anterior; si no se puede, queda anotado para la limpieza diaria.
"""

import logging
import uuid
from typing import Any

from platform_audit import registrar
from platform_calendar import AccionSync
from turnos_dominio import encolar_sincronizacion_calendario

_log = logging.getLogger("turnos_negocio.calendario_traspaso")

SQL_PERSONA = "select professional_id from public.bookings where tenant_id = $1 and id = $2"
SQL_EVENTO = "select google_calendar_event_id from public.bookings where tenant_id = $1 and id = $2"
SQL_INTEGRACION = "select public.find_integration('google_calendar', $1)"


async def ya_es_de_otra_persona(conn: Any, tenant_id: uuid.UUID, turno_id: uuid.UUID, persona: uuid.UUID) -> bool:
    actual = await conn.fetchval(SQL_PERSONA, tenant_id, turno_id)
    return actual is not None and actual != persona


def limpieza_de_traspaso(
    turno_id: uuid.UUID, persona: uuid.UUID, evento: str, integracion: uuid.UUID | None
) -> dict[str, str]:
    """Lo que la limpieza diaria necesita para borrar el evento de la agenda anterior."""
    datos = {
        "event_id": evento,
        "professional_id": str(persona),
        "booking_id": str(turno_id),
        "motivo": "traspaso",
    }
    if integracion is not None:
        datos["integration_id"] = str(integracion)
    return datos


async def reponer_si_lo_guarda(conn: Any, tenant_id: uuid.UUID, turno_id: uuid.UUID, evento: str) -> None:
    """Después de retirar: dos personas pueden compartir el mismo Google, y entonces se borró también el vigente. Si el
    turno guarda ese id, se encola su sincronización, que repone el evento que falte."""
    if await conn.fetchval(SQL_EVENTO, tenant_id, turno_id) == evento:
        await encolar_sincronizacion_calendario(conn, booking_id=turno_id, primer_intento_en_segundos=0)


async def retirar_del_anterior(
    conn: Any, servicio: Any, tenant_id: uuid.UUID, turno_id: uuid.UUID, anterior: uuid.UUID, evento: str
) -> None:
    """Saca `evento` de la agenda de `anterior` o lo deja anotado. `servicio` es `None` si no se pudo armar."""
    integracion = await conn.fetchval(SQL_INTEGRACION, anterior)
    if servicio is not None:
        try:
            retiro = await servicio.retirar_evento(anterior, evento)
            if retiro.accion is not AccionSync.SIN_CONEXION:
                _log.warning("evento_sobrante_retirado")
                await reponer_si_lo_guarda(conn, tenant_id, turno_id, evento)
                return
        except Exception as error:  # noqa: BLE001 - Google o la conexión: queda anotado
            _log.warning("evento_sobrante_sin_retirar", extra={"error": type(error).__name__})
    await registrar(
        conn,
        "calendar_scrub_pending",
        "bookings",
        turno_id,
        limpieza_de_traspaso(turno_id, anterior, evento, integracion),
    )
