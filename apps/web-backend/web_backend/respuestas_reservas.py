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


class AlternativaOut(BaseModel):
    """Un horario libre cercano al que estaba ocupado, con quién lo atendería."""

    inicio: datetime
    fin: datetime
    profesional_id: uuid.UUID
    profesional: str


class TurnoPropioOut(BaseModel):
    id: uuid.UUID
    codigo: str  # el código corto del turno: no da acceso a nada
    servicio: str
    profesional: str
    inicio: datetime
    fin: datetime
    estado: str
    inicio_propuesto: datetime | None  # el horario pedido, solo si espera la aprobación del negocio y no venció
    fin_propuesto: datetime | None
    cambio_vence_en: datetime | None  # hasta cuándo espera la respuesta del negocio


class MisTurnosOut(BaseModel):
    turnos: list[TurnoPropioOut]


class CancelacionOut(BaseModel):
    id: uuid.UUID
    codigo: str
    estado: str  # siempre `cancelled`
    inicio: datetime
    fin: datetime


class MovimientoOut(BaseModel):
    id: uuid.UUID
    codigo: str
    resultado: str  # `movido`, o `pendiente_de_aprobacion` si el negocio tiene que aprobar el cambio
    inicio: datetime  # el horario vigente: el nuevo si se movió, el original si el cambio espera al negocio
    fin: datetime
    inicio_propuesto: datetime | None  # el horario pedido, solo si espera la aprobación del negocio
    fin_propuesto: datetime | None
    cambio_vence_en: datetime | None  # hasta cuándo espera la respuesta del negocio
