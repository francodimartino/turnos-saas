"""Esquema de lo que contesta Google (endpoint de tokens y Calendar API). Toda respuesta se valida antes de usarse.

Elección de `extra`: se IGNORAN los campos de más (Google agrega campos a sus respuestas sin avisar: `scope`,
`token_type`, `kind`, `etag`...); el esquema declara solo lo que este paquete lee. Se RECHAZAN los tipos incorrectos
y los valores fuera de rango (un `expires_in` que no es un número, un token que no es texto o pesa decenas de KB): no
se convierten ni se recortan en silencio. Un cuerpo de más de `MAX_BYTES_RESPUESTA` ni se parsea.

Los errores de este módulo no incluyen el contenido de la respuesta (puede traer tokens): solo la forma del problema.
"""

import json
from typing import Annotated, Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr, ValidationError

MAX_BYTES_RESPUESTA = 1024 * 1024  # una respuesta normal pesa menos de 2 KB
MAX_LARGO_TOKEN = 4096
MAX_LARGO_ID_EVENTO = 1024  # el tope que Google fija para el id de un evento
MAX_EXPIRES_IN_SEG = 365 * 24 * 3600


class RespuestaIlegible(ValueError):
    """El cuerpo no se pudo leer como JSON, pesa demasiado o no tiene la forma esperada."""


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore")


class RespuestaToken(_Base):
    """Respuesta de `POST /token`. Ambos tokens son opcionales acá: cada operación exige el que necesita."""

    access_token: StrictStr | None = Field(default=None, max_length=MAX_LARGO_TOKEN)
    refresh_token: StrictStr | None = Field(default=None, max_length=MAX_LARGO_TOKEN)
    expires_in: Annotated[StrictInt | StrictFloat, Field(ge=0, le=MAX_EXPIRES_IN_SEG)] = 0


class RespuestaEvento(_Base):
    """Respuesta de la Calendar API a un evento: de ella solo se lee el id."""

    id: StrictStr | None = Field(default=None, max_length=MAX_LARGO_ID_EVENTO)


def _json_acotado(respuesta: httpx.Response) -> Any:
    if len(respuesta.content) > MAX_BYTES_RESPUESTA:
        raise RespuestaIlegible("respuesta de Google demasiado grande")
    try:
        return json.loads(respuesta.content)
    except (ValueError, RecursionError):  # RecursionError: anidado que desborda el parser; no es un ValueError
        raise RespuestaIlegible("respuesta de Google ilegible") from None


def _validar(modelo: type[_Base], datos: Any) -> Any:
    try:
        return modelo.model_validate(datos)
    except ValidationError:
        raise RespuestaIlegible("respuesta de Google con formato inesperado") from None


def leer_token(respuesta: httpx.Response) -> RespuestaToken:
    """La respuesta de tokens tipada, o `RespuestaIlegible` si está vacía, es ilegible, enorme o de otra forma."""
    return _validar(RespuestaToken, _json_acotado(respuesta))


def leer_evento(respuesta: httpx.Response) -> RespuestaEvento:
    """La respuesta de un evento tipada (cuerpo vacío = sin id), o `RespuestaIlegible`."""
    if not respuesta.content:
        return RespuestaEvento()
    return _validar(RespuestaEvento, _json_acotado(respuesta))
