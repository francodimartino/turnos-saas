"""Defensa contra SSRF: a qué destinos puede conectarse un backend.

Un backend solo habla con un conjunto cerrado de servicios externos (Google, Telegram, Resend, Turnstile y el
proyecto de Supabase). Ninguna función puede consultar una URL que venga de afuera sin pasar antes por
`validar_destino`, que exige:

- esquema `https`, sin usuario ni contraseña en la URL y sin puerto distinto del 443;
- un host de la lista permitida (los fijos de `HOSTS_EXTERNOS_FIJOS` y los del proyecto de Supabase de la
  configuración, que se pasan en `hosts_extra`);
- que el host, una vez resuelto el DNS, no apunte a una dirección privada, de loopback, link-local (incluida la de
  metadatos de la nube, 169.254.169.254), reservada, multicast o no global. Se revisan todas las direcciones que
  devuelve el DNS, también las IPv4 embebidas en una IPv6.

Las redirecciones no se siguen nunca (`follow_redirects` queda en su valor por defecto, falso): un 3xx llega al
llamador como una respuesta más. `TransporteSeguro` aplica estas mismas reglas a cada pedido de un cliente `httpx`.

Límite conocido: el DNS se resuelve para validar y el cliente lo resuelve de nuevo al conectar; un servidor DNS
hostil podría contestar distinto la segunda vez. Por eso la lista de hosts permitidos es la defensa principal y la
revisión de direcciones es la segunda capa.
"""

import asyncio
import ipaddress
import os
import socket
from collections.abc import Awaitable, Callable, Iterable, Mapping
from urllib.parse import urlsplit

import httpx
from turnos_config import ConfigInvalida, es_produccion

from .tope_respuesta import TransporteConTope

HOSTS_EXTERNOS_FIJOS = frozenset(
    {
        "api.resend.com",
        "challenges.cloudflare.com",
        "accounts.google.com",
        "oauth2.googleapis.com",
        "www.googleapis.com",
        "api.telegram.org",
    }
)
SUFIJO_SUPABASE = ".supabase.co"

Resolvedor = Callable[[str], Awaitable[Iterable[str]]]


class DestinoProhibido(Exception):
    """El destino no está permitido. El mensaje describe la regla, nunca incluye la URL completa."""


def ip_prohibida(direccion: str) -> bool:
    """True si la dirección no es un destino público válido: privada, loopback, link-local, metadatos, etc."""
    try:
        ip = ipaddress.ip_address(direccion.split("%", 1)[0])
    except ValueError:
        return True
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return ip_prohibida(str(ip.ipv4_mapped))
        if ip.sixtofour is not None:
            return ip_prohibida(str(ip.sixtofour))
        if ip.teredo is not None:
            return True
    return not ip.is_global or ip.is_multicast


async def _resolver_por_sistema(host: str) -> list[str]:
    bucle = asyncio.get_running_loop()
    try:
        infos = await bucle.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError:
        raise DestinoProhibido("el host no se pudo resolver") from None
    return [str(info[4][0]) for info in infos]


def _host_permitido(host: str, hosts_extra: Iterable[str]) -> bool:
    if host in HOSTS_EXTERNOS_FIJOS:
        return True
    extra = {h.lower().rstrip(".") for h in hosts_extra}
    return host in extra


def validar_url(url: str, *, hosts_extra: Iterable[str] = ()) -> str:
    """Valida esquema, credenciales, puerto y host de la URL (sin DNS). Devuelve el host en minúsculas."""
    if not isinstance(url, str) or not url or url != url.strip() or not url.isprintable():
        raise DestinoProhibido("URL inválida")
    try:
        partes = urlsplit(url)
        puerto = partes.port
    except ValueError:
        raise DestinoProhibido("URL inválida") from None
    if partes.scheme != "https":
        raise DestinoProhibido("solo se admite https")
    if partes.username is not None or partes.password is not None or "@" in partes.netloc:
        raise DestinoProhibido("la URL no puede llevar credenciales")
    if puerto not in (None, 443):
        raise DestinoProhibido("puerto no permitido")
    host = (partes.hostname or "").lower().rstrip(".")
    if not host:
        raise DestinoProhibido("URL sin host")
    if not _host_permitido(host, hosts_extra):
        raise DestinoProhibido("host fuera de la lista permitida")
    return host


async def validar_destino(
    url: str, *, hosts_extra: Iterable[str] = (), resolvedor: Resolvedor = _resolver_por_sistema
) -> str:
    """`validar_url` y, además, que todas las direcciones del host sean públicas. Devuelve la URL si pasa."""
    host = validar_url(url, hosts_extra=hosts_extra)
    try:
        ipaddress.ip_address(host)
        direcciones = [host]
    except ValueError:
        direcciones = list(await resolvedor(host))
    if not direcciones:
        raise DestinoProhibido("el host no se pudo resolver")
    if any(ip_prohibida(d) for d in direcciones):
        raise DestinoProhibido("el host apunta a una dirección no pública")
    return url


