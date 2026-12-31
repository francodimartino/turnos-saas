"""Configuración del dashboard-backend, leída del entorno y validada al arrancar (no por request).

Variables:
  DASHBOARD_DATABASE_URL   conexión directa como el rol `dashboard_service` (nunca el dueño de las migraciones).
  SUPABASE_URL             URL del proyecto Supabase (https; http solo hacia loopback en desarrollo local).
  SUPABASE_ANON_KEY        anon key, la única clave de Supabase que usa este servicio (login/MFA/invitación).
                           La service_role NO se lee acá: vive solo en el flujo de invitaciones de platform_auth.
  DASHBOARD_ORIGIN         único origen (esquema://host[:puerto]) del dashboard-frontend: lo usa CORS y la
                           comprobación de origen de los métodos que escriben.
  WEB_ORIGIN               origen de la web de reservas (esquema://host[:puerto]), con el que se arman los enlaces que
                           van en los mensajes de WhatsApp. Opcional (defecto https://agendemos.ar); el mismo valor que
                           usa el web-backend.
  COOKIE_SECURE            "true" (defecto) o "false" (solo desarrollo sobre http).
  COOKIE_SAMESITE          "strict" (defecto) o "lax". "none" no se admite.
  SESION_ACTIVIDAD_CLAVE   clave que firma la cookie de actividad de la sesión (al azar, mínimo 32 caracteres).
                           Obligatoria en producción; en desarrollo, si falta, se genera una por proceso.
                           Rotarla corta todas las sesiones.
  DASHBOARD_CLAVE_HMAC     clave (al menos 32 caracteres) con la que se seudonimizan el actor y la IP de los eventos de
                           seguridad (nunca salen en claro). Obligatoria en producción; en desarrollo, si falta, se
                           genera una por proceso. Rotarla solo impide comparar seudónimos de antes y de después.
  COOKIE_REFRESH_MAX_AGE   segundos de vida de la cookie del refresh token (defecto el máximo de la sesión).
  DB_STATEMENT_CACHE_SIZE  "0" si se conecta por el pooler de Supabase en modo transacción (ver platform_tenancy).
  SENTRY_DSN               opcional; vacío = Sentry apagado.
  TURNSTILE_SECRET_KEY     obligatoria en producción (sin ella no arranca); allí, POST /auth/login y
                           /auth/invitacion/aceptar exigen un `turnstile_token` válido de Cloudflare Turnstile, con el
                           hostname de `DASHBOARD_ORIGIN`. Fuera de producción vacía = captcha apagado (el campo es
                           opcional y se ignora).
  ORIGEN_CABECERA_NOMBRE / ORIGEN_CABECERA_SECRETO
                           cabecera secreta que Cloudflare agrega a cada pedido al origen; sin ella, 403 (excepto
                           GET /health). Obligatorias: sin las dos el servicio no arranca. En desarrollo,
                           ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO=1 desactiva la verificación (se rechaza en producción).
                           Con la verificación activa, `CF-Connecting-IP` solo se confía en pedidos que la pasaron.
  LOGIN_IP_HEADER          opcional; "CF-Connecting-IP" o "X-Forwarded-For": header del que se toma la IP real del
                           cliente (sin esto se usa la IP del socket y los headers se ignoran). Otro valor = error.
  LOGIN_PROXIES_CONFIABLES con X-Forwarded-For, cuántos proxies propios hay delante de la app (defecto 1; entero >= 1).
  LOGIN_LIMITE_IP          intentos por IP en la ventana en /auth/login, /auth/mfa/verificar y
                           /auth/invitacion/aceptar (defecto 20; entero >= 1).
  LOGIN_LIMITE_REFRESCO    intentos por IP en la ventana en /auth/refrescar, con contador propio y tope mayor que el
                           del login (defecto 60; entero >= 1): un login agotado no impide renovar la sesión.
  LOGIN_LIMITE_EMAIL       intentos FALLIDOS por email en la ventana en /auth/login (defecto 5; entero >= 1).
  LOGIN_VENTANA_SEG        ventana de ambos límites en segundos (defecto 900; entero >= 1).
  PANEL_LIMITE_PEDIDOS_SESION
                           pedidos por minuto de una misma sesión a la API autenticada (defecto 300; entero >= 1).
  PANEL_LIMITE_PEDIDOS_NEGOCIO
                           pedidos por minuto de un negocio, sumando todas sus sesiones (defecto 900; entero >= 1).
  RESEND_API_KEY           clave de Resend con la que se envían los emails de la cuenta (el enlace para confirmar el
                           email nuevo y el aviso al viejo). Obligatoria en producción; en desarrollo, sin ella ni el
                           remitente, el cambio de email responde 503 `email_no_disponible`.
  EMAIL_REMITENTE          remitente de esos emails: una dirección @agendemos.ar (o `Nombre <dirección>`) con el dominio
                           verificado en Resend. Obligatorio en producción y junto con la clave.
  REAUTENTICACION_TOTP_SEG antigüedad máxima, en segundos, del último código TOTP verificado para las acciones que
                           lo exigen (cambiar la contraseña o el email; defecto 300; entre 30 y la inactividad de la
                           sesión). Sin una verificación reciente responden 403 `reautenticacion_requerida` hasta
                           volver a verificar un código en `/auth/mfa/verificar`.
Un valor inválido (no numérico, 0, negativo, header no soportado) impide arrancar.
La verificación de JWT (SUPABASE_JWT_SECRET o SUPABASE_JWKS_URL, ...) la configura `platform_auth`.
"""

