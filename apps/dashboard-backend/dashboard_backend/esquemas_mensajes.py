"""Cuerpos de entrada de `/mensajes`: validación de forma, sin reglas de negocio ni FastAPI."""

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict
from turnos_http.fechas import InstanteConZona


class _Entrada(BaseModel):
    model_config = ConfigDict(extra="ignore")


class BorradorDeTurno(_Entrada):
    booking_id: uuid.UUID


class BorradorDeRecuperacion(_Entrada):
    end_customer_id: uuid.UUID


class BorradorDeHueco(_Entrada):
    """El espacio libre que se ofrece, con las horas que da `GET /agenda` (entre los años 2000 y 2100)."""

    professional_id: uuid.UUID
    start_at: InstanteConZona
    end_at: InstanteConZona


class EnvioCuerpo(_Entrada):
    """Recordatorio y cambio llevan `booking_id`; aviso de hueco, `aviso_hueco_id`; recuperación, `end_customer_id`."""

    tipo: Literal["recordatorio", "cambio", "aviso_hueco", "recuperacion"]
    booking_id: uuid.UUID | None = None
    aviso_hueco_id: uuid.UUID | None = None
    end_customer_id: uuid.UUID | None = None
