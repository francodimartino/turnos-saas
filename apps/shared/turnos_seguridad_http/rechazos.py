"""El evento `acceso_denegado` de un pedido que una comprobación de origen rechazó antes de llegar a una ruta.

Lo emiten `MiddlewareOrigenVerificado` (la cabecera secreta de Cloudflare) y `turnos_sesion.MiddlewareOrigen` (el
`Origin` de una escritura), una sola vez por pedido, justo antes de responder el 403. El evento lleva el recurso
`origen` y un motivo corto y estable; nunca el valor de la cabecera secreta ni el `Origin` recibido, y la IP solo como
seudónimo (`huella_ip`). Sin `config_ip` no se conoce la IP y el evento sale sin ella.

Motivos:
  cabecera_ausente     el pedido no trae la cabecera secreta
  cabecera_repetida    la trae más de una vez
  cabecera_incorrecta  el valor no coincide
  origen_ausente       una escritura sin `Origin`
  origen_ajeno         una escritura con un `Origin` que no es el permitido
"""

import ipaddress
import logging
from collections.abc import MutableMapping
from typing import Any

from starlette.requests import Request
from turnos_observabilidad import Resultado, TipoEvento, emitir_evento_seguridad
from turnos_proteccion_login import ConfigIp, ip_real
from turnos_proteccion_login.ip import IP_DESCONOCIDA

_log = logging.getLogger("turnos_seguridad_http.rechazos")

RECURSO_ORIGEN = "origen"
MOTIVO_CABECERA_AUSENTE = "cabecera_ausente"
MOTIVO_CABECERA_REPETIDA = "cabecera_repetida"
MOTIVO_CABECERA_INCORRECTA = "cabecera_incorrecta"
MOTIVO_ORIGEN_AUSENTE = "origen_ausente"
MOTIVO_ORIGEN_AJENO = "origen_ajeno"


def _ip(scope: MutableMapping[str, Any], config_ip: ConfigIp | None) -> str | None:
    if config_ip is None:
        return None
    try:
        ip = ip_real(Request(scope), config_ip)
        if ip == IP_DESCONOCIDA:
            return None
        ipaddress.ip_address(ip.strip())
    except Exception:  # noqa: BLE001 - la IP es un dato accesorio: no puede impedir el 403
        return None
    return ip


def emitir_rechazo_de_origen(scope: MutableMapping[str, Any], motivo: str, config_ip: ConfigIp | None = None) -> None:
    """Emite el `acceso_denegado` del pedido. Nunca levanta: un fallo al emitir no cambia la respuesta."""
    try:
        emitir_evento_seguridad(
            TipoEvento.ACCESO_DENEGADO,
            resultado=Resultado.DENEGADO,
            recurso=RECURSO_ORIGEN,
            ip=_ip(scope, config_ip),
            motivo=motivo,
        )
    except Exception as error:  # noqa: BLE001 - el rechazo ya está decidido
        _log.warning("rechazo_sin_evento", extra={"error_tipo": type(error).__name__})