import secrets
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from turnos_config import (
    ConfigInvalida,
    booleano,
    clave_de_actividad,
    clave_de_eventos,
    config_turnstile,
    encabezado_ip,
    entero,
    entero_o_none,
    es_produccion,
    exigir_tls_en_dsn,
    obligatoria,
    remitente_email,
    samesite,
    texto_opcional,
    validar_origen,
    validar_url_supabase,
)
from turnos_email import ConfigEmail
from turnos_http.tope_pedidos import LIMITE_SESION_DEFECTO
from turnos_proteccion_login import ConfigIp, LimitesLogin
from turnos_proteccion_login.limitador import LIMITE_EMAIL_DEFECTO, LIMITE_IP_DEFECTO, VENTANA_SEG_DEFECTO
from turnos_seguridad_http import ConfigOrigen
from turnos_sesion import CookiesSesion, PoliticaSesion
from turnos_sesion.reautenticacion import REAUTENTICACION_TOTP_DEFECTO_SEG

from dashboard_backend.tope_pedidos import LIMITE_NEGOCIO_DEFECTO

# Duración de la sesión del panel (12 horas sin uso y 7 días desde el ingreso): la única definición; la cookie de
# refresco nunca vive más que el máximo. Cambiarla cambia lo que se avisa en `docs/deploy.md`.
POLITICA_SESION = PoliticaSesion(inactividad_seg=12 * 3600, maximo_seg=7 * 24 * 3600)

# Ventana del TOTP reciente: no menor que lo que tarda un humano en leer y escribir un código, ni mayor que la
# inactividad de la sesión (después de eso hay que reautenticarse igual).
REAUTENTICACION_TOTP_MIN_SEG = 30
REAUTENTICACION_TOTP_MAX_SEG = POLITICA_SESION.inactividad_seg

# Plazos del cliente de email: el pedido del panel espera la respuesta del proveedor, así que el tope es corto.
TIMEOUT_EMAIL_CONEXION_SEG = 3.0
TIMEOUT_EMAIL_TOTAL_SEG = 10.0
TIMEOUT_EMAIL_ESPERA_MAXIMA_SEG = 3.0
REINTENTOS_EMAIL = 1

# La web pública de reservas (§2.12).
WEB_ORIGIN_DEFECTO = "https://agendemos.ar"

