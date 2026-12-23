"""Punto de entrada del Render Cron Job: `python -m jobs_vencimiento` (cada 15 minutos).

Vence los turnos pendientes y los cambios de horario pendientes, deja sus avisos encolados en el outbox, poda sesiones
del bot, filas ya cerradas del outbox y los datos efímeros de la web vencidos (códigos, registro por IP y fallos de
código a la hora; claves de reserva a las 24 horas). No envía nada: los avisos los envía el servicio enviador.

Variables de entorno (`VARIABLES_DE_ENTORNO`; un test falla si el código lee una que no figura ahí o en
`apps/jobs/.env.example`):

- `SCHEDULER_DATABASE_URL` (obligatoria): conexión como `scheduler_job`.
- `SENTRY_DSN` (opcional): sin DSN no hay Sentry ni monitor de cron.
- `VENCIMIENTO_CRON` (opcional): horario crontab UTC del monitor de cron de Sentry, `*/15 * * * *` por defecto: igual
  al schedule del Cron Job.
- `OUTBOX_RETENCION_DIAS` (opcional, 30): días que se conservan las filas ya cerradas del outbox (de 1 a 365).

Si otra instancia del job ya está corriendo, sale con código 0 sin hacer nada.
Sale con código 1 si algo falló: así Render manda el email de fallo (§6.2).
"""

import asyncio
import logging
import os
import sys

import sentry_sdk
from jobs_comun import eventos
from platform_tenancy import crear_pool
from turnos_config import ConfigInvalida, exigir_tls_en_dsn
from turnos_observabilidad import configurar_logging, iniciar_sentry

from jobs_vencimiento.proceso import (
    CRON_POR_DEFECTO,
    NOMBRE_JOB,
    RETENCION_OUTBOX_DIAS_POR_DEFECTO,
    Resultado,
    ejecutar_con_monitor_vencimiento,
    ejecutar_unico,
)

log = logging.getLogger("jobs_vencimiento")

VARIABLES_DE_ENTORNO = frozenset({"SCHEDULER_DATABASE_URL", "SENTRY_DSN", "VENCIMIENTO_CRON", "OUTBOX_RETENCION_DIAS"})


def _entero(variable: str, defecto: int, minimo: int, maximo: int) -> int:
    """Entero de la variable de entorno; si falta, no es un número o está fuera de rango, el valor por defecto."""
    try:
        valor = int(os.environ.get(variable, defecto))
    except ValueError:
        return defecto
    return valor if minimo <= valor <= maximo else defecto


def _cron() -> str:
    return (os.environ.get("VENCIMIENTO_CRON") or "").strip() or CRON_POR_DEFECTO


async def _correr(dsn: str) -> Resultado:
    # statement_cache_size=0: compatible con el pooler de Supabase en modo transacción (§4.3).
    pool = await crear_pool(dsn, statement_cache_size=0, servicio="jobs")
    try:
        # La retención se acota acá a lo que acepta `prune_notification_outbox` (1..365): un valor fuera de rango haría
        # fallar la poda en cada corrida.
        return await ejecutar_unico(
            pool,
            retencion_outbox_dias=_entero("OUTBOX_RETENCION_DIAS", RETENCION_OUTBOX_DIAS_POR_DEFECTO, 1, 365),
        )
    finally:
        await pool.close()


def main() -> int:
    configurar_logging()
    iniciar_sentry(os.environ.get("SENTRY_DSN"), "jobs-vencimiento")
    dsn = os.environ.get("SCHEDULER_DATABASE_URL")
    if not dsn:
        log.error("falta_configuracion", extra={"variable": "SCHEDULER_DATABASE_URL"})
        return 1
    try:
        exigir_tls_en_dsn(dsn, "SCHEDULER_DATABASE_URL", os.environ)
    except ConfigInvalida as error:
        log.error("configuracion_invalida", extra={"variable": "SCHEDULER_DATABASE_URL", "motivo": str(error)})
        return 1
    try:
        codigo = asyncio.run(ejecutar_con_monitor_vencimiento(lambda: _correr(dsn), cron=_cron())).exit_code
    except Exception as error:  # noqa: BLE001 - cualquier caída del job: reportar y salir con error
        log.error("job_vencimiento_caido", extra={"motivo": type(error).__name__})
        eventos.ejecucion_job(NOMBRE_JOB, ok=False, motivo=eventos.MOTIVO_CAIDO)
        sentry_sdk.capture_exception(error)
        codigo = 1
    sentry_sdk.flush(timeout=5)
    return codigo


if __name__ == "__main__":
    sys.exit(main())
