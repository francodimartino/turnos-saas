"""Tope de tamaño de las respuestas de los servicios externos.

Todo cliente HTTP de producción sale por `transporte_seguro_para`, que envuelve el transporte real en
`TransporteConTope`: la respuesta se lee de a partes, descomprimiendo de a lo sumo lo que falta para el tope, y se
corta apenas los bytes (recibidos o ya descomprimidos) superan `MAXIMO_BYTES_RESPUESTA`. Un gzip que llega sin su
final, o que trae algo después de él, también es un error: lo descomprimido podría estar incompleto. Todos son
`httpx.HTTPError`, que cada cliente ya traduce a la falla de su proveedor.
"""

import zlib
from collections.abc import AsyncIterator
from typing import cast

import httpx

# Las respuestas que se piden (tokens, usuarios, eventos, envíos, claves de firma, listados de hasta 100 logos) pesan
# unos pocos KB; el JWKS admite hasta 1 MB. 2 MiB deja margen sin que un proveedor pueda agotar la memoria.
MAXIMO_BYTES_RESPUESTA = 2 * 1024 * 1024

# Las cabeceras que describen el cuerpo tal como viajó: dejan de valer una vez leído y descomprimido.
_CABECERAS_DEL_ENVIO = {b"content-encoding", b"content-length", b"transfer-encoding"}


class RespuestaDemasiadoGrande(httpx.TransportError):
    """La respuesta superó el tope de bytes."""


class _Cuerpo(httpx.AsyncByteStream):
    def __init__(self, contenido: bytes) -> None:
        self._contenido = contenido

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self._contenido


async def _leer(respuesta: httpx.Response, maximo: int) -> bytes:
    codificacion = respuesta.headers.get("content-encoding", "").strip().lower()
    if codificacion not in ("", "identity", "gzip"):
        raise httpx.DecodingError("codificación de respuesta no admitida")
    descompresor = zlib.decompressobj(16 + zlib.MAX_WBITS) if codificacion == "gzip" else None
    contenido = bytearray()
    recibidos = 0
    async for parte in cast(httpx.AsyncByteStream, respuesta.stream):
        recibidos += len(parte)
        if descompresor is not None:
            try:
                # Nunca entrega más de un byte por encima del tope, por chica que sea la parte comprimida.
                parte = descompresor.decompress(parte, maximo + 1 - len(contenido))
            except zlib.error:
                raise httpx.DecodingError("respuesta comprimida ilegible") from None
        contenido += parte
        if recibidos > maximo or len(contenido) > maximo:
            raise RespuestaDemasiadoGrande("la respuesta supera el tamaño máximo")
        # Lo que sigue al final del gzip (otro miembro, entero o cortado) no se descomprime: entregar solo lo
        # anterior sería una respuesta incompleta.
        if descompresor is not None and descompresor.unused_data:
            raise httpx.DecodingError("respuesta comprimida con datos de más")
    # Sin bytes no hay nada cortado: un 204 o un 304 pueden declarar la codificación sin traer cuerpo.
    if descompresor is not None and recibidos and not descompresor.eof:
        raise httpx.DecodingError("respuesta comprimida incompleta")
    return bytes(contenido)


class TransporteConTope(httpx.AsyncBaseTransport):
    """Transporte que entrega la respuesta ya leída y descomprimida, o falla si supera el tope."""

    def __init__(self, interno: httpx.AsyncBaseTransport, *, maximo: int = MAXIMO_BYTES_RESPUESTA) -> None:
        self._interno = interno
        self._maximo = maximo

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        # Solo gzip: es lo que se puede descomprimir con un límite de salida.
        request.headers["Accept-Encoding"] = "gzip"
        respuesta = await self._interno.handle_async_request(request)
        try:
            contenido = await _leer(respuesta, self._maximo)
        finally:
            await respuesta.aclose()
        cabeceras = [(n, v) for n, v in respuesta.headers.raw if n.lower() not in _CABECERAS_DEL_ENVIO]
        return httpx.Response(
            respuesta.status_code, headers=cabeceras, stream=_Cuerpo(contenido), extensions=respuesta.extensions
        )

    async def aclose(self) -> None:
        await self._interno.aclose()
