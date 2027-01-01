"""Respuestas de los endpoints para pasar turnos a otra persona (`rutas_reasignacion`)."""

import uuid

from pydantic import BaseModel
from turnos_http.fechas import Instante


class PersonaOut(BaseModel):
    id: uuid.UUID
    name: str


class TurnoFuturoOut(BaseModel):
    id: uuid.UUID
    start_at: Instante
    end_at: Instante
    status: str
    service_id: uuid.UUID
    service_name: str
    customer_name: str | None
    cambio_pendiente: bool
    pueden_tomarlo: list[PersonaOut]


class TurnosFuturosOut(BaseModel):
    total: int
    tope: int
    turnos: list[TurnoFuturoOut]


class EstadoCalendarioOut(BaseModel):
    estado: str


class PasadoOut(BaseModel):
    turno_id: uuid.UUID
    profesional_id: uuid.UUID
    profesional_name: str
    calendario: EstadoCalendarioOut
    calendario_anterior: str | None
    aviso: str


class NoPasadoOut(BaseModel):
    turno_id: uuid.UUID
    motivo: str


class PasarOut(BaseModel):
    pasados: list[PasadoOut]
    no_pasados: list[NoPasadoOut]
    restantes: int
    tope: int
