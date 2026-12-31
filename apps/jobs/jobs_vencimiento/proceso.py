"""Vencimiento de turnos `pending`, de cambios de horario pendientes y poda de sesiones del bot, del outbox y de los
datos efímeros de la web (ARCHITECTURE.md §5.4.1, §3.2, §6.1, §6.4).

`scheduler_job` no tiene grants sobre ninguna tabla: todo pasa por funciones SECURITY DEFINER
(`tenants_con_vencimientos`, `expire_pending_bookings`, `revert_expired_booking_changes`, `prune_bot_sessions`,
`prune_notification_outbox`, `podar_datos_web_vencidos`, `podar_lista_espera_vencida`, `podar_enlaces_turno_vencidos`,
`podar_envios_manuales_vencidos`, `podar_pedidos_codigo_web_global`).
Este módulo no ejecuta SQL propio sobre tablas.

El job vence y encola; no envía nada. Un negocio por vez: primero lista los negocios con algo para vencer
(`tenants_con_vencimientos`) y, por cada uno y en su propia transacción, 1) vence sus turnos `pending` cuyo
`pending_expires_at` pasó (`expire_pending_bookings(tenant_id)`): el turno pasa a `cancelled` y, en la misma sentencia,
el aviso `turno_vencido` queda encolado en el outbox para toda ficha vigente con al menos un canal verificado de un
tenant activo, con el primer intento inmediato; 2) revierte sus cambios de horario pendientes vencidos
(`revert_expired_booking_changes(tenant_id)`): el turno conserva su horario original y el aviso
`cambio_horario_vencido` se encola igual; si ese horario original ya pasó, el turno se cancela y se encolan
`cambio_horario_vencido_cancelado` (a la persona) y `aviso_negocio_cambio_vencido_cancelado` (al negocio).
Después, para toda la base, poda las sesiones del bot, las filas ya cerradas del outbox y los datos efímeros de la
web de todos los negocios, tengan tráfico o no
(`podar_datos_web_vencidos`: códigos, registro de reservas por IP y fallos de código a la hora; claves de
reserva a las 24 horas; solicitudes de cambio de email del panel vencidas hace más de 24 horas; sesiones de la web 24
horas después de dejar de valer, sin informar cuántas), la lista de espera con sus avisos de hueco
(`podar_lista_espera_vencida`: 30 días después de la fecha pedida u ofrecida), los enlaces de turno con sus
confirmaciones (`podar_enlaces_turno_vencidos`: 30 días después de la fecha del turno) y el registro de envíos manuales
(`podar_envios_manuales_vencidos`: 12 meses después de confirmado el envío) y las filas del tope general de pedidos
de código de más de una hora (`podar_pedidos_codigo_web_global`), cada una en su propia transacción.
Quien reclama las filas y las envía por todos los canales verificados es el servicio enviador: el job no reclama el
outbox, no habla con Telegram ni con email y no lee credenciales ni datos de clientes (las funciones solo le devuelven
ids de turno y de fila).

Cada paso de cada negocio se aísla: si uno falla se reporta y se loguea con su `tenant_id` (solo el tipo del error, sin
datos personales) y los demás negocios y pasos siguen, y el job termina con código 1 para que Render envíe el email de
fallo (§6.2). Una fila problemática de un negocio no frena el vencimiento de los demás. Un turno vencido nunca pierde
su aviso por un fallo posterior: la fila ya está en el outbox.

Una sola instancia a la vez (`ejecutar_unico`): un candado de Postgres por job; la segunda sale con código 0 y deja
el evento `job_omitido`. Una corrida cortada a la mitad no deja negocios a medio vencer (cada negocio y cada paso
son su propia transacción) y volver a correrla termina el trabajo sin duplicar avisos.

Cada turno vencido o cambio revertido deja en la misma sentencia su fila de `audit_log` con el negocio de ese turno, y
la corrida loguea un evento `vencimiento_negocio` por negocio con vencimientos (su `tenant_id` y solo contadores).
"""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from jobs_comun import ejecutar_con_monitor, eventos, instancia_unica
from sentry_sdk.crons import capture_checkin
from turnos_observabilidad import reportar_a_sentry

