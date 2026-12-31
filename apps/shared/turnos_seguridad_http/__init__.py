"""Seguridad HTTP compartida por los tres backends: headers de seguridad, tope de tamaño del body y, en los clientes
salientes, destinos permitidos y tope de tamaño de la respuesta.

Orden recomendado en cada app (el último `add_middleware` es el más externo):
logs > `MiddlewareHeadersSeguridad` > `MiddlewareOrigenVerificado` > CORS > `MiddlewareLimiteBody` >
origen/cookie > rutas.
Así la 413 también lleva los headers de seguridad y los de CORS.
"""

from .destinos import (
    HOSTS_EXTERNOS_FIJOS,
    DestinoProhibido,
    TransporteSeguro,
    es_host_de_supabase,
    host_no_publico,
    ip_prohibida,
    transporte_seguro_para,
    validar_destino,
    validar_url,
)
from .middleware import (
    LIMITE_BODY_POR_DEFECTO,
    VARIABLE_LIMITE_BODY,
    MiddlewareHeadersSeguridad,
    MiddlewareLimiteBody,
    limite_body_desde_entorno,
)
from .origen import ConfigOrigen, MiddlewareOrigenVerificado
from .tope_respuesta import MAXIMO_BYTES_RESPUESTA, RespuestaDemasiadoGrande, TransporteConTope

__all__ = [
    "MAXIMO_BYTES_RESPUESTA",
    "RespuestaDemasiadoGrande",
    "TransporteConTope",
    "HOSTS_EXTERNOS_FIJOS",
    "DestinoProhibido",
    "TransporteSeguro",
    "es_host_de_supabase",
    "host_no_publico",
    "ip_prohibida",
    "transporte_seguro_para",
    "validar_destino",
    "validar_url",
    "ConfigOrigen",
    "MiddlewareOrigenVerificado",
    "LIMITE_BODY_POR_DEFECTO",
    "VARIABLE_LIMITE_BODY",
    "MiddlewareHeadersSeguridad",
    "MiddlewareLimiteBody",
    "limite_body_desde_entorno",
]
