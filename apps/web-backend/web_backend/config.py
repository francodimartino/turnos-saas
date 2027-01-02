"""Configuración del web-backend, leída del entorno y validada al arrancar (no por request).

Variables:
  WEB_DATABASE_URL         conexión directa como el rol `web_reservas` (nunca el dueño de las migraciones).
  WEB_ORIGIN               único origen (esquema://host[:puerto]) de la web de reservas: lo usa CORS. Sin comodines;
                           https, salvo http hacia una máquina local en desarrollo.
  SUPABASE_URL             opcional: URL del proyecto Supabase (https, sin credenciales; http solo hacia loopback).
                           No es un secreto: con ella se arma la URL pública del logo (bucket de solo lectura). Sin
                           ella, la página del negocio sale sin logo. Este servicio no lee ninguna clave de Storage.
  DB_STATEMENT_CACHE_SIZE  "0" si se conecta por el pooler de Supabase en modo transacción (ver platform_tenancy).
  HTTP_MAX_BODY_BYTES      tope del cuerpo de una petición (defecto 16384; entero >= 1).
  SENTRY_DSN               opcional; vacío = Sentry apagado.

Acceso de clientes con código por email (ARCHITECTURE.md §2.12):
  WEB_CLAVE_HMAC           clave secreta (al menos 32 caracteres) con la que se calculan los hashes de email, IP, código
                           y token que se guardan en la base. La base no la ve: sin ella, un código de 6 dígitos se
                           adivinaría por fuerza bruta desde un volcado de `codigos_web`.
  TURNSTILE_SECRET_KEY     secreto de Cloudflare Turnstile. Obligatorio (y se verifica que el hostname sea el de
                           `WEB_ORIGIN`) salvo con `WEB_ORIGIN` hacia una máquina local fuera de Render (desarrollo),
                           donde vacío deja el captcha apagado.
  RESEND_API_KEY           clave de Resend para enviar el código.
  EMAIL_REMITENTE          remitente `@agendemos.ar` (o `Nombre <dirección>`).
  CODIGOS_LIMITE_EMAIL_HORA  códigos que se pueden pedir para un mismo email en un negocio en una ventana de 15 minutos
                           (defecto 5; entero 1 a 1000). El nombre dice "hora" por compatibilidad. Los 15 minutos son la
                           ventana del tope, no un máximo del bloqueo: mientras sigan los pedidos de códigos a nombre
                           de otra persona, esa persona no recibe códigos nuevos.
  CODIGOS_LIMITE_EMAIL_TOTAL_HORA  códigos que se pueden pedir en 15 minutos para un mismo email sumando todos los
                           negocios (defecto 10; entero 1 a 1000 y nunca menor que `CODIGOS_LIMITE_EMAIL_HORA`: un valor
                           menor
                           impide arrancar).
  CODIGOS_LIMITE_SERVICIO_HORA  códigos que el servicio entero envía por hora, sumando todos los emails, IP y negocios
                           (defecto 500; entero 1 a 100000). Protege la cuota del proveedor de email, que
                           comparte con los avisos de turnos (esos no cuentan acá). Al llenarse, los pedidos dan 429
                           y se alerta a Sentry.
  CODIGOS_LIMITE_IP_HORA   códigos que se pueden pedir por hora desde una misma IP (defecto 20; entero 1 a 1000).
  CODIGO_LIMITE_FALLOS_IP  intentos fallidos que una misma IP puede gastar sobre el código vigente de un email
                           (defecto 3; entero de 1 a 4: siempre menor que los 5 intentos que admite cada código, para
                           que desde una sola IP no se puedan gastar todos los intentos de otra persona). Pedir un
                           código nuevo los devuelve.
  CODIGO_LIMITE_FALLOS_IP_HORA  intentos fallidos que una misma IP puede gastar por hora y negocio, sumando todos los
                           emails (defecto 20; entero 1 a 1000). Independiente del anterior.
  ORIGEN_CABECERA_NOMBRE / ORIGEN_CABECERA_SECRETO
                           cabecera secreta que Cloudflare agrega a cada pedido al origen; sin ella, 403 (excepto
                           GET /health). Obligatorias: sin las dos el servicio no arranca. En desarrollo,
                           ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO=1 desactiva la verificación (se rechaza en producción).
                           Con la verificación activa, `CF-Connecting-IP` solo se confía en pedidos que la pasaron.
  LOGIN_IP_HEADER          de dónde sale la IP real del visitante: `CF-Connecting-IP` (detrás de Cloudflare) o
                           `X-Forwarded-For`. Obligatoria salvo con `WEB_ORIGIN` local: sin ella todos los pedidos
                           llegarían con la IP del proxy y compartirían un único tope.
  LOGIN_PROXIES_CONFIABLES  cantidad de proxies propios delante del servicio para `X-Forwarded-For` (defecto 1).
Reservas (ARCHITECTURE.md §2.12):
  RESERVAS_LIMITE_IP_HORA  reservas que se pueden crear por hora desde una misma IP en un negocio (defecto 10; entero
                           1 a 1000). Se cuenta en la base, así vale con varias instancias.
Denuncias de un negocio (ARCHITECTURE.md §2.12):
  REPORTES_EMAIL_DESTINO   casilla de la plataforma que recibe las denuncias: una dirección @agendemos.ar sola (defecto
                           `seguridad@agendemos.ar`).
  REPORTES_LIMITE_IP_HORA  denuncias que se pueden enviar por hora desde una misma IP, sumando todos los negocios
                           (defecto 5; entero 1 a 1000).
Un valor inválido (no numérico, 0, negativo, origen con comodín o ruta, clave demasiado corta) impide arrancar.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from turnos_config import (
    ConfigInvalida,
    config_turnstile,
    encabezado_ip,
    entero,
    entero_o_none,
    es_produccion,
    exigir_tls_en_dsn,
    obligatoria,
    remitente_email,
    texto_opcional,
    validar_origen,
    validar_url_supabase,
)
from turnos_email import ConfigEmail
from turnos_proteccion_login import ConfigIp
from turnos_seguridad_http import ConfigOrigen

from web_backend.acceso import MAX_INTENTOS

__all__ = ["Config", "ConfigInvalida"]

LIMITE_BODY_DEFECTO = 16 * 1024
_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})
MIN_LARGO_CLAVE_HMAC = 32
LIMITE_CODIGOS_EMAIL_DEFECTO = 5
LIMITE_CODIGOS_EMAIL_TOTAL_DEFECTO = 10
LIMITE_CODIGOS_IP_DEFECTO = 20
LIMITE_CODIGOS_SERVICIO_DEFECTO = 500
LIMITE_CODIGOS_SERVICIO_MAXIMO = 100_000
LIMITE_CODIGOS_MAXIMO = 1000
LIMITE_FALLOS_IP_CODIGO_DEFECTO = 3
LIMITE_FALLOS_IP_HORA_DEFECTO = 20
LIMITE_RESERVAS_IP_DEFECTO = 10
LIMITE_REPORTES_IP_DEFECTO = 5
REPORTES_DESTINO_DEFECTO = "seguridad@agendemos.ar"
DOMINIO_DE_LA_PLATAFORMA = "agendemos.ar"
PROXIES_CONFIABLES_DEFECTO = 1
# Plazos explícitos de las llamadas externas del pedido de un código (el pedido espera a ambas con la persona delante).
TIMEOUT_EMAIL_CONEXION_SEG = 3.0
TIMEOUT_EMAIL_TOTAL_SEG = 10.0
TIMEOUT_EMAIL_ESPERA_MAXIMA_SEG = 3.0
REINTENTOS_EMAIL = 1


def _origen_web(valor: str) -> str:
    origen = validar_origen(valor, "WEB_ORIGIN")
    partes = urlsplit(origen)
    if partes.scheme != "https" and partes.hostname not in _LOOPBACK:
        raise ConfigInvalida("WEB_ORIGIN debe ser https (http solo hacia una máquina local)")
    if "*" in origen or "," in origen:
        raise ConfigInvalida("WEB_ORIGIN debe ser un único origen, sin comodines")
    return origen


def _limite_por_hora(entorno: Mapping[str, str], nombre: str, defecto: int) -> int:
    valor = entero(entorno.get(nombre), nombre, defecto)
    if valor > LIMITE_CODIGOS_MAXIMO:
        raise ConfigInvalida(f"{nombre} no puede superar {LIMITE_CODIGOS_MAXIMO}")
    return valor


def _validar_limite_total_de_codigos(por_email: int, total: int) -> None:
    if not 1 <= total <= LIMITE_CODIGOS_MAXIMO:
        raise ConfigInvalida(f"CODIGOS_LIMITE_EMAIL_TOTAL_HORA debe estar entre 1 y {LIMITE_CODIGOS_MAXIMO}")
    if total < por_email:
        raise ConfigInvalida(
            f"CODIGOS_LIMITE_EMAIL_TOTAL_HORA no puede ser menor que CODIGOS_LIMITE_EMAIL_HORA ({total} < {por_email})"
        )


def _validar_limite_del_servicio(valor: int) -> None:
    if not 1 <= valor <= LIMITE_CODIGOS_SERVICIO_MAXIMO:
        raise ConfigInvalida(f"CODIGOS_LIMITE_SERVICIO_HORA debe estar entre 1 y {LIMITE_CODIGOS_SERVICIO_MAXIMO}")


def _validar_limites_de_fallos(por_codigo: int, por_hora: int) -> None:
    if not 1 <= por_codigo < MAX_INTENTOS:
        raise ConfigInvalida(
            f"CODIGO_LIMITE_FALLOS_IP debe ser menor que los {MAX_INTENTOS} intentos de cada código (y al menos 1)"
        )
    if not 1 <= por_hora <= LIMITE_CODIGOS_MAXIMO:
        raise ConfigInvalida(f"CODIGO_LIMITE_FALLOS_IP_HORA debe estar entre 1 y {LIMITE_CODIGOS_MAXIMO}")


def _destino_de_reportes(entorno: Mapping[str, str]) -> str:
    valor = (entorno.get("REPORTES_EMAIL_DESTINO") or "").strip() or REPORTES_DESTINO_DEFECTO
    _validar_destino_de_reportes(valor)
    return valor


def _validar_destino_de_reportes(valor: str) -> None:
    local, arroba, host = valor.partition("@")
    if not local or not arroba or host.lower() != DOMINIO_DE_LA_PLATAFORMA or any(c in valor for c in " <>,;\r\n"):
        raise ConfigInvalida(f"REPORTES_EMAIL_DESTINO debe ser una dirección @{DOMINIO_DE_LA_PLATAFORMA}")


def _clave_hmac(entorno: Mapping[str, str]) -> str:
    clave = obligatoria(entorno, "WEB_CLAVE_HMAC")
    if len(clave) < MIN_LARGO_CLAVE_HMAC:
        raise ConfigInvalida(f"WEB_CLAVE_HMAC debe tener al menos {MIN_LARGO_CLAVE_HMAC} caracteres")
    return clave


@dataclass(frozen=True)
class Config:
    database_url: str = field(repr=False)
    web_origin: str
    clave_hmac: str = field(repr=False)
    email: ConfigEmail
    turnstile_secret: str = field(default="", repr=False)
    turnstile_hostname: str = ""
    ip: ConfigIp = ConfigIp()
    origen: ConfigOrigen = ConfigOrigen()
    limite_codigos_por_email: int = LIMITE_CODIGOS_EMAIL_DEFECTO
    limite_codigos_por_ip: int = LIMITE_CODIGOS_IP_DEFECTO
    limite_codigos_por_email_total: int = LIMITE_CODIGOS_EMAIL_TOTAL_DEFECTO
    limite_codigos_por_servicio: int = LIMITE_CODIGOS_SERVICIO_DEFECTO
    limite_fallos_por_ip_codigo: int = LIMITE_FALLOS_IP_CODIGO_DEFECTO
    limite_fallos_por_ip_hora: int = LIMITE_FALLOS_IP_HORA_DEFECTO
    limite_reservas_por_ip: int = LIMITE_RESERVAS_IP_DEFECTO
    limite_reportes_por_ip: int = LIMITE_REPORTES_IP_DEFECTO
    reportes_destino: str = REPORTES_DESTINO_DEFECTO
    supabase_url: str | None = None
    statement_cache_size: int | None = None
    max_body_bytes: int = LIMITE_BODY_DEFECTO
    sentry_dsn: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        # También al construirla a mano: ninguna combinación inválida llega a funcionar.
        _validar_limite_total_de_codigos(self.limite_codigos_por_email, self.limite_codigos_por_email_total)
        _validar_limites_de_fallos(self.limite_fallos_por_ip_codigo, self.limite_fallos_por_ip_hora)
        _validar_destino_de_reportes(self.reportes_destino)
        _validar_limite_del_servicio(self.limite_codigos_por_servicio)
        if not 1 <= self.limite_reportes_por_ip <= LIMITE_CODIGOS_MAXIMO:
            raise ConfigInvalida(f"REPORTES_LIMITE_IP_HORA debe estar entre 1 y {LIMITE_CODIGOS_MAXIMO}")

    @classmethod
    def desde_entorno(cls, entorno: Mapping[str, str]) -> "Config":
        database_url = exigir_tls_en_dsn(obligatoria(entorno, "WEB_DATABASE_URL"), "WEB_DATABASE_URL", entorno)
        origen = _origen_web(obligatoria(entorno, "WEB_ORIGIN"))

        url = texto_opcional(entorno, "SUPABASE_URL")
        partes = urlsplit(url)
        if url and (partes.username or partes.password or partes.query or partes.fragment):
            raise ConfigInvalida("SUPABASE_URL no puede llevar credenciales, query ni fragmento")

        local = urlsplit(origen).hostname in _LOOPBACK
        turnstile, turnstile_hostname = config_turnstile(
            entorno, "TURNSTILE_SECRET_KEY", origen, exigida=es_produccion(entorno) or not local
        )
        header_ip = encabezado_ip(entorno)
        origen_cf = ConfigOrigen.desde_entorno(entorno)
        if not header_ip and not local:
            raise ConfigInvalida("Falta la variable de entorno LOGIN_IP_HEADER (CF-Connecting-IP o X-Forwarded-For)")

        return cls(
            database_url=database_url,
            web_origin=origen,
            clave_hmac=_clave_hmac(entorno),
            email=ConfigEmail(
                api_key=obligatoria(entorno, "RESEND_API_KEY"),
                remitente=remitente_email(entorno, "EMAIL_REMITENTE"),
                timeout_conexion=TIMEOUT_EMAIL_CONEXION_SEG,
                timeout_total=TIMEOUT_EMAIL_TOTAL_SEG,
                max_reintentos=REINTENTOS_EMAIL,
                tope_espera=TIMEOUT_EMAIL_ESPERA_MAXIMA_SEG,
            ),
            turnstile_secret=turnstile,
            turnstile_hostname=turnstile_hostname,
            ip=ConfigIp(
                header=header_ip,
                proxies_confiables=entero(
                    entorno.get("LOGIN_PROXIES_CONFIABLES"), "LOGIN_PROXIES_CONFIABLES", PROXIES_CONFIABLES_DEFECTO
                ),
                exigir_origen_verificado=origen_cf.activo and header_ip == "cf-connecting-ip",
            ),
            origen=origen_cf,
            limite_codigos_por_email=_limite_por_hora(
                entorno, "CODIGOS_LIMITE_EMAIL_HORA", LIMITE_CODIGOS_EMAIL_DEFECTO
            ),
            limite_codigos_por_ip=_limite_por_hora(entorno, "CODIGOS_LIMITE_IP_HORA", LIMITE_CODIGOS_IP_DEFECTO),
            limite_codigos_por_email_total=_limite_por_hora(
                entorno, "CODIGOS_LIMITE_EMAIL_TOTAL_HORA", LIMITE_CODIGOS_EMAIL_TOTAL_DEFECTO
            ),
            limite_codigos_por_servicio=entero(
                entorno.get("CODIGOS_LIMITE_SERVICIO_HORA"),
                "CODIGOS_LIMITE_SERVICIO_HORA",
                LIMITE_CODIGOS_SERVICIO_DEFECTO,
            ),
            limite_fallos_por_ip_codigo=entero(
                entorno.get("CODIGO_LIMITE_FALLOS_IP"), "CODIGO_LIMITE_FALLOS_IP", LIMITE_FALLOS_IP_CODIGO_DEFECTO
            ),
            limite_fallos_por_ip_hora=entero(
                entorno.get("CODIGO_LIMITE_FALLOS_IP_HORA"),
                "CODIGO_LIMITE_FALLOS_IP_HORA",
                LIMITE_FALLOS_IP_HORA_DEFECTO,
            ),
            limite_reservas_por_ip=_limite_por_hora(entorno, "RESERVAS_LIMITE_IP_HORA", LIMITE_RESERVAS_IP_DEFECTO),
            limite_reportes_por_ip=_limite_por_hora(entorno, "REPORTES_LIMITE_IP_HORA", LIMITE_REPORTES_IP_DEFECTO),
            reportes_destino=_destino_de_reportes(entorno),
            supabase_url=validar_url_supabase(url) if url else None,
            statement_cache_size=entero_o_none(entorno.get("DB_STATEMENT_CACHE_SIZE"), "DB_STATEMENT_CACHE_SIZE"),
            max_body_bytes=entero(entorno.get("HTTP_MAX_BODY_BYTES"), "HTTP_MAX_BODY_BYTES", LIMITE_BODY_DEFECTO),
            sentry_dsn=texto_opcional(entorno, "SENTRY_DSN") or None,
        )
