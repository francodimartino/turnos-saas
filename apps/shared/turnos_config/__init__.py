"""Parsers de configuración de arranque compartidos por los backends FastAPI.

Leen un `Mapping` del entorno (nunca `os.environ` directo), validan y lanzan `ConfigInvalida` con un mensaje que
nombra la variable. Cada servicio compone su `Config` con estas piezas; las variables propias de un servicio y sus
valores por defecto se quedan en su `config.py`.

Este paquete no importa código de las apps.
"""

from .clave_sesion import clave_de_actividad, clave_de_eventos
from .parsers import (
    ConfigInvalida,
    booleano,
    encabezado_ip,
    entero,
    entero_o_none,
    obligatoria,
    remitente_email,
    samesite,
    texto_opcional,
    validar_origen,
    validar_url_supabase,
)
from .tls_base import es_produccion, exigir_tls_en_dsn
from .turnstile import config_turnstile

__all__ = [
    "ConfigInvalida",
    "booleano",
    "clave_de_actividad",
    "clave_de_eventos",
    "config_turnstile",
    "encabezado_ip",
    "es_produccion",
    "exigir_tls_en_dsn",
    "entero",
    "entero_o_none",
    "obligatoria",
    "remitente_email",
    "samesite",
    "texto_opcional",
    "validar_origen",
    "validar_url_supabase",
]