log = logging.getLogger("jobs_vencimiento")

# Días que el outbox conserva las filas ya cerradas (`prune_notification_outbox`; la base acepta de 1 a 365).
RETENCION_OUTBOX_DIAS_POR_DEFECTO = 30

# Monitor de cron de Sentry (mismo helper que la purga). El horario tiene que coincidir con el schedule del Cron
# Job. Margen y duración máxima acotados al intervalo de 15 minutos.
# Nombre del candado de una sola instancia (`jobs_comun.instancia_unica`).
NOMBRE_JOB = "vencimiento"
MONITOR_SLUG = "vencimiento-turnos"
CRON_POR_DEFECTO = "*/15 * * * *"
_MARGEN_MINUTOS = 5
_DURACION_MAXIMA_MINUTOS = 12

# Poda global de los datos efímeros de la web: sin parámetros, devuelve cuántas filas borró de cada tabla.
SQL_PODA_WEB = "select codigos, reservas_ip, fallos, claves, cambios_email from public.podar_datos_web_vencidos()"
# Poda de la lista de espera y de los avisos de hueco, 30 días después de la fecha pedida u ofrecida.
SQL_PODA_ESPERA = "select pedidos, avisos from public.podar_lista_espera_vencida()"
# Poda de los enlaces de turno y de las confirmaciones de asistencia, 30 días después de la fecha del turno.
SQL_PODA_ENLACES = "select enlaces, confirmaciones from public.podar_enlaces_turno_vencidos()"
# Poda del registro de envíos manuales, 12 meses después de confirmado el envío.
SQL_PODA_ENVIOS = "select public.podar_envios_manuales_vencidos()"
# Poda del tope general de pedidos de código (huellas de email e IP), que sin pedidos nuevos no se limpia solo.
SQL_PODA_PEDIDOS_GLOBALES = "select public.podar_pedidos_codigo_web_global()"

Reportar = Callable[..., None]


@dataclass
class Resultado:
    vencidos: int = 0  # turnos pending pasados a cancelled
    avisos_encolados: int = 0  # de ellos, los que quedaron con su aviso en el outbox
    sin_aviso: int = 0  # los que no tenían a quién avisar (sin canal verificado, ficha anonimizada, tenant inactivo)
    cambios_vencidos: int = 0  # cambios de horario pendientes vencidos (revertidos o con el turno cancelado)
    cambios_avisos_encolados: int = 0
    cambios_sin_aviso: int = 0
    sesiones_borradas: int = 0
    outbox_podadas: int = 0
    web_codigos_borrados: int = 0  # poda global de la web: códigos de verificación vencidos
    web_reservas_ip_borradas: int = 0
    web_fallos_borrados: int = 0  # intentos fallidos de código ya fuera de su ventana
    web_claves_borradas: int = 0  # claves de idempotencia de reservas de más de 24 horas
    web_cambios_email_borrados: int = 0  # solicitudes de cambio de email del panel vencidas hace más de 24 horas
    espera_pedidos_borrados: int = 0  # pedidos de lista de espera de más de 30 días
    espera_avisos_borrados: int = 0  # avisos de hueco de más de 30 días
    enlaces_turno_borrados: int = 0  # enlaces de turnos de más de 30 días
    confirmaciones_borradas: int = 0  # confirmaciones de asistencia de turnos de más de 30 días
    envios_manuales_borrados: int = 0  # registros de envíos manuales de más de 12 meses
    web_pedidos_globales_borrados: int = 0  # filas del tope general de pedidos de código de más de una hora
    fallos: int = 0
    omitida: bool = False  # otra instancia ya corría: esta salió sin hacer nada

    @property
    def exit_code(self) -> int:
        return 1 if self.fallos else 0

    @property
    def ok(self) -> bool:
        return not self.fallos


