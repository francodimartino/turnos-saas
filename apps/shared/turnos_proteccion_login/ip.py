"""IP real del cliente detrás de proxies.

Solo se confía en un header si la configuración (`ConfigIp.header`, que cada app arma una vez al arrancar desde
`LOGIN_IP_HEADER`) lo pide (`CF-Connecting-IP` o `X-Forwarded-For`).
Sin header configurado se usa `request.client.host`: un header enviado por el cliente se ignora, porque cualquiera puede
falsificarlo para esquivar el límite de intentos.

- `CF-Connecting-IP`: la pone Cloudflare; se toma tal cual.
- `X-Forwarded-For`: cada proxy agrega la IP de quien le habló al final de la lista; lo que está antes puede
  venir falsificado por el cliente. `ConfigIp.proxies_confiables` (`LOGIN_PROXIES_CONFIABLES`, por defecto 1) es
  la cantidad de proxies propios delante de la app; se toma el valor que dejó el más cercano a la app de esos,
  contando desde la derecha.

`clave_ip` es la clave para contar intentos por IP: una IPv6 se agrupa por su /64 (quien tiene un /64 controla 2^64
direcciones y, contando cada una por separado, el tope no frenaría nada).

Si el header configurado falta o no es una IP válida, se cae a `request.client.host`. La IP no se loguea.
`ip_real` no lee el entorno del proceso: la configuración se inyecta.
"""

import ipaddress
import logging
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

IP_DESCONOCIDA = "desconocida"
_HEADERS_SOPORTADOS = {"cf-connecting-ip", "x-forwarded-for"}


def _es_ip(valor: str) -> bool:
    try:
        ipaddress.ip_address(valor)
    except ValueError:
        return False
    return True


@dataclass(frozen=True)
class ConfigIp:
    """De dónde sale la IP real. El valor por defecto (sin header) usa siempre la IP del socket."""

    header: str = ""
    proxies_confiables: int = 1
    # Con `CF-Connecting-IP`: solo se confía si el pedido pasó la verificación de la cabecera secreta de origen
    # (`turnos_seguridad_http.MiddlewareOrigenVerificado`); un pedido directo con la IP falsificada usa la del socket.
    exigir_origen_verificado: bool = False


def _del_header(request: Any, nombre: str, proxies: int) -> str | None:
    crudo = request.headers.get(nombre)
    if not crudo:
        return None
    if nombre == "x-forwarded-for":
        saltos = [s.strip() for s in crudo.split(",") if s.strip()]
        n = max(1, proxies)
        if len(saltos) < n:
            return None
        candidato = saltos[-n]
    else:
        candidato = crudo.strip()
    return candidato if _es_ip(candidato) else None


def _origen_verificado(request: Any) -> bool:
    return getattr(getattr(request, "state", None), "origen_verificado", False) is True


_SIN_PROXY = ConfigIp()


def ip_real(request: Any, config: ConfigIp = _SIN_PROXY) -> str:
    nombre = config.header.strip().lower()
    if nombre:
        if nombre not in _HEADERS_SOPORTADOS:
            logger.warning("login_ip_header_no_soportado")
        else:
            if nombre == "cf-connecting-ip" and config.exigir_origen_verificado and not _origen_verificado(request):
                logger.debug("login_ip_origen_sin_verificar")
            else:
                ip = _del_header(request, nombre, config.proxies_confiables)
                if ip:
                    return ip
                logger.debug("login_ip_header_ausente_o_invalido")
    client = getattr(request, "client", None)
    return client.host if client and client.host else IP_DESCONOCIDA


def clave_ip(ip: str) -> str:
    """La clave con la que se cuentan los intentos de una IP: una IPv6 es su /64; una IPv4 (o una IPv4 mapeada en
    IPv6) queda como está. Lo que no es una IP válida se devuelve igual (`desconocida`, vacío)."""
    try:
        direccion = ipaddress.ip_address(ip.strip())
    except ValueError:
        return ip
    if isinstance(direccion, ipaddress.IPv6Address):
        if direccion.ipv4_mapped is not None:
            return str(direccion.ipv4_mapped)
        return str(ipaddress.IPv6Network((int(direccion) >> 64 << 64, 64)))
    return str(direccion)
