"""Etapa posterior al COMMIT de un cambio de turno: Google Calendar, avisos y respuesta (ARCHITECTURE.md §7.1, §2.6).

Sin FastAPI. Se llama con el cambio ya confirmado, fuera de la transacción de la request, y nunca lanza por un fallo
de Calendar o de los avisos: el cambio no se revierte ni se oculta, la respuesta dice qué pasó (`calendario`,
`aviso`) y el rastro queda en los logs y en `audit_log` (`calendar_sync_failed`).

Es la excepción deliberada a "una transacción por request": sincronizar Calendar espera a Google, y ninguna
conexión puede quedar tomada durante esa espera. Por eso el servicio lee la base con transacciones cortas propias
(`ConexionBajoDemanda`), el id del evento se guarda en otra transacción corta y el audit de un fallo de Calendar
(`auditar_aparte`) va en la suya: su propio fallo tampoco puede deshacer un cambio ya confirmado. Evento solo en
`confirmed`: se crea al confirmar, se actualiza al mover y se borra al cancelar.
"""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from platform_audit import registrar
from platform_auth import SesionDashboard
from platform_calendar import AccionSync, ErrorCalendar, ErrorConfiguracionCalendar, ResultadoSync
from platform_tenancy import ConexionBajoDemanda
from turnos_dominio import AvisoLiberado
from turnos_negocio.calendario import id_evento_de_turno
from turnos_negocio.calendario_traspaso import retirar_del_anterior, ya_es_de_otra_persona

from dashboard_backend import turnos as t
from dashboard_backend.avisos_turnos import (
    SIN_AVISO,
    AvisoEncolado,
    OpcionesAvisos,
    abrir_tx,
    avisar,
    avisar_liberados,
)
from dashboard_backend.calendario import FabricaCalendario

_log = logging.getLogger("dashboard_backend.turnos")


@dataclass(frozen=True)
class CambioConfirmado:
    """Lo que dejó una transacción de cambio ya hecha: la fila original y lo que hay que hacer después del COMMIT."""

    fila: Any
    estado: str
    inicio: datetime
    fin: datetime
    sincronizar: bool
    plantilla: str | None
    aviso: AvisoEncolado = SIN_AVISO
    liberados: Sequence[AvisoLiberado] = ()
    motivo: str | None = None  # el del rechazo, para el aviso que se envía al instante


async def auditar_aparte(pool: Any, sesion: SesionDashboard, accion: str, turno_id: uuid.UUID, meta: dict) -> None:
    """Registra en `audit_log` en una transacción propia. Nunca lanza."""
    try:
        async with abrir_tx(pool, sesion) as conn:
            await registrar(conn, accion, "bookings", turno_id, meta)
    except Exception as exc:  # noqa: BLE001 - el cambio ya está confirmado; solo se deja rastro en logs
        _log.error("auditoria_fallida", extra={"accion": accion, "error": type(exc).__name__})


async def _aplicar_a_calendario(servicio: Any, fila: Any, cambio: CambioConfirmado) -> ResultadoSync:
    """Qué hacerle al calendario según el estado: `pending` y `completed` no tocan nada, `confirmed` crea o
    reescribe el evento y `cancelled` lo borra (si lo había)."""
    estado = cambio.estado
    evento = fila["google_calendar_event_id"]
    if estado in ("pending", "completed"):
        return ResultadoSync(AccionSync.IGNORADO, evento)
    if estado == "cancelled":
        return await servicio.retirar_evento(fila["professional_id"], evento)
    if estado != "confirmed":
        raise ErrorCalendar(f"estado de turno desconocido: {estado}")
    return await servicio.sincronizar_evento(
        fila["professional_id"], t.evento_para_calendario(fila, cambio.inicio, cambio.fin)
    )


async def _soltar_si_sobra(
    pool: Any,
    sesion: SesionDashboard,
    fabrica: FabricaCalendario,
    fila: Any,
    evento: str | None,
    *,
    de_mas: bool = False,
) -> None:
    """Retira de la agenda de la persona leída el evento recién escrito si el turno ya es de otra (o si quedó de más
    porque otra sincronización guardó el suyo)."""
    if not evento:
        return
    base = ConexionBajoDemanda(lambda: abrir_tx(pool, sesion))
    persona = fila["professional_id"]
    otra = await ya_es_de_otra_persona(base, sesion.tenant_id, fila["id"], persona)
    if not otra and (not de_mas or await base.fetchval(t.SQL_EVENTO_GUARDADO, sesion.tenant_id, fila["id"]) == evento):
        return
    try:
        async with fabrica(base) as servicio:
            await retirar_del_anterior(base, servicio, sesion.tenant_id, fila["id"], persona, evento)
    except ErrorConfiguracionCalendar:
        await retirar_del_anterior(base, None, sesion.tenant_id, fila["id"], persona, evento)


