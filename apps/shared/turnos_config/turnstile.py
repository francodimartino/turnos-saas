"""Configuración de Cloudflare Turnstile común a los backends: obligatoria en producción y atada al dominio."""

from collections.abc import Mapping
from urllib.parse import urlsplit

from .parsers import ConfigInvalida, texto_opcional
from .tls_base import es_produccion


def config_turnstile(
    entorno: Mapping[str, str], variable: str, origen: str, *, exigida: bool | None = None
) -> tuple[str, str]:
    """Devuelve `(clave secreta, hostname esperado)`; `variable` es el nombre de la variable de entorno de la clave.

    En producción (`es_produccion`, o `exigida=True`) la clave es obligatoria: sin ella el servicio no arranca, para
    que el captcha no quede apagado por un olvido. En producción el hostname esperado es el del frontend (`origen`);
    fuera de ella queda vacío (las claves de prueba de Cloudflare no devuelven el dominio real) y la clave es opcional.
    """
    produccion = es_produccion(entorno) if exigida is None else exigida
    clave = texto_opcional(entorno, variable)
    if produccion and not clave:
        raise ConfigInvalida(f"Falta la variable de entorno {variable} (obligatoria en producción)")
    hostname = (urlsplit(origen).hostname or "") if produccion else ""
    return clave, hostname
