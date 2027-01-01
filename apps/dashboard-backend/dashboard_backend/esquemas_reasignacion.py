"""Cuerpos de los endpoints para pasar turnos a otra persona (`rutas_reasignacion`)."""

import uuid

from pydantic import BaseModel, ConfigDict, Field

from dashboard_backend.reasignacion import TOPE_POR_PEDIDO


class Asignacion(BaseModel):
    model_config = ConfigDict(extra="ignore")
    turno_id: uuid.UUID
    profesional_id: uuid.UUID


class PasarTurnos(BaseModel):
    model_config = ConfigDict(extra="ignore")
    asignaciones: list[Asignacion] = Field(min_length=1, max_length=TOPE_POR_PEDIDO)
