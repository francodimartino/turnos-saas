"""Vencimiento de turnos `pending`, de cambios de horario pendientes y poda de sesiones del bot (ARCHITECTURE.md
§5.4.1, §3.2, §6.1, §6.4).

`scheduler_job` no tiene grants sobre ninguna tabla: todo pasa por funciones SECURITY DEFINER
(`expire_pending_bookings`, `revert_expired_booking_changes`, `prune_bot_sessions`, `prune_notification_outbox`).
Este módulo no ejecuta SQL propio sobre tablas.

El job vence y encola; no envía nada. Orden: 1) vencer los turnos `pending` cuyo `pending_expires_at` pasó
(`expire_pending_bookings`): el turno pasa a `cancelled` y, en la misma sentencia, el aviso `turno_vencido` queda
encolado en el outbox para toda ficha vigente con al menos un canal verificado de un tenant activo, con el primer
intento inmediato; 2) revertir los cambios de horario pendientes vencidos (`revert_expired_booking_changes`): el
turno conserva su horario original y el aviso `cambio_horario_vencido` se encola igual; 3) podar las sesiones del bot
y las filas ya cerradas del outbox. Quien reclama las filas y las envía por todos los canales verificados es el
servicio enviador: el job no reclama el outbox, no habla con Telegram ni con email y no lee credenciales ni datos de
clientes (las funciones solo le devuelven ids de turno y de fila).

Cada paso se aísla: si uno falla se reporta (solo el tipo del error, sin datos personales) y los demás siguen, y el
job termina con código 1 para que Render envíe el email de fallo (§6.2). Un turno vencido nunca pierde su aviso por un
fallo posterior: la fila ya está en el outbox.

Cada turno vencido o cambio revertido deja en la misma sentencia su fila de `audit_log` con el negocio de ese
turno, y la corrida loguea un evento `vencimiento_negocio` por negocio con vencimientos (su `tenant_id` y solo
contadores).
"""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from jobs_comun import ejecutar_con_monitor
from sentry_sdk.crons import capture_checkin
from turnos_observabilidad import reportar_a_sentry

log = logging.getLogger("jobs_vencimiento")

# Días que el outbox conserva las filas ya cerradas (`prune_notification_outbox`; la base acepta de 1 a 365).
RETENCION_OUTBOX_DIAS_POR_DEFECTO = 30

# Monitor de cron de Sentry (mismo helper que la purga). El horario tiene que coincidir con el schedule del Cron
# Job. Margen y duración máxima acotados al intervalo de 15 minutos.
MONITOR_SLUG = "vencimiento-turnos"
CRON_POR_DEFECTO = "*/15 * * * *"
_MARGEN_MINUTOS = 5
_DURACION_MAXIMA_MINUTOS = 12

Reportar = Callable[..., None]


@dataclass
class Resultado:
    vencidos: int = 0  # turnos pending pasados a cancelled
    avisos_encolados: int = 0  # de ellos, los que quedaron con su aviso en el outbox
    sin_aviso: int = 0  # los que no tenían a quién avisar (sin canal verificado, ficha anonimizada, tenant inactivo)
    cambios_vencidos: int = 0  # cambios de horario pendientes revertidos al horario original
    cambios_avisos_encolados: int = 0
    cambios_sin_aviso: int = 0
    sesiones_borradas: int = 0
    outbox_podadas: int = 0
    fallos: int = 0

    @property
    def exit_code(self) -> int:
        return 1 if self.fallos else 0

    @property
    def ok(self) -> bool:
        return not self.fallos


def _fallo(r: Resultado, reportar: Reportar, descripcion: str, error: Exception) -> None:
    r.fallos += 1
    reportar(descripcion, motivo=type(error).__name__)
    log.error("vencimiento_fallo", extra={"descripcion": descripcion, "motivo": type(error).__name__})


async def _vencer(pool: Any, sql: str) -> tuple[list[Any], int, int]:
    """Corre una función de vencimiento y devuelve (las filas, cuántos vencieron, de ellos cuántos quedaron con aviso
    encolado). Cada fila trae el negocio de su turno: la base audita cada vencimiento con ese `tenant_id`."""
    async with pool.acquire() as conn:
        filas = await conn.fetch(sql)
    return filas, len(filas), sum(1 for fila in filas if fila["outbox_id"] is not None)


@dataclass
class _PorNegocio:
    vencidos: int = 0
    avisos_encolados: int = 0
    cambios_vencidos: int = 0
    cambios_avisos_encolados: int = 0