async def sincronizar_calendario(
    pool: Any, sesion: SesionDashboard, fabrica: FabricaCalendario, cambio: CambioConfirmado
) -> dict[str, Any]:
    """Aplica el estado del turno a Calendar y persiste el id del evento. Nunca lanza: un fallo se registra."""
    fila = cambio.fila
    anterior = fila["google_calendar_event_id"]
    resultado = None
    motivo = None
    try:
        async with fabrica(ConexionBajoDemanda(lambda: abrir_tx(pool, sesion))) as servicio:
            resultado = await _aplicar_a_calendario(servicio, fila, cambio)
    except Exception as exc:  # noqa: BLE001 - Calendar no configurado, token vencido, Google caído...
        motivo = type(exc).__name__
    sin_escritura = (AccionSync.SIN_CONEXION, AccionSync.IGNORADO)
    if motivo is None and resultado is not None and resultado.accion not in sin_escritura:
        try:
            guardado = True
            if resultado.event_id != anterior:
                async with abrir_tx(pool, sesion) as conn:
                    estado = await conn.execute(
                        t.SQL_GUARDAR_EVENTO,
                        sesion.tenant_id,
                        fila["id"],
                        resultado.event_id,
                        anterior,
                        fila["professional_id"],
                    )
                guardado = estado != "UPDATE 0"
            # Sin guardar, un evento recién creado sobra aunque la persona no haya cambiado.
            await _soltar_si_sobra(
                pool,
                sesion,
                fabrica,
                fila,
                resultado.event_id,
                de_mas=not guardado and resultado.accion is AccionSync.CREADO,
            )
        except Exception as exc:  # noqa: BLE001
            motivo = type(exc).__name__
    elif motivo is not None and cambio.estado == "confirmed":
        # Google pudo escribir aunque la respuesta no haya llegado.
        posible = anterior or id_evento_de_turno(fila["id"], fila.get("evento_reemplazado"))
        try:
            await _soltar_si_sobra(pool, sesion, fabrica, fila, posible)
        except Exception as exc:  # noqa: BLE001
            _log.error("calendar_retiro_fallo", extra={"motivo": type(exc).__name__})
    if motivo is not None:
        _log.error("calendar_sync_fallo", extra={"motivo": motivo})
        await auditar_aparte(
            pool, sesion, "calendar_sync_failed", fila["id"], {"estado": cambio.estado, "motivo": motivo}
        )
        return {"estado": "error", "evento": fila["google_calendar_event_id"]}
    assert resultado is not None  # noqa: S101 - estrechamiento de tipo para mypy: sin motivo de error hay resultado
    return {"estado": resultado.accion.value, "evento": resultado.event_id}


async def cerrar(
    pool: Any,
    sesion: SesionDashboard,
    tareas: Any,
    opciones: OpcionesAvisos,
    fabrica_calendario: FabricaCalendario,
    cambio: CambioConfirmado,
) -> dict[str, Any]:
    """Calendar, envío de los avisos ya encolados (el del turno y los de los pendientes liberados) y respuesta."""
    fila = cambio.fila
    calendario: dict[str, Any] = {"estado": "no_aplica"}
    evento = fila["google_calendar_event_id"]
    if cambio.sincronizar and (cambio.estado == "confirmed" or evento):
        sync = await sincronizar_calendario(pool, sesion, fabrica_calendario, cambio)
        evento = sync.pop("evento")
        calendario = sync
    aviso = "no_aplica"
    if cambio.plantilla is not None:
        aviso = await avisar(
            pool, sesion, tareas, opciones, fila, cambio.plantilla, cambio.inicio, cambio.aviso, cambio.motivo
        )
    await avisar_liberados(pool, sesion, tareas, opciones, cambio.liberados)
    return presentar_cambio(cambio, evento, calendario, aviso)


def presentar_cambio(
    cambio: CambioConfirmado, evento: str | None, calendario: dict[str, Any], aviso: str
) -> dict[str, Any]:
    """La respuesta de un cambio ya confirmado, con lo que pasó después del COMMIT (`calendario`, `aviso`)."""
    fila = cambio.fila
    actual = {
        **dict(fila),
        "status": cambio.estado,
        "start_at": cambio.inicio,
        "end_at": cambio.fin,
        "google_calendar_event_id": evento,
    }
    if cambio.estado != "pending":
        actual["pending_expires_at"] = None
    respuesta = t.presentar_turno(actual, fila["customer_deleted_at"] is not None)
    respuesta["calendario"] = calendario
    respuesta["aviso"] = aviso
    return respuesta
