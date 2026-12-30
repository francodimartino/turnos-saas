"""Cuerpos del enlace privado de un turno: solo forma y topes de tamaño, sin FastAPI.

El token viaja en el cuerpo, nunca en la ruta ni en la query. Desde el enlace solo se cambian día y hora: ningún cuerpo
admite otro dato del turno.
"""

from pydantic import BaseModel, ConfigDict, Field

from web_backend.esquemas_espera import LARGO_FECHA, MAX_LARGO_TOKEN

# De más para una fecha y hora con zona en ISO 8601.
MAX_LARGO_INICIO = 40


class EnlaceTurnoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=MAX_LARGO_TOKEN)


class HorariosDelEnlaceIn(EnlaceTurnoIn):
    desde: str = Field(max_length=LARGO_FECHA)
    hasta: str = Field(max_length=LARGO_FECHA)


class MoverDelEnlaceIn(EnlaceTurnoIn):
    inicio: str = Field(max_length=MAX_LARGO_INICIO)
