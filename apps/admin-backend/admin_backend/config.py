"""Configuración del admin-backend, leída del entorno y validada al arrancar (no por request).

Variables:
  ADMIN_DATABASE_URL       conexión directa como el rol `platform_admin` (nunca el dueño de las migraciones).
  ADMIN_READONLY_DATABASE_URL  conexión directa como el rol `platform_admin_readonly` (solo SELECT): pool aparte, solo
                           para la impersonación de solo lectura (§2.11.4, §3.2).
  SUPABASE_URL             URL del proyecto Supabase (https; http solo hacia loopback en desarrollo local).
  SUPABASE_ANON_KEY        anon key: la única clave de Supabase que usa el proxy de login/MFA.
  ADMIN_ORIGIN             único origen (esquema://host[:puerto]) del admin-frontend: lo usan CORS y la
                           comprobación de origen de los métodos que escriben.
  COOKIE_SECURE            "true" (defecto) o "false" (solo desarrollo sobre http).
  COOKIE_SAMESITE          "strict" (defecto) o "lax". "none" no se admite.
  SESION_ACTIVIDAD_CLAVE   clave que firma la cookie de actividad de la sesión (al azar, mínimo 32 caracteres).
                           Obligatoria en producción; en desarrollo, si falta, se genera una por proceso.
                           Rotarla corta todas las sesiones.
  ADMIN_CLAVE_HMAC         clave (al menos 32 caracteres) con la que se seudonimizan el actor y la IP de los eventos de
                           seguridad (nunca salen en claro). Obligatoria en producción; en desarrollo, si falta, se
                           genera una por proceso. Rotarla solo impide comparar seudónimos de antes y de después.
  COOKIE_REFRESH_MAX_AGE   segundos de vida de la cookie del refresh token (defecto el máximo de la sesión).
  DB_STATEMENT_CACHE_SIZE  "0" si se conecta por el pooler de Supabase en modo transacción (ver platform_tenancy).
  SENTRY_DSN               opcional; vacío = Sentry apagado.
  LOGIN_LIMITE_IP          intentos por IP en la ventana, en /auth/login y /auth/mfa/verificar
                           (defecto 20). Entero positivo; si es inválido el servicio no arranca.
  LOGIN_LIMITE_REFRESCO    intentos por IP en la ventana en /auth/refrescar, con contador propio y tope mayor que el
                           del login (defecto 60), para que un login agotado no impida renovar la sesión.
  LOGIN_LIMITE_EMAIL       intentos FALLIDOS por email en la ventana, en /auth/login (defecto 5).
  LOGIN_VENTANA_SEG        ventana de los límites, en segundos (defecto 900).
  LOGIN_IP_HEADER          vacío (defecto) = IP del socket; "CF-Connecting-IP" o "X-Forwarded-For" para tomarla del
                           proxy delante del servicio. Sin esta variable el header se ignora (se puede falsificar).
  LOGIN_PROXIES_CONFIABLES con X-Forwarded-For, cuántos proxies propios hay delante (defecto 1).
  ORIGEN_CABECERA_NOMBRE / ORIGEN_CABECERA_SECRETO
                           cabecera secreta que Cloudflare agrega a cada pedido al origen; sin ella, 403 (excepto
                           GET /health). Obligatorias: sin las dos el servicio no arranca. En desarrollo,
                           ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO=1 desactiva la verificación (se rechaza en producción).
                           Con la verificación activa, `CF-Connecting-IP` solo se confía en pedidos que la pasaron.
  REAUTENTICACION_TOTP_SEG antigüedad máxima, en segundos, del último código TOTP verificado para las acciones
                           críticas del panel (defecto 300; de 30 a 1800). Pasada la ventana responden 403
                           `reautenticacion_requerida` hasta volver a verificar un código en `/auth/mfa/verificar`.
  RESEND_API_KEY / EMAIL_REMITENTE
                           clave de Resend y remitente de los avisos por email de alta y baja de un factor (defensa de
                           seguridad). Obligatorias en producción; fuera de ella, las dos juntas o ninguna.
  ADMIN_LIMITE_PEDIDOS_SESION
                           pedidos por minuto de una sesión a la API autenticada (`tope_pedidos`); pasado el tope
                           responde 429 `demasiados_pedidos`. Defecto 300. Entero positivo; si es inválido el servicio
                           no arranca.
  TURNSTILE_SECRET_KEY     secret de Cloudflare Turnstile. Obligatoria en producción (sin ella no arranca); fuera de
                           producción, vacía = captcha apagado. Con valor, el login exige `turnstile_token` válido
                           y en producción también que el hostname sea el de `ADMIN_ORIGIN`.

`SUPABASE_SERVICE_ROLE_KEY` NO se lee acá: solo la usa `platform_auth.SupabaseAuthAdmin` (Auth Admin API,
invitaciones), construido en `main.py`, y no se guarda en `Config` para que no llegue a logs ni a reprs.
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
from turnos_proteccion_login import ConfigIp
from turnos_seguridad_http import ConfigOrigen
from turnos_sesion import CookiesSesion, PoliticaSesion
from turnos_sesion.reautenticacion import REAUTENTICACION_TOTP_DEFECTO_SEG

from admin_backend.tope_pedidos import LIMITE_SESION_DEFECTO

# Duración de la sesión del panel (30 minutos sin uso y 8 horas desde el ingreso): la única definición; la cookie de
# refresco nunca vive más que el máximo. Cambiarla cambia lo que se avisa en `docs/deploy.md`.
POLITICA_SESION = PoliticaSesion(inactividad_seg=30 * 60, maximo_seg=8 * 3600)


# Ventana del TOTP reciente de las acciones críticas: no menor que lo que tarda un humano en leer y escribir un código,
# ni mayor que la inactividad de la sesión (después de eso hay que reautenticarse igual).
REAUTENTICACION_TOTP_MIN_SEG = 30
REAUTENTICACION_TOTP_MAX_SEG = POLITICA_SESION.inactividad_seg

__all__ = ["POLITICA_SESION", "Config", "ConfigInvalida"]


@dataclass(frozen=True)
class Config:
    database_url: str = field(repr=False)
    supabase_url: str
    supabase_anon_key: str = field(repr=False)
    admin_origin: str
    readonly_database_url: str = field(default="", repr=False)
    cookie_secure: bool = True
    cookie_samesite: str = "strict"
    cookie_refresh_max_age: int = POLITICA_SESION.maximo_seg
    sesion_actividad_clave: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    clave_hmac: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    reloj_sesion: Callable[[], float] = field(default=time.time, repr=False, compare=False)
    statement_cache_size: int | None = None
    sentry_dsn: str | None = field(default=None, repr=False)
    login_limite_ip: int = 20
    login_limite_email: int = 5
    login_ventana_seg: int = 900
    refresco_limite_ip: int = 60
    reautenticacion_totp_seg: int = REAUTENTICACION_TOTP_DEFECTO_SEG
    pedidos_limite_sesion: int = LIMITE_SESION_DEFECTO
    turnstile_secret_key: str = field(default="", repr=False)
    turnstile_hostname: str = ""
    config_ip: ConfigIp = ConfigIp()
    origen: ConfigOrigen = ConfigOrigen()
    # Emails de aviso (se quitó el factor de un owner). Sin configuración no se avisa: el reset se hace igual.
    email: ConfigEmail | None = None

    @property
    def cookies_sesion(self) -> CookiesSesion:
        """Cookies de sesión de este backend (prefijo `adm_`), con los atributos de esta configuración."""
        return CookiesSesion(
            "adm",
            secure=self.cookie_secure,
            samesite=self.cookie_samesite,
            refresh_max_age=self.cookie_refresh_max_age,
            politica=POLITICA_SESION,
            clave=self.sesion_actividad_clave,
            reloj=self.reloj_sesion,
        )

    @classmethod
    def desde_entorno(cls, entorno: Mapping[str, str]) -> "Config":
        database_url = exigir_tls_en_dsn(obligatoria(entorno, "ADMIN_DATABASE_URL"), "ADMIN_DATABASE_URL", entorno)
        readonly_url = exigir_tls_en_dsn(
            obligatoria(entorno, "ADMIN_READONLY_DATABASE_URL"), "ADMIN_READONLY_DATABASE_URL", entorno
        )
        supabase_url = validar_url_supabase(obligatoria(entorno, "SUPABASE_URL"))
        anon = obligatoria(entorno, "SUPABASE_ANON_KEY")
        origen = validar_origen(obligatoria(entorno, "ADMIN_ORIGIN"), "ADMIN_ORIGIN")

        cookie_samesite = samesite(entorno)
        origen_cf = ConfigOrigen.desde_entorno(entorno)
        config_ip = _config_ip(entorno, origen_cf)
        turnstile_secret, turnstile_hostname = config_turnstile(entorno, "TURNSTILE_SECRET_KEY", origen)

        return cls(
            database_url=database_url,
            supabase_url=supabase_url,
            supabase_anon_key=anon,
            admin_origin=origen,
            readonly_database_url=readonly_url,
            cookie_secure=booleano(entorno.get("COOKIE_SECURE"), "COOKIE_SECURE", True),
            cookie_samesite=cookie_samesite,
            sesion_actividad_clave=clave_de_actividad(entorno),
            clave_hmac=clave_de_eventos(entorno, "ADMIN_CLAVE_HMAC"),
            cookie_refresh_max_age=entero(
                entorno.get("COOKIE_REFRESH_MAX_AGE"), "COOKIE_REFRESH_MAX_AGE", POLITICA_SESION.maximo_seg
            ),
            statement_cache_size=entero_o_none(entorno.get("DB_STATEMENT_CACHE_SIZE"), "DB_STATEMENT_CACHE_SIZE"),
            sentry_dsn=texto_opcional(entorno, "SENTRY_DSN") or None,
            login_limite_ip=entero(entorno.get("LOGIN_LIMITE_IP"), "LOGIN_LIMITE_IP", 20),
            login_limite_email=entero(entorno.get("LOGIN_LIMITE_EMAIL"), "LOGIN_LIMITE_EMAIL", 5),
            login_ventana_seg=entero(entorno.get("LOGIN_VENTANA_SEG"), "LOGIN_VENTANA_SEG", 900),
            refresco_limite_ip=entero(entorno.get("LOGIN_LIMITE_REFRESCO"), "LOGIN_LIMITE_REFRESCO", 60),
            reautenticacion_totp_seg=_ventana_reautenticacion(entorno.get("REAUTENTICACION_TOTP_SEG")),
            pedidos_limite_sesion=entero(
                entorno.get("ADMIN_LIMITE_PEDIDOS_SESION"), "ADMIN_LIMITE_PEDIDOS_SESION", LIMITE_SESION_DEFECTO
            ),
            turnstile_secret_key=turnstile_secret,
            turnstile_hostname=turnstile_hostname,
            config_ip=config_ip,
            origen=origen_cf,
            email=_config_email(entorno),
        )


def _config_email(entorno: Mapping[str, str]) -> ConfigEmail | None:
    """El cliente de email de los avisos de seguridad (alta y baja de un factor). En producción las dos variables son
    obligatorias: es una defensa, y sin ella un factor agregado o quitado no se entera nadie. En desarrollo pueden
    faltar las dos juntas, pero no una sola."""
    if not es_produccion(entorno) and not texto_opcional(entorno, "RESEND_API_KEY"):
        if texto_opcional(entorno, "EMAIL_REMITENTE"):
            raise ConfigInvalida("EMAIL_REMITENTE necesita también RESEND_API_KEY")
        return None
    return ConfigEmail(
        api_key=obligatoria(entorno, "RESEND_API_KEY"),
        remitente=remitente_email(entorno, "EMAIL_REMITENTE"),
        timeout_conexion=3.0,
        timeout_total=10.0,
        max_reintentos=1,
        tope_espera=3.0,
    )


def _ventana_reautenticacion(valor: str | None) -> int:
    segundos = entero(valor, "REAUTENTICACION_TOTP_SEG", REAUTENTICACION_TOTP_DEFECTO_SEG)
    if not REAUTENTICACION_TOTP_MIN_SEG <= segundos <= REAUTENTICACION_TOTP_MAX_SEG:
        raise ConfigInvalida(
            f"REAUTENTICACION_TOTP_SEG debe estar entre {REAUTENTICACION_TOTP_MIN_SEG} y {REAUTENTICACION_TOTP_MAX_SEG}"
        )
    return segundos


def _config_ip(entorno: Mapping[str, str], origen: ConfigOrigen) -> ConfigIp:
    """Valida al arrancar la config de `turnos_proteccion_login.ip_real`, que no vuelve a leer el entorno."""
    header = encabezado_ip(entorno)
    proxies = entero(entorno.get("LOGIN_PROXIES_CONFIABLES"), "LOGIN_PROXIES_CONFIABLES", 1)
    return ConfigIp(
        header=header,
        proxies_confiables=proxies,
        exigir_origen_verificado=origen.activo and header == "cf-connecting-ip",
    )
