"""Orquestación del Cron Job de purga diaria (ARCHITECTURE.md §5.4.1, §6.1, §6.2).

La cascada vive en `platform_admin.purgar_tenants_vencidos`; acá solo se arma lo que necesita el job:

- el servicio de Google Calendar para el paso 0 (si faltan las variables OAuth del proyecto Google, el paso 0 no
  puede limpiar nada: cada evento queda registrado como `calendar_scrub_failed` con motivo de configuración y la
  purga sigue, en vez de caerse el job entero);
- el borrado del logo del tenant en Supabase Storage (`jobs_purga.logos`), que la cascada invoca antes de marcar
  el tenant como `purged`;
- el log estructurado `tenant_purge_step` (evento obligatorio, sin PII);
- el monitor de cron de Sentry: check-in `in_progress` al iniciar y `ok`/`error` al terminar;
- una sola instancia a la vez (`ejecutar_job_unico`): la segunda sale con código 0 y deja el evento `job_omitido`;
- el código de salida: 0 solo si la corrida fue limpia, para que Render avise por email cuando falla (§6.2).
"""

import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from jobs_comun import Checkin, instancia_unica
from jobs_comun import ejecutar_con_monitor as monitor_cron
from platform_admin import BorrarLogo, ReportadorErrores, ResultadoPurga, purgar_tenants_vencidos
from platform_admin.auth_admin import ClienteAuthEliminacion
from platform_calendar import (
    ConfigGoogle,
    EventoNoLimpiado,
    TextoNeutro,
    crear_calendario,
)
from platform_secrets import crear_almacen
from sentry_sdk.crons import capture_checkin
from turnos_negocio.calendario import TEXTO_EVENTO_ANONIMIZADO
from turnos_observabilidad import log_evento_obligatorio

from jobs_purga.anclaje import anclar_cadenas
from jobs_purga.reintento_calendar import ConfigReintento, ResultadoLimpiezas, reintentar_limpiezas

log = logging.getLogger("jobs_purga")

# Nombre del candado de una sola instancia (`jobs_comun.instancia_unica`).
NOMBRE_JOB = "purga"
MONITOR_SLUG = "purga-diaria-tenants"
MOTIVO_CALENDAR_SIN_CONFIGURAR = "calendar_no_configurado"

# Horario por defecto del monitor (UTC, el huso de Render). Tiene que coincidir con el schedule del Cron Job.
CRON_POR_DEFECTO = "0 6 * * *"
_MARGEN_MINUTOS = 60
_DURACION_MAXIMA_MINUTOS = 30


@dataclass(frozen=True)
class ResultadoJob:
    """La purga de tenants más el reintento de limpiezas de Calendar: el job es limpio si ambos lo fueron."""

    purga: ResultadoPurga
    limpiezas: ResultadoLimpiezas
    ancla_ok: bool = True  # False si no se pudieron leer las cabezas de la cadena de auditoría para anclarlas
    omitido: bool = False  # otra instancia ya corría: esta salió sin hacer nada

    @property
    def ok(self) -> bool:
        return self.purga.ok and self.limpiezas.ok and self.ancla_ok

    @property
    def purgados(self) -> int:
        return self.purga.purgados

    @property
    def fallidos(self) -> int:
        return self.purga.fallidos


def exit_code(resultado: ResultadoPurga | ResultadoJob) -> int:
    """0 si la corrida fue limpia (ningún tenant, la poda ni las limpiezas persistentes fallaron); 1 si no, para
    que Render avise."""
    return 0 if resultado.ok else 1


def log_paso_purga(evento: str, **campos: Any) -> None:
    """`log_paso` de la cascada: el evento obligatorio `tenant_purge_step` (§6.3), que rechaza campos de PII."""
    log_evento_obligatorio(evento, **campos)


class _CalendarioSinConfigurar:
    """Paso 0 sin credenciales del proyecto Google: no puede limpiar nada, y lo dice evento por evento."""

    async def anonimizar_eventos(
        self, pares: list[tuple[uuid.UUID, str]], texto: TextoNeutro
    ) -> list[EventoNoLimpiado]:
        return [EventoNoLimpiado(i, e, MOTIVO_CALENDAR_SIN_CONFIGURAR) for i, e in pares]


def config_google_desde_entorno() -> ConfigGoogle | None:
    """Config de Google del job, decidida UNA vez al arrancar: `None` = Google sin configurar.

    Con la configuración a medias o insegura lanza `ErrorConfiguracionCalendar` (el job no arranca) con un mensaje
    que nombra la variable.
    """
    return ConfigGoogle.opcional_desde_entorno(requiere_state=False)


