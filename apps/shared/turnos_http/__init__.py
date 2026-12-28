"""Errores HTTP compartidos por los backends FastAPI (dashboard-backend y admin-backend).

Forma única de toda respuesta de error de negocio: `{"detail": {"codigo": ..., "mensaje": ...}}`. El `codigo` es
estable (lo usan los frontends); el `mensaje` es texto para la persona usuaria, sin datos internos.

Este paquete no importa código de las apps: define las piezas y cada backend las usa. Cualquier traductor nuevo
de errores a HTTP que sea común a los backends se agrega acá.
"""

from .denegar_por_defecto import ClaveDeRuta, claves_de_rutas, crear_guardia, rutas_sin_guardia, sin_sesion
from .errores import (
    cuerpo_error,
    error_http,
    http_desde_error_auth,
    no_encontrado,
    respuesta_error,
)
from .salud import COMMIT_DESCONOCIDO, SaludOut, SondeoCacheado, commit_desplegado, cuerpo_salud
from .validacion import (
    CODIGO_PARAMETROS_INVALIDOS,
    MENSAJE_PARAMETROS_INVALIDOS,
    es_cuerpo_ilegible,
    instalar_validacion,
    respuesta_parametros_invalidos,
)

__all__ = [
    "ClaveDeRuta",
    "claves_de_rutas",
    "rutas_sin_guardia",
    "crear_guardia",
    "sin_sesion",
    "CODIGO_PARAMETROS_INVALIDOS",
    "MENSAJE_PARAMETROS_INVALIDOS",
    "COMMIT_DESCONOCIDO",
    "SaludOut",
    "SondeoCacheado",
    "commit_desplegado",
    "cuerpo_error",
    "cuerpo_salud",
    "error_http",
    "es_cuerpo_ilegible",
    "instalar_validacion",
    "http_desde_error_auth",
    "no_encontrado",
    "respuesta_error",
    "respuesta_parametros_invalidos",
]
