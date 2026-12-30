"""Cuerpo del pedido de reserva: solo forma y topes de tamaño, sin FastAPI.

Lo que no cumple es 422 `parametros_invalidos` con el nombre del campo, sin repetir el valor recibido. Lo que depende
del contenido (la fecha, el nombre, el teléfono) lo valida `reservas`, que tiene su propio código de error.
"""

from pydantic import BaseModel, ConfigDict, Field

from web_backend.politica import MAX_LARGO_VERSION
from web_backend.reservas import MAX_LARGO_INICIO, MAX_LARGO_NOMBRE, MAX_LARGO_TELEFONO

# Hexadecimal con guiones, 36 caracteres. `[0-9]` y no `\d`: el motor de patrones de pydantic acepta otros dígitos.
PATRON_UUID = "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"


class ReservaIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    servicio_id: str = Field(min_length=36, max_length=36, pattern=PATRON_UUID)
    # Sin profesional (o nulo) es "cualquiera": se le asigna uno libre.
    profesional_id: str | None = Field(default=None, min_length=36, max_length=36, pattern=PATRON_UUID)
    inicio: str = Field(min_length=1, max_length=MAX_LARGO_INICIO)
    nombre: str | None = Field(default=None, max_length=MAX_LARGO_NOMBRE)
    telefono: str | None = Field(default=None, max_length=MAX_LARGO_TELEFONO)
    acepta_politica: bool = False
    version_politica: str | None = Field(default=None, max_length=MAX_LARGO_VERSION)


class MovimientoIn(BaseModel):
    """El horario nuevo de un turno. El turno es el de la ruta; nada más del pedido elige qué se mueve."""

    model_config = ConfigDict(extra="forbid")

    inicio: str = Field(min_length=1, max_length=MAX_LARGO_INICIO)