def _loguear_por_negocio(turnos: list[Any], cambios: list[Any]) -> None:
    """Un evento por negocio con vencimientos, con su `tenant_id` y solo contadores (ni turnos ni fichas)."""
    por_negocio: dict[str, _PorNegocio] = {}
    for filas, es_cambio in ((turnos, False), (cambios, True)):
        for fila in filas:
            c = por_negocio.setdefault(str(fila["tenant_id"]), _PorNegocio())
            con_aviso = int(fila["outbox_id"] is not None)
            if es_cambio:
                c.cambios_vencidos += 1
                c.cambios_avisos_encolados += con_aviso
            else:
                c.vencidos += 1
                c.avisos_encolados += con_aviso
    for tenant_id, c in sorted(por_negocio.items()):
        log.info(
            "vencimiento_negocio",
            extra={
                "tenant_id": tenant_id,
                "vencidos": c.vencidos,
                "avisos_encolados": c.avisos_encolados,
                "sin_aviso": c.vencidos - c.avisos_encolados,
                "cambios_vencidos": c.cambios_vencidos,
                "cambios_avisos_encolados": c.cambios_avisos_encolados,
                "cambios_sin_aviso": c.cambios_vencidos - c.cambios_avisos_encolados,
            },
        )


async def ejecutar(
    pool: Any,
    *,
    reportar: Reportar = reportar_a_sentry,
    retencion_outbox_dias: int = RETENCION_OUTBOX_DIAS_POR_DEFECTO,
) -> Resultado:
    """Una corrida del job. `pool` es un pool asyncpg conectado como `scheduler_job`."""
    r = Resultado()
    turnos: list[Any] = []
    cambios: list[Any] = []
    try:
        turnos, r.vencidos, r.avisos_encolados = await _vencer(pool, "select * from public.expire_pending_bookings()")
    except Exception as error:  # noqa: BLE001 - sin vencer no hay nada que avisar, pero el resto de la corrida sigue
        _fallo(r, reportar, "no se pudo vencer turnos", error)
    r.sin_aviso = r.vencidos - r.avisos_encolados
    try:
        cambios, r.cambios_vencidos, r.cambios_avisos_encolados = await _vencer(
            pool, "select * from public.revert_expired_booking_changes()"
        )
    except Exception as error:  # noqa: BLE001
        _fallo(r, reportar, "no se pudo vencer cambios de horario", error)
    r.cambios_sin_aviso = r.cambios_vencidos - r.cambios_avisos_encolados
    try:
        async with pool.acquire() as conn:
            r.sesiones_borradas = int(await conn.fetchval("select public.prune_bot_sessions()") or 0)
    except Exception as error:  # noqa: BLE001
        _fallo(r, reportar, "no se pudo podar sesiones del bot", error)
    try:
        async with pool.acquire() as conn:
            r.outbox_podadas = int(
                await conn.fetchval("select public.prune_notification_outbox($1)", retencion_outbox_dias) or 0
            )
    except Exception as error:  # noqa: BLE001
        _fallo(r, reportar, "no se pudo podar el outbox de avisos", error)
    _loguear_por_negocio(turnos, cambios)
    log.info(
        "vencimiento_terminado",
        extra={
            "vencidos": r.vencidos,
            "avisos_encolados": r.avisos_encolados,
            "sin_aviso": r.sin_aviso,
            "cambios_vencidos": r.cambios_vencidos,
            "cambios_avisos_encolados": r.cambios_avisos_encolados,
            "cambios_sin_aviso": r.cambios_sin_aviso,
            "fallos": r.fallos,
            "sesiones_borradas": r.sesiones_borradas,
            "outbox_podadas": r.outbox_podadas,
        },
    )
    return r


async def ejecutar_con_monitor_vencimiento(
    operacion: Callable[[], Awaitable[Resultado]],
    *,
    checkin: Callable[..., str | None] = capture_checkin,
    cron: str = CRON_POR_DEFECTO,
) -> Resultado:
    """Corre `operacion` dentro del monitor de cron de Sentry del job de vencimiento (sin DSN no hace nada)."""
    return await ejecutar_con_monitor(
        operacion,
        checkin=checkin,
        cron=cron,
        monitor_slug=MONITOR_SLUG,
        margen_minutos=_MARGEN_MINUTOS,
        duracion_maxima_minutos=_DURACION_MAXIMA_MINUTOS,
    )
