"""Punto de entrada del Render Cron Job de purga diaria: `python -m jobs_purga` (§5.4.1).

Variables de entorno:
- `PURGE_DATABASE_URL`: conexión como `purge_job` (sin grants sobre tablas).
- `SUPABASE_URL` y `SUPABASE_SERVICE_ROLE_KEY`: `service_role` para eliminar cuentas por la Auth Admin API y para
  borrar el logo del tenant en Supabase Storage (bucket `logos`, timeout de 10 segundos). Sin alguna de las dos el
  job no arranca y el error nombra la variable.
- `SENTRY_DSN` (opcional) y `PURGA_CRON` (opcional, horario crontab UTC del monitor; por defecto el de `proceso`).
- `GOOGLE_OAUTH_*` (opcionales): sin ellas el paso 0 registra
  `calendar_scrub_failed` por configuración y la purga sigue.
- `CALENDAR_SCRUB_UMBRAL_INTENTOS` (5), `CALENDAR_SCRUB_UMBRAL_DIAS` (7), `CALENDAR_SCRUB_LIMITE` (200),
  `CALENDAR_SCRUB_TIMEOUT_SEG` (30) y `CALENDAR_SCRUB_PLAZO_SEG` (600), opcionales: ver `reintento_calendar`.

Si otra instancia de la purga ya está corriendo, sale con código 0 sin hacer nada (`jobs_comun.instancia_unica`).
La purga incluye la poda de `inbound_messages` de más de 7 días.
Tras la purga reintenta las limpiezas de Calendar pendientes. Sale con código 1 si algo falló (incluida una
limpieza que persiste más allá del umbral): así Render manda el email de fallo (§6.2).
"""

import asyncio
import logging
import os
import sys
from typing import Any

import httpx
import sentry_sdk
from jobs_comun import eventos
from platform_admin import ReportadorSentry
from platform_auth import SupabaseAuthAdmin
from platform_tenancy import crear_pool
from turnos_config import exigir_tls_en_dsn
from turnos_observabilidad import configurar_logging, iniciar_sentry
from turnos_seguridad_http import transporte_seguro_para

from jobs_purga.logos import borrador_desde_entorno
from jobs_purga.proceso import (
    CRON_POR_DEFECTO,
    NOMBRE_JOB,
    ResultadoJob,
    config_google_desde_entorno,
    ejecutar_con_monitor,
    ejecutar_job_unico,
    exit_code,
    fabrica_calendario,
)
from jobs_purga.reintento_calendar import ConfigReintento

log = logging.getLogger("jobs_purga")


def crear_cliente_http(url_supabase: str, **opciones_transporte: Any) -> httpx.AsyncClient:
    """Único cliente HTTP del job (Auth Admin de Supabase y Google Calendar): sale por `TransporteSeguro`.

    Los hosts permitidos son el de `SUPABASE_URL` y los de Google; cualquier otro host o una IP privada
    falla antes de enviar el pedido; una redirección no se sigue (el 3xx llega como una respuesta más).
    Una URL de Supabase de loopback en producción lanza `ConfigInvalida` al armarlo.
    """
    return httpx.AsyncClient(timeout=15.0, transport=transporte_seguro_para(url_supabase, **opciones_transporte))


async def _correr() -> ResultadoJob:
    dsn = os.environ.get("PURGE_DATABASE_URL")
    if not dsn:
        raise ValueError("Falta la variable PURGE_DATABASE_URL")
    exigir_tls_en_dsn(dsn, "PURGE_DATABASE_URL", os.environ)  # antes de tocar nada más: sin TLS no arranca
    config_google = config_google_desde_entorno()  # falla al arrancar si quedó a medias o es insegura
    # Antes de crear nada más: una URL de Supabase de loopback en producción hace fallar el arranque, no cada pedido.
    http = crear_cliente_http(os.environ.get("SUPABASE_URL") or "")
    pool = None
    borrar_logo = None
    try:
        cliente_auth = SupabaseAuthAdmin.desde_entorno(os.environ, http=http)
        borrar_logo = borrador_desde_entorno(os.environ)  # el cliente de Storage se crea una vez, al arrancar
        # statement_cache_size=0: compatible con el pooler de Supabase en modo transacción (§4.3).
        pool = await crear_pool(dsn, statement_cache_size=0, servicio="jobs")
        return await ejecutar_job_unico(
            pool,
            cliente_auth,
            fabrica_calendario(config_google, http),
            ReportadorSentry(),
            ConfigReintento.desde_entorno(os.environ),
            borrar_logo=borrar_logo,
        )
    finally:
        await http.aclose()
        if borrar_logo is not None:
            await borrar_logo.cerrar()  # también si falla crear el pool
        if pool is not None:
            await pool.close()


async def _con_monitor() -> ResultadoJob:
    return await ejecutar_con_monitor(_correr, cron=os.environ.get("PURGA_CRON") or CRON_POR_DEFECTO)


def main() -> int:
    configurar_logging()
    iniciar_sentry(os.environ.get("SENTRY_DSN"), "jobs-purga")
    try:
        resultado = asyncio.run(_con_monitor())
        codigo = exit_code(resultado)
        log.info(
            "purga_terminada",
            extra={
                "purgados": resultado.purgados,
                "fallidos": resultado.fallidos,
                # None: la poda falló o la corrida se omitió.
                "mensajes_podados": resultado.purga.mensajes_podados,
                "codigo_error": codigo,
            },
        )
    except Exception as error:  # noqa: BLE001 - cualquier caída del job: reportar y salir con error
        log.error("job_purga_caido", extra={"motivo": type(error).__name__})
        eventos.ejecucion_job(NOMBRE_JOB, ok=False, motivo=eventos.MOTIVO_CAIDO)
        sentry_sdk.capture_exception(error)
        codigo = 1
    sentry_sdk.flush(timeout=5)
    return codigo


if __name__ == "__main__":
    sys.exit(main())
