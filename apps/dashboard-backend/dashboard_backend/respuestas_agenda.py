"""Modelos de respuesta de `GET /agenda` (ARCHITECTURE.md §7.1). Las horas salen en la zona del negocio."""

import uuid
from datetime import date

from pydantic import BaseModel

from dashboard_backend.respuestas_comunes import FechaHora


class IntervaloOut(BaseModel):
    """Un intervalo semiabierto [start_at, end_at)."""

    start_at: FechaHora
    end_at: FechaHora


class EspacioLibreOut(IntervaloOut):
    """Un espacio libre. `ofrecible`: alcanza para ofrecérselo a alguien de la lista de espera."""

    ofrecible: bool
    personas_en_espera: int


class ProfesionalEnAgendaOut(BaseModel):
    professional_id: uuid.UUID
    professional_name: str
    # Horario de atención del día, sin descontar nada.
    ventanas: list[IntervaloOut]
    # Las ventanas menos turnos y bloqueos.
    libres: list[EspacioLibreOut]


class AgendaOut(BaseModel):
    dia: date
    zona_horaria: str
    # Ningún profesional activo atiende ese día de la semana.
    sin_horarios: bool
    # Mínimo y máximo de las ventanas y de los turnos del día; null si no hay ni unas ni otros.
    apertura: FechaHora | None
    cierre: FechaHora | None
    profesionales: list[ProfesionalEnAgendaOut]
