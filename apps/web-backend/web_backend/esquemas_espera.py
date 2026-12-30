"""Cuerpos de la lista de espera y del enlace de un aviso de hueco: solo forma y topes de tamaño, sin FastAPI."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from web_backend.esquemas_reservas import PATRON_UUID
from web_backend.politica import MAX_LARGO_VERSION
from web_backend.reservas import MAX_LARGO_NOMBRE, MAX_LARGO_TELEFONO

# El token tiene 43 caracteres; uno de otra forma se responde como uno que no existe, no como un campo inválido.
MAX_LARGO_TOKEN = 200
LARGO_FECHA = 10


class PedidoEsperaIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    servicio_id: str = Field(min_length=36, max_length=36, pattern=PATRON_UUID)
    # Sin profesional (o nulo) es "cualquiera".
    profesional_id: str | None = Field(default=None, min_length=36, max_length=36, pattern=PATRON_UUID)
    dia: str = Field(min_length=LARGO_FECHA, max_length=LARGO_FECHA)
    franja: Literal["manana", "tarde", "cualquiera"]
    nombre: str | None = Field(default=None, max_length=MAX_LARGO_NOMBRE)
    telefono: str | None = Field(default=None, max_length=MAX_LARGO_TELEFONO)
    acepta_politica: bool = False
    version_politica: str | None = Field(default=None, max_length=MAX_LARGO_VERSION)


class AvisoHuecoIn(BaseModel):
    """El token del enlace viaja en el cuerpo: nunca en la ruta ni en la query."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=MAX_LARGO_TOKEN)


class TomarHuecoIn(AvisoHuecoIn):
    nombre: str | None = Field(default=None, max_length=MAX_LARGO_NOMBRE)
    telefono: str | None = Field(default=None, max_length=MAX_LARGO_TELEFONO)
    acepta_politica: bool = False
    version_politica: str | None = Field(default=None, max_length=MAX_LARGO_VERSION)