def _fallo(r: Resultado, reportar: Reportar, descripcion: str, error: Exception, tenant_id: Any = None) -> None:
    r.fallos += 1
    campos: dict[str, str] = {"descripcion": descripcion, "motivo": type(error).__name__}
    etiquetas = {"motivo": type(error).__name__}
    if tenant_id is not None:
        campos["tenant_id"] = etiquetas["tenant_id"] = str(tenant_id)
    reportar(descripcion, **etiquetas)
    log.error("vencimiento_fallo", extra=campos)


async def _vencer(pool: Any, sql: str, tenant_id: Any) -> tuple[list[Any], int]:
    """Corre una función de vencimiento de UN negocio, en su propia transacción, y devuelve (las filas, cuántas con
    aviso encolado). Cada fila trae el negocio de su turno: la base audita cada vencimiento con ese `tenant_id`."""
    async with pool.acquire() as conn:
        filas = await conn.fetch(sql, tenant_id)
    return filas, sum(1 for fila in filas if fila["outbox_id"] is not None)


def _loguear_negocio(tenant_id: Any, turnos: list[Any], cambios: list[Any]) -> None:
    """Un evento por negocio con vencimientos, con su `tenant_id` y solo contadores (ni turnos ni fichas)."""
    if not turnos and not cambios:
        return
    con_aviso = sum(1 for f in turnos if f["outbox_id"] is not None)
    cambios_con_aviso = sum(1 for f in cambios if f["outbox_id"] is not None)
    log.info(
        "vencimiento_negocio",
        extra={
            "tenant_id": str(tenant_id),
            "vencidos": len(turnos),
            "avisos_encolados": con_aviso,
            "sin_aviso": len(turnos) - con_aviso,
            "cambios_vencidos": len(cambios),
            "cambios_avisos_encolados": cambios_con_aviso,
            "cambios_sin_aviso": len(cambios) - cambios_con_aviso,
        },
    )


async def _vencer_negocio(pool: Any, tenant_id: Any, r: Resultado, reportar: Reportar) -> None:
    """Vence los turnos y revierte los cambios de UN negocio. Cada paso falla por separado y sin frenar a los demás."""
    turnos: list[Any] = []
    cambios: list[Any] = []
    try:
        turnos, con_aviso = await _vencer(pool, "select * from public.expire_pending_bookings($1)", tenant_id)
        r.vencidos += len(turnos)
        r.avisos_encolados += con_aviso
    except Exception as error:  # noqa: BLE001 - sin vencer no hay nada que avisar, pero el resto de la corrida sigue
        _fallo(r, reportar, "no se pudo vencer turnos", error, tenant_id)
    try:
        cambios, con_aviso = await _vencer(pool, "select * from public.revert_expired_booking_changes($1)", tenant_id)
        r.cambios_vencidos += len(cambios)
        r.cambios_avisos_encolados += con_aviso
    except Exception as error:  # noqa: BLE001
        _fallo(r, reportar, "no se pudo vencer cambios de horario", error, tenant_id)
    _loguear_negocio(tenant_id, turnos, cambios)


