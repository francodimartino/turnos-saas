"""Configuración del enviador desde el entorno, validada entera al arrancar (ARCHITECTURE.md §2.12, §3.2).

El enviador corre siempre con el rol `enviador`. Variables:

- `ENVIADOR_DATABASE_URL` (obligatoria): conexión como `enviador`.
- `RESEND_API_KEY` y `EMAIL_REMITENTE` (obligatorias): cuenta de Resend y remitente `@agendemos.ar`.
- `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` y `GOOGLE_OAUTH_REDIRECT_URI` (opcionales, las tres juntas):
  el cliente OAuth de Google Calendar, el mismo del dashboard y del bot. Con ellas el enviador sincroniza el calendario
  de los turnos que cambia la web de reservas; sin ninguna, los negocios que conectaron su calendario quedan con esa
  fila fallida (y visible), y una parte sin las otras dos impide arrancar. Solo refresca tokens: no necesita la clave
  de firma del `state` de OAuth. Con ellas se cargan también `CALENDAR_OAUTH_ENTORNO` y
  `GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION`: comprueban al arrancar que desarrollo y producción no comparten cliente.
- `SENTRY_DSN` (opcional): DSN del proyecto `turnos-enviador`; sin DSN no hay Sentry.
- `TELEGRAM_API_BASE_URL` (opcional): solo para un simulador local (`platform_notifications.base_url_api`).
- `ENVIADOR_INTERVALO_SEG` (2): espera entre reclamos cuando hay trabajo; sin trabajo se duplica hasta
  `ENVIADOR_ESPERA_MAXIMA_SEG` (10).
- `ENVIADOR_CONCURRENCIA` (5) filas en simultáneo dentro de un lote de `ENVIADOR_LOTE` (10), y
  `ENVIADOR_CONCURRENCIA_ENVIOS` (10): llamadas externas (Telegram, Resend) simultáneas de todo el lote, sin importar
  cuántos destinatarios tenga cada fila.
- `ENVIADOR_PLAZO_FILA_SEG` (300): tope del envío de una fila; tiene que superar el peor caso de un canal con sus
  reintentos (`peor_caso_de_un_canal`). `ENVIADOR_PLAZO_APAGADO_SEG` (20): lo que se espera a las filas en curso al
  recibir SIGTERM.
- `OUTBOX_ARRIENDO_SEG` (900): lo que una fila reclamada queda fuera del alcance de otra instancia; tiene que superar el
  peor caso del lote. Es también la espera antes de reintentar una fila reprogramada. `OUTBOX_MAX_INTENTOS` (5):
  reclamos antes de dejarla `failed`.

Un valor ausente toma el defecto; uno inválido o fuera de rango impide arrancar, con un mensaje que nombra la
variable y nunca su valor.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

from platform_calendar import ConfigGoogle, ErrorConfiguracionCalendar, validar_credenciales_por_entorno
from platform_notifications import BACKOFF_POR_DEFECTO, TOPE_RETRY_AFTER_POR_DEFECTO, base_url_api
from turnos_config import (
    ConfigInvalida,
    exigir_tls_en_dsn,
    obligatoria,
    remitente_email,
    texto_opcional,
    validar_origen,
)
from turnos_email import ConfigEmail

ROL = "enviador"
SERVICIO = "turnos-enviador"
VARIABLE_DSN = "ENVIADOR_DATABASE_URL"
# Tiempo que el plazo de la fila le deja al bucle para cerrarla después de que `procesar` corta sus canales.
MARGEN_CIERRE_SEG = 30.0
TIMEOUT_TELEGRAM_SEG = 10.0
# Tope de todo lo que se le pide a Google para sincronizar un turno (refrescar el token y escribir el evento, cada
# pedido con su propio timeout de `TIMEOUT_TELEGRAM_SEG`): pasado ese tiempo la llamada se corta y cuenta como fallo
# transitorio. Entra holgado en el plazo de la fila.
PLAZO_CALENDARIO_SEG = 40.0
# La web pública, para el enlace privado que va dentro del aviso de cambio de persona (se cambia con `WEB_ORIGIN`).
WEB_ORIGIN_DEFECTO = "https://agendemos.ar"
VARIABLES_GOOGLE = (
    "GOOGLE_OAUTH_CLIENT_ID",
    "GOOGLE_OAUTH_CLIENT_SECRET",
    "GOOGLE_OAUTH_REDIRECT_URI",
    "CALENDAR_OAUTH_ENTORNO",
    "GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION",
)


def peor_caso_de_un_canal(timeout_pedido_seg: float) -> float:
    """Lo más que puede tardar el envío a un destinatario con la política de reintentos del outbox: el primer intento y
    cada reintento tardan hasta `timeout_pedido_seg`, entre ellos se espera el backoff y un 429 espera hasta
    `TOPE_RETRY_AFTER_POR_DEFECTO` en lugar del backoff (el peor caso es que todos los reintentos sean 429)."""
    reintentos = len(BACKOFF_POR_DEFECTO)
    return (reintentos + 1) * timeout_pedido_seg + reintentos * max(
        TOPE_RETRY_AFTER_POR_DEFECTO, max(BACKOFF_POR_DEFECTO)
    )


@dataclass(frozen=True)
class Config:
    dsn: str = field(repr=False)
    sentry_dsn: str | None = field(repr=False)
    email: ConfigEmail
    google: ConfigGoogle | None
    base_url_telegram: str
    intervalo_seg: float
    espera_maxima_seg: float
    concurrencia: int
    lote: int
    concurrencia_envios: int
    plazo_fila_seg: float
    plazo_apagado_seg: float
    arriendo_seg: int
    max_intentos: int
    origen_web: str = WEB_ORIGIN_DEFECTO  # la web de reservas, para el enlace del aviso de cambio de persona

    @classmethod
    def desde_entorno(cls, entorno: Mapping[str, str]) -> "Config":
        dsn = _dsn_del_enviador(obligatoria(entorno, VARIABLE_DSN), entorno)
        intervalo = _decimal(entorno, "ENVIADOR_INTERVALO_SEG", 2.0, 0.1, 60.0)
        concurrencia = _entero(entorno, "ENVIADOR_CONCURRENCIA", 5, 1, 50)
        lote = _entero(entorno, "ENVIADOR_LOTE", 10, 1, 500)
        plazo_fila = _decimal(entorno, "ENVIADOR_PLAZO_FILA_SEG", 300.0, 10.0, 3600.0)
        arriendo = _entero(entorno, "OUTBOX_ARRIENDO_SEG", 900, 30, 86400)
        email = ConfigEmail(
            api_key=obligatoria(entorno, "RESEND_API_KEY"),
            remitente=remitente_email(entorno, "EMAIL_REMITENTE"),
            max_reintentos=0,  # los reintentos los decide la política del outbox, no el cliente de email
        )
        # Un destinatario con todos sus reintentos tiene que entrar en el plazo de la fila: si no, un 429 con espera
        # larga cortaría el envío de un canal que todavía podía salir.
        peor_canal = peor_caso_de_un_canal(max(TIMEOUT_TELEGRAM_SEG, email.timeout_total))
        if plazo_fila < peor_canal:
            raise ConfigInvalida(
                f"ENVIADOR_PLAZO_FILA_SEG debe ser al menos {peor_canal:g} s (el peor caso de un canal con reintentos)"
            )
        # Peor caso de un lote: cada tanda de `concurrencia` filas tarda hasta el plazo de la fila más el margen de
        # cierre del bucle. Si el arriendo vence antes de que termine la última, otra instancia
        # reclamaría una fila todavía en envío.
        peor_caso = (plazo_fila + MARGEN_CIERRE_SEG) * math.ceil(lote / concurrencia)
        if arriendo <= peor_caso:
            raise ConfigInvalida(
                f"OUTBOX_ARRIENDO_SEG debe superar {peor_caso:g} s (el plazo de la fila por las tandas del lote)"
            )
        return cls(
            dsn=dsn,
            sentry_dsn=texto_opcional(entorno, "SENTRY_DSN") or None,
            email=email,
            google=_config_google(entorno),
            base_url_telegram=_base_url_telegram(entorno),
            intervalo_seg=intervalo,
            espera_maxima_seg=_decimal(entorno, "ENVIADOR_ESPERA_MAXIMA_SEG", max(10.0, intervalo), intervalo, 300.0),
            concurrencia=concurrencia,
            lote=lote,
            concurrencia_envios=_entero(entorno, "ENVIADOR_CONCURRENCIA_ENVIOS", 10, 1, 100),
            plazo_fila_seg=plazo_fila,
            plazo_apagado_seg=_decimal(entorno, "ENVIADOR_PLAZO_APAGADO_SEG", 20.0, 1.0, 120.0),
            arriendo_seg=arriendo,
            max_intentos=_entero(entorno, "OUTBOX_MAX_INTENTOS", 5, 2, 20),
            origen_web=_origen_web(entorno),
        )


def _dsn_del_enviador(dsn: str, entorno: Mapping[str, str]) -> str:
    """Rechaza una conexión que no sea del rol `enviador` (o `enviador.<ref>`, el usuario del pooler de Supabase).

    La garantía real es `verificar_rol`, que comprueba el rol efectivo en la base al arrancar y en cada `/health`.
    """
    usuario = urlsplit(dsn).username
    if usuario is None or unquote(usuario).split(".", 1)[0] != ROL:
        raise ConfigInvalida(f"{VARIABLE_DSN} debe conectar con el rol {ROL}")
    return exigir_tls_en_dsn(dsn, VARIABLE_DSN, entorno)


def _config_google(entorno: Mapping[str, str]) -> ConfigGoogle | None:
    """El cliente OAuth de Google: `None` sin ninguna de las tres variables; con algunas pero no todas, no arranca."""
    valores = {nombre: texto_opcional(entorno, nombre) for nombre in VARIABLES_GOOGLE}
    if not any(valores.values()):
        return None
    faltan = [nombre for nombre, valor in valores.items() if not valor]
    if faltan:
        raise ConfigInvalida("faltan variables de Google Calendar: " + ", ".join(faltan))
    try:
        validar_credenciales_por_entorno(valores)
    except ErrorConfiguracionCalendar as error:
        raise ConfigInvalida(str(error)) from None
    return ConfigGoogle(
        client_id=valores["GOOGLE_OAUTH_CLIENT_ID"] or "",
        client_secret=valores["GOOGLE_OAUTH_CLIENT_SECRET"] or "",
        redirect_uri=valores["GOOGLE_OAUTH_REDIRECT_URI"] or "",
    )


def _origen_web(entorno: Mapping[str, str]) -> str:
    """`WEB_ORIGIN`: la web de reservas, con la misma regla y el mismo valor por defecto que el panel."""
    return validar_origen(texto_opcional(entorno, "WEB_ORIGIN") or WEB_ORIGIN_DEFECTO, "WEB_ORIGIN")


def _base_url_telegram(entorno: Mapping[str, str]) -> str:
    try:
        return base_url_api(entorno)
    except ValueError:
        raise ConfigInvalida("TELEGRAM_API_BASE_URL solo admite http hacia una máquina local") from None


def _decimal(entorno: Mapping[str, str], nombre: str, defecto: float, minimo: float, maximo: float) -> float:
    crudo = texto_opcional(entorno, nombre)
    if not crudo:
        return defecto
    try:
        valor = float(crudo)
    except ValueError:
        raise ConfigInvalida(f"{nombre} debe ser un número") from None
    if not math.isfinite(valor) or not minimo <= valor <= maximo:
        raise ConfigInvalida(f"{nombre} debe estar entre {minimo:g} y {maximo:g}")
    return valor


def _entero(entorno: Mapping[str, str], nombre: str, defecto: int, minimo: int, maximo: int) -> int:
    crudo = texto_opcional(entorno, nombre)
    if not crudo:
        return defecto
    try:
        valor = int(crudo)
    except ValueError:
        raise ConfigInvalida(f"{nombre} debe ser un entero") from None
    if not minimo <= valor <= maximo:
        raise ConfigInvalida(f"{nombre} debe estar entre {minimo} y {maximo}")
    return valor
