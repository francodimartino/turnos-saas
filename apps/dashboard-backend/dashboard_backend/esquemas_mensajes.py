"""Cuerpos de entrada de `/mensajes`: validación de forma, sin reglas de negocio ni FastAPI."""

import uuid
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict


class _Entrada(BaseModel):
    model_config = ConfigDict(extra="ignore")


class BorradorDeTurno(_Entrada):
    booking_id: uuid.UUID


class BorradorDeRecuperacion(_Entrada):
    end_customer_id: uuid.UUID


class BorradorDeHueco(_Entrada):
    """El espacio libre que se ofrece, con las horas que da `GET /agenda`."""

    professional_id: uuid.UUID
    start_at: AwareDatetime
    end_at: AwareDatetime


class EnvioCuerpo(_Entrada):
    """Recordatorio y cambio llevan `booking_id`; aviso de hueco, `aviso_hueco_id`; recuperación, `end_customer_id`."""

    tipo: Literal["recordatorio", "cambio", "aviso_hueco", "recuperacion"]
    booking_id: uuid.UUID | None = None
    aviso_hueco_id: uuid.UUID | None = None
    end_customer_id: uuid.UUID | None = None