def fabrica_calendario(config: ConfigGoogle | None, http: Any) -> Callable[[Any], Any]:
    """Fábrica de servicio de calendario por conexión (la que pide `purgar_tenants_vencidos`).

    Con la configuración de Google arma el servicio real sobre el Vault de esa conexión; sin ella (`None`),
    devuelve uno que marca todos los eventos como no limpiados por configuración (el job sigue y la purga no se
    frena). No lee el entorno: la config llega ya decidida.
    """
    if config is None:
        log.warning("calendar_sin_configurar")
        return lambda conn: _CalendarioSinConfigurar()
    return lambda conn: crear_calendario(config, crear_almacen(conn), http)


def fabrica_calendario_desde_entorno(http: Any) -> Callable[[Any], Any]:
    """Lee la config de Google del entorno (una vez) y arma con ella la fábrica de calendario."""
    return fabrica_calendario(config_google_desde_entorno(), http)


async def ejecutar_con_monitor(
    operacion: Callable[[], Awaitable[Any]],
    *,
    checkin: Checkin = capture_checkin,
    reloj: Callable[[], float] = time.monotonic,
    cron: str = CRON_POR_DEFECTO,
) -> Any:
    """Corre `operacion` dentro del monitor de cron de Sentry de la purga (sin DSN no hace nada)."""
    return await monitor_cron(
        operacion,
        checkin=checkin,
        reloj=reloj,
        cron=cron,
        monitor_slug=MONITOR_SLUG,
        margen_minutos=_MARGEN_MINUTOS,
        duracion_maxima_minutos=_DURACION_MAXIMA_MINUTOS,
    )


async def ejecutar(
    pool: Any,
    cliente_auth: ClienteAuthEliminacion,
    fabrica_calendario: Callable[[Any], Any],
    reportador: ReportadorErrores,
    *,
    borrar_logo: BorrarLogo,
) -> ResultadoPurga:
    """Una corrida de la purga con el pool de `purge_job`, el log obligatorio y el reportador inyectados."""
    return await purgar_tenants_vencidos(
        pool,
        cliente_auth,
        fabrica_calendario,
        texto_neutro=TEXTO_EVENTO_ANONIMIZADO,
        borrar_logo=borrar_logo,
        reportador=reportador,
        log_paso=log_paso_purga,
    )


async def ejecutar_job(
    pool: Any,
    cliente_auth: ClienteAuthEliminacion,
    fabrica_calendario: Callable[[Any], Any],
    reportador: ReportadorErrores,
    config_reintento: ConfigReintento | None = None,
    *,
    borrar_logo: BorrarLogo,
) -> ResultadoJob:
    """La corrida completa del Cron Job: purga de tenants vencidos y, después, reintento de las limpiezas de
    Calendar pendientes (la purga primero: lo que ella no logre limpiar queda listado para el reintento de mañana)
    y, al final, el anclaje de las cabezas de la cadena de auditoría (si falla, la purga y los reintentos ya se
    hicieron)."""
    purga = await ejecutar(pool, cliente_auth, fabrica_calendario, reportador, borrar_logo=borrar_logo)
    limpiezas = await reintentar_limpiezas(
        pool, fabrica_calendario, reportador, config_reintento, texto_neutro=TEXTO_EVENTO_ANONIMIZADO
    )
    ancla_ok = await anclar_cadenas(pool, reportador)
    return ResultadoJob(purga, limpiezas, ancla_ok)


async def ejecutar_job_unico(
    pool: Any,
    cliente_auth: ClienteAuthEliminacion,
    fabrica_calendario: Callable[[Any], Any],
    reportador: ReportadorErrores,
    config_reintento: ConfigReintento | None = None,
    *,
    borrar_logo: BorrarLogo,
) -> ResultadoJob:
    """`ejecutar_job` solo si ninguna otra instancia de la purga está corriendo: si la hay, sale limpia sin tocar nada.

    `pool` necesita al menos dos conexiones: una la retiene el candado hasta el final de la corrida."""
    async with instancia_unica(pool, NOMBRE_JOB) as unica:
        if not unica:
            log.info("job_omitido", extra={"job": NOMBRE_JOB, "motivo": "otra_instancia_en_curso"})
            return ResultadoJob(ResultadoPurga(tenants=(), mensajes_podados=None), ResultadoLimpiezas(), omitido=True)
        return await ejecutar_job(
            pool, cliente_auth, fabrica_calendario, reportador, config_reintento, borrar_logo=borrar_logo
        )