__all__ = ["POLITICA_SESION", "Config", "ConfigInvalida"]


@dataclass(frozen=True)
class Config:
    database_url: str = field(repr=False)
    supabase_url: str
    supabase_anon_key: str = field(repr=False)
    dashboard_origin: str
    web_origin: str = WEB_ORIGIN_DEFECTO
    cookie_secure: bool = True
    cookie_samesite: str = "strict"
    cookie_refresh_max_age: int = POLITICA_SESION.maximo_seg
    sesion_actividad_clave: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    clave_hmac: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    reloj_sesion: Callable[[], float] = field(default=time.time, repr=False, compare=False)
    statement_cache_size: int | None = None
    sentry_dsn: str | None = field(default=None, repr=False)
    turnstile_secret: str = field(default="", repr=False)
    turnstile_hostname: str = ""
    refresco_limite_ip: int = 60
    # Pedidos por minuto a la API autenticada, por sesión y por negocio.
    pedidos_limite_sesion: int = LIMITE_SESION_DEFECTO
    pedidos_limite_negocio: int = LIMITE_NEGOCIO_DEFECTO
    reautenticacion_totp_seg: int = REAUTENTICACION_TOTP_DEFECTO_SEG
    # Emails de la cuenta (cambio de email). Sin configuración (app armada a mano) responden 503 `email_no_disponible`.
    email: ConfigEmail | None = None
    login_limites: LimitesLogin = LimitesLogin(
        por_ip=LIMITE_IP_DEFECTO, por_email=LIMITE_EMAIL_DEFECTO, ventana_seg=VENTANA_SEG_DEFECTO
    )
    config_ip: ConfigIp = ConfigIp()
    origen: ConfigOrigen = ConfigOrigen()

    @property
    def cookies_sesion(self) -> CookiesSesion:
        """Cookies de sesión de este backend (prefijo `dash_`), con los atributos de esta configuración."""
        return CookiesSesion(
            "dash",
            secure=self.cookie_secure,
            samesite=self.cookie_samesite,
            refresh_max_age=self.cookie_refresh_max_age,
            politica=POLITICA_SESION,
            clave=self.sesion_actividad_clave,
            reloj=self.reloj_sesion,
        )

    @classmethod
    def desde_entorno(cls, entorno: Mapping[str, str]) -> "Config":
        database_url = exigir_tls_en_dsn(
            obligatoria(entorno, "DASHBOARD_DATABASE_URL"), "DASHBOARD_DATABASE_URL", entorno
        )
        supabase_url = validar_url_supabase(obligatoria(entorno, "SUPABASE_URL"))
        anon = obligatoria(entorno, "SUPABASE_ANON_KEY")
        origen = validar_origen(obligatoria(entorno, "DASHBOARD_ORIGIN"), "DASHBOARD_ORIGIN")

        cookie_samesite = samesite(entorno)
        header_ip = encabezado_ip(entorno)
        origen_cf = ConfigOrigen.desde_entorno(entorno)
        turnstile_secret, turnstile_hostname = config_turnstile(entorno, "TURNSTILE_SECRET_KEY", origen)
        proxies = entero(entorno.get("LOGIN_PROXIES_CONFIABLES"), "LOGIN_PROXIES_CONFIABLES", 1)
        limites = LimitesLogin(
            por_ip=entero(entorno.get("LOGIN_LIMITE_IP"), "LOGIN_LIMITE_IP", LIMITE_IP_DEFECTO),
            por_email=entero(entorno.get("LOGIN_LIMITE_EMAIL"), "LOGIN_LIMITE_EMAIL", LIMITE_EMAIL_DEFECTO),
            ventana_seg=entero(entorno.get("LOGIN_VENTANA_SEG"), "LOGIN_VENTANA_SEG", VENTANA_SEG_DEFECTO),
        )

        return cls(
            database_url=database_url,
            supabase_url=supabase_url,
            supabase_anon_key=anon,
            dashboard_origin=origen,
            web_origin=validar_origen(texto_opcional(entorno, "WEB_ORIGIN") or WEB_ORIGIN_DEFECTO, "WEB_ORIGIN"),
            cookie_secure=booleano(entorno.get("COOKIE_SECURE"), "COOKIE_SECURE", True),
            cookie_samesite=cookie_samesite,
            sesion_actividad_clave=clave_de_actividad(entorno),
            clave_hmac=clave_de_eventos(entorno, "DASHBOARD_CLAVE_HMAC"),
            cookie_refresh_max_age=entero(
                entorno.get("COOKIE_REFRESH_MAX_AGE"), "COOKIE_REFRESH_MAX_AGE", POLITICA_SESION.maximo_seg
            ),
            statement_cache_size=entero_o_none(entorno.get("DB_STATEMENT_CACHE_SIZE"), "DB_STATEMENT_CACHE_SIZE"),
            sentry_dsn=texto_opcional(entorno, "SENTRY_DSN") or None,
            turnstile_secret=turnstile_secret,
            turnstile_hostname=turnstile_hostname,
            login_limites=limites,
            config_ip=ConfigIp(
                header=header_ip,
                proxies_confiables=proxies,
                exigir_origen_verificado=origen_cf.activo and header_ip == "cf-connecting-ip",
            ),
            origen=origen_cf,
            refresco_limite_ip=entero(entorno.get("LOGIN_LIMITE_REFRESCO"), "LOGIN_LIMITE_REFRESCO", 60),
            pedidos_limite_sesion=entero(
                entorno.get("PANEL_LIMITE_PEDIDOS_SESION"), "PANEL_LIMITE_PEDIDOS_SESION", LIMITE_SESION_DEFECTO
            ),
            pedidos_limite_negocio=entero(
                entorno.get("PANEL_LIMITE_PEDIDOS_NEGOCIO"), "PANEL_LIMITE_PEDIDOS_NEGOCIO", LIMITE_NEGOCIO_DEFECTO
            ),
            reautenticacion_totp_seg=_ventana_reautenticacion(entorno.get("REAUTENTICACION_TOTP_SEG")),
            email=_config_email(entorno),
        )