async def ejecutar(
    pool: Any,
    *,
    reportar: Reportar = reportar_a_sentry,
    retencion_outbox_dias: int = RETENCION_OUTBOX_DIAS_POR_DEFECTO,
) -> Resultado:
    """Una corrida del job. `pool` es un pool asyncpg conectado como `scheduler_job`."""
    r = Resultado()
    try:
        async with pool.acquire() as conn:
            negocios = [
                fila["tenant_id"]
                for fila in await conn.fetch("select tenant_id from public.tenants_con_vencimientos()")
            ]
    except Exception as error:  # noqa: BLE001 - sin la lista no se vence nada, pero la poda sigue
        _fallo(r, reportar, "no se pudo listar los negocios con vencimientos", error)
        negocios = []
    for tenant_id in negocios:
        await _vencer_negocio(pool, tenant_id, r, reportar)
    r.sin_aviso = r.vencidos - r.avisos_encolados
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
    try:
        async with pool.acquire() as conn:
            borrados = await conn.fetchrow(SQL_PODA_WEB)
        if borrados:
            r.web_codigos_borrados = int(borrados["codigos"] or 0)
            r.web_reservas_ip_borradas = int(borrados["reservas_ip"] or 0)
            r.web_fallos_borrados = int(borrados["fallos"] or 0)
            r.web_claves_borradas = int(borrados["claves"] or 0)
            r.web_cambios_email_borrados = int(borrados["cambios_email"] or 0)
    except Exception as error:  # noqa: BLE001 - la poda de la web es independiente: lo anterior ya quedó hecho
        _fallo(r, reportar, "no se pudo podar los datos efímeros de la web", error)
    try:
        async with pool.acquire() as conn:
            borrados = await conn.fetchrow(SQL_PODA_ESPERA)
        if borrados:
            r.espera_pedidos_borrados = int(borrados["pedidos"] or 0)
            r.espera_avisos_borrados = int(borrados["avisos"] or 0)
    except Exception as error:  # noqa: BLE001
        _fallo(r, reportar, "no se pudo podar la lista de espera", error)
    try:
        async with pool.acquire() as conn:
            borrados = await conn.fetchrow(SQL_PODA_ENLACES)
        if borrados:
            r.enlaces_turno_borrados = int(borrados["enlaces"] or 0)
            r.confirmaciones_borradas = int(borrados["confirmaciones"] or 0)
    except Exception as error:  # noqa: BLE001
        _fallo(r, reportar, "no se pudo podar los enlaces de turno", error)
    try:
        async with pool.acquire() as conn:
            r.envios_manuales_borrados = int(await conn.fetchval(SQL_PODA_ENVIOS) or 0)
    except Exception as error:  # noqa: BLE001
        _fallo(r, reportar, "no se pudo podar los envíos manuales", error)
    try:
        async with pool.acquire() as conn:
            r.web_pedidos_globales_borrados = int(await conn.fetchval(SQL_PODA_PEDIDOS_GLOBALES) or 0)
    except Exception as error:  # noqa: BLE001
        _fallo(r, reportar, "no se pudo podar el tope general de pedidos", error)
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
            "web_codigos_borrados": r.web_codigos_borrados,
            "web_reservas_ip_borradas": r.web_reservas_ip_borradas,
            "web_fallos_borrados": r.web_fallos_borrados,
            "web_claves_borradas": r.web_claves_borradas,
            "web_cambios_email_borrados": r.web_cambios_email_borrados,
            "espera_pedidos_borrados": r.espera_pedidos_borrados,
            "espera_avisos_borrados": r.espera_avisos_borrados,
            "enlaces_turno_borrados": r.enlaces_turno_borrados,
            "confirmaciones_borradas": r.confirmaciones_borradas,
            "envios_manuales_borrados": r.envios_manuales_borrados,
            "web_pedidos_globales_borrados": r.web_pedidos_globales_borrados,
        },
    )
    return r


async def ejecutar_unico(
    pool: Any,
    *,
    reportar: Reportar = reportar_a_sentry,
    retencion_outbox_dias: int = RETENCION_OUTBOX_DIAS_POR_DEFECTO,
) -> Resultado:
    """`ejecutar` solo si ninguna otra instancia del job está corriendo: si la hay, sale limpia sin tocar nada.

    `pool` necesita al menos dos conexiones: una la retiene el candado hasta el final de la corrida."""
    async with instancia_unica(pool, NOMBRE_JOB) as unica:
        if not unica:
            log.info("job_omitido", extra={"job": NOMBRE_JOB, "motivo": "otra_instancia_en_curso"})
            eventos.ejecucion_job(NOMBRE_JOB, ok=True, motivo=eventos.MOTIVO_OMITIDO)
            return Resultado(omitida=True)
        resultado = await ejecutar(pool, reportar=reportar, retencion_outbox_dias=retencion_outbox_dias)
        eventos.ejecucion_job(NOMBRE_JOB, ok=resultado.ok, motivo=None if resultado.ok else eventos.MOTIVO_CON_FALLOS)
        return resultado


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