def es_host_de_supabase(host: str) -> bool:
    """True si el host es del proyecto de Supabase hospedado (`<ref>.supabase.co`)."""
    host = host.lower().rstrip(".")
    return (
        host.endswith(SUFIJO_SUPABASE) and len(host) > len(SUFIJO_SUPABASE) and "." not in host[: -len(SUFIJO_SUPABASE)]
    )


class TransporteSeguro(httpx.AsyncBaseTransport):
    """Transporte que valida cada pedido con `validar_destino` antes de pasarlo al transporte real."""

    def __init__(
        self,
        interno: httpx.AsyncBaseTransport,
        *,
        hosts_extra: Iterable[str] = (),
        resolvedor: Resolvedor = _resolver_por_sistema,
    ) -> None:
        self._interno = interno
        self._hosts_extra = tuple(hosts_extra)
        self._resolvedor = resolvedor

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        try:
            await validar_destino(str(request.url), hosts_extra=self._hosts_extra, resolvedor=self._resolvedor)
        except DestinoProhibido as error:
            raise httpx.UnsupportedProtocol(f"destino prohibido: {error}") from None
        return await self._interno.handle_async_request(request)

    async def aclose(self) -> None:
        await self._interno.aclose()


HOSTS_LOCALES = frozenset({"localhost", "127.0.0.1", "::1", "host.docker.internal", "telegram-sim"})


def _es_http_local(url: str) -> bool:
    """True si la URL es `http` hacia una máquina local: loopback o los hosts del entorno local de desarrollo.

    Son los mismos que admite `platform_notifications.base_url_api` (incluido el simulador de Telegram `telegram-sim`).
    """
    try:
        partes = urlsplit(url)
        host = (partes.hostname or "").lower()
    except ValueError:
        return False
    if partes.scheme != "http" or not host:
        return False
    if host in HOSTS_LOCALES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def host_no_publico(url: str) -> bool:
    """True si el host de la URL es `localhost` o una IP literal privada, de loopback, link-local o no global.

    Es un chequeo sin DNS, para rechazar al arrancar una URL configurada que jamás podría ser un servicio externo.
    """
    try:
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return True
    if not host:
        return False
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip_prohibida(host)


def transporte_seguro_para(
    *urls_base: str,
    interno: httpx.AsyncBaseTransport | None = None,
    resolvedor: Resolvedor = _resolver_por_sistema,
    entorno: Mapping[str, str] | None = None,
) -> httpx.AsyncBaseTransport:
    """Transporte por defecto de los clientes HTTP de producción: `TransporteSeguro` con los hosts de sus URL.

    La lista de hosts permitidos sale de las URL base configuradas (más los fijos de `HOSTS_EXTERNOS_FIJOS`), así que
    una URL de otro host, una IP privada o de metadatos falla antes de enviar el pedido con
    `httpx.UnsupportedProtocol`, que los clientes ya traducen a su error de dominio. Una redirección no se sigue: el
    pedido sale al host permitido y el 3xx llega al llamador como una respuesta más.

    Única excepción: si alguna URL base es `http` hacia una máquina local (loopback, `host.docker.internal` o el
    simulador `telegram-sim` del entorno local), fuera de producción se devuelve el transporte real sin validar
    el destino. En los dos casos las respuestas tienen tope de tamaño (`tope_respuesta.py`).
    En producción (`es_produccion` sobre `entorno`, por defecto el del proceso) esa URL se rechaza con
    `ConfigInvalida`, igual que una URL `https` hacia `localhost` o una IP literal privada, de loopback o link-local
    (`host_no_publico`): fallaría en cada pedido y es mejor que el arranque lo diga. La URL no va en el mensaje.
    """
    real = TransporteConTope(interno if interno is not None else httpx.AsyncHTTPTransport())
    produccion = es_produccion(os.environ if entorno is None else entorno)
    if any(_es_http_local(u) for u in urls_base):
        if produccion:
            raise ConfigInvalida("una URL de loopback o de un host local no se admite en producción")
        return real
    if produccion and any(host_no_publico(u) for u in urls_base):
        raise ConfigInvalida("una URL de localhost o de una IP no pública no se admite en producción")
    hosts: set[str] = set()
    for url in urls_base:
        try:
            host = (urlsplit(url).hostname or "").lower().rstrip(".")
        except ValueError:
            host = ""
        if host:
            hosts.add(host)
    return TransporteSeguro(real, hosts_extra=sorted(hosts), resolvedor=resolvedor)