def _config_email(entorno: Mapping[str, str]) -> ConfigEmail | None:
    """La config del cliente de email. En producción las dos variables son obligatorias; en desarrollo pueden faltar
    las dos juntas (sin ellas el cambio de email responde 503), pero no una sola."""
    if not es_produccion(entorno) and not texto_opcional(entorno, "RESEND_API_KEY"):
        if texto_opcional(entorno, "EMAIL_REMITENTE"):
            raise ConfigInvalida("EMAIL_REMITENTE necesita también RESEND_API_KEY")
        return None
    return ConfigEmail(
        api_key=obligatoria(entorno, "RESEND_API_KEY"),
        remitente=remitente_email(entorno, "EMAIL_REMITENTE"),
        timeout_conexion=TIMEOUT_EMAIL_CONEXION_SEG,
        timeout_total=TIMEOUT_EMAIL_TOTAL_SEG,
        max_reintentos=REINTENTOS_EMAIL,
        tope_espera=TIMEOUT_EMAIL_ESPERA_MAXIMA_SEG,
    )


def _ventana_reautenticacion(valor: str | None) -> int:
    segundos = entero(valor, "REAUTENTICACION_TOTP_SEG", REAUTENTICACION_TOTP_DEFECTO_SEG)
    if not REAUTENTICACION_TOTP_MIN_SEG <= segundos <= REAUTENTICACION_TOTP_MAX_SEG:
        raise ConfigInvalida(
            f"REAUTENTICACION_TOTP_SEG debe estar entre {REAUTENTICACION_TOTP_MIN_SEG} y {REAUTENTICACION_TOTP_MAX_SEG}"
        )
    return segundos
