"""Modelos de respuesta de las reservas, sin FastAPI. Datos mínimos: nunca llevan datos de otra persona."""

import uuid
from datetime import datetime
from typing import Literal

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
    # qué pasó con el último pedido de cambio (7 días desde el resultado); `inicio` es el horario que vale
    resultado_cambio: Literal["aprobado", "rechazado", "vencido"] | None
    # quién lo atendía, solo si el turno se pasó, esa persona ya no atiende y el turno no empezó
    atendia_antes: str | None
    profesional_atiende: bool  # falso: quien figura en el turno ya no atiende


class TurnoCanceladoOut(BaseModel):
    """Un turno propio que no salió (su estado en la base es `cancelled`)."""

    id: uuid.UUID
    servicio: str
    profesional: str
    inicio: datetime
    fin: datetime
    desenlace: Literal["rechazado", "vencido", "cancelado"]  # `vencido`: el negocio no respondió a tiempo
    motivo: str | None  # el que escribió el negocio al rechazarlo, si escribió uno


class MisTurnosOut(BaseModel):
    turnos: list[TurnoPropioOut]  # los vigentes
    cancelados: list[TurnoCanceladoOut]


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
