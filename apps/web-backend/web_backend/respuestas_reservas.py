"""Modelos de respuesta de las reservas, sin FastAPI. Datos mínimos: nunca llevan datos de otra persona."""

import uuid
from datetime import datetime

from pydantic import BaseModel


class ReservaOut(BaseModel):
    id: uuid.UUID
    estado: str  # `confirmed`, o `pending` si el negocio tiene que aprobarla
    servicio: str
    profesional: str
    inicio: datetime
    fin: datetime
    vence_en: datetime | None  # hasta cuándo espera la aprobación del negocio (solo `pending`)


class TurnoPropioOut(BaseModel):
    id: uuid.UUID
    servicio: str
    profesional: str
    inicio: datetime
    fin: datetime
    estado: str


class MisTurnosOut(BaseModel):
    turnos: list[TurnoPropioOut]
