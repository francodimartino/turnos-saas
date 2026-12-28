"""IP real del cliente detrás de proxies.

Solo se confía en un header si la configuración (`ConfigIp.header`, que cada app arma una vez al arrancar desde
`LOGIN_IP_HEADER`) lo pide (`CF-Connecting-IP` o `X-Forwarded-For`).
Sin header configurado se usa `request.client.host`: un header enviado por el cliente se ignora, porque cualquiera puede
falsificarlo para esquivar el límite de intentos.

- `CF-Connecting-IP`: la pone Cloudflare; se toma tal cual (salvo la agrupación de abajo).
- `X-Forwarded-For`: cada proxy agrega la IP de quien le habló al final de la lista; lo que está antes puede
  venir falsificado por el cliente. `ConfigIp.proxies_confiables` (`LOGIN_PROXIES_CONFIABLES`, por defecto 1) es
  la cantidad de proxies propios delante de la app; se toma el valor que dejó el más cercano a la app de esos,
  contando desde la derecha.

Agrupación: lo que devuelve `ip_real` es la clave del origen para los topes por IP. Una IPv4 cuenta por su dirección;
una IPv4 mapeada en IPv6 (`::ffff:a.b.c.d`) cuenta como esa IPv4; una IPv6 cuenta por su red /64 (la dirección con los
64 bits de abajo en cero), porque un solo cliente recibe una /64 entera (o más) y rotando de dirección dentro de ella
esquivaría cualquier tope por dirección exacta.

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


def agrupar_ip(valor: str) -> str:
    """La clave del origen de una IP: IPv4 tal cual, IPv4 mapeada como IPv4, IPv6 como su red /64.

    Lo que no es una IP (el socket de un cliente de prueba, `desconocida`) se devuelve sin tocar.
    """
    try:
        ip = ipaddress.ip_address(valor.strip())
    except ValueError:
        return valor
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        sin_ambito = ipaddress.IPv6Address(int(ip))
        return str(ipaddress.IPv6Network((sin_ambito, 64), strict=False).network_address)
    return str(ip)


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


def ip_visitante(request: Any, config: ConfigIp = _SIN_PROXY) -> str:
    """La IP real del visitante, sin agrupar: la que se le manda a un tercero (`remoteip` de Turnstile)."""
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


def ip_real(request: Any, config: ConfigIp = _SIN_PROXY) -> str:
    """La clave del origen para los topes por IP: la IP del visitante con las IPv6 agrupadas por su /64 (`agrupar_ip`).

    No es la dirección del visitante: para mandarla a un tercero se usa `ip_visitante`.
    """
    return agrupar_ip(ip_visitante(request, config))
