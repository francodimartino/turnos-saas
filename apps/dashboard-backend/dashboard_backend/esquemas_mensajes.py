"""Cuerpos de entrada de `/mensajes`: validación de forma, sin reglas de negocio ni FastAPI."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict

# Fuera de estos años, pasar la hora a la zona del negocio o sumarle un día se sale de lo que `datetime` puede guardar.
ANIO_MINIMO, ANIO_MAXIMO = 2000, 2100


def _fecha_admitida(valor: datetime) -> datetime:
    if not ANIO_MINIMO <= valor.year <= ANIO_MAXIMO:
        raise ValueError(f"el año tiene que estar entre {ANIO_MINIMO} y {ANIO_MAXIMO}")
    return valor


Fecha = Annotated[AwareDatetime, AfterValidator(_fecha_admitida)]


class _Entrada(BaseModel):
    model_config = ConfigDict(extra="ignore")


class BorradorDeTurno(_Entrada):
    booking_id: uuid.UUID


class BorradorDeRecuperacion(_Entrada):
    end_customer_id: uuid.UUID


class BorradorDeHueco(_Entrada):
    """El espacio libre que se ofrece, con las horas que da `GET /agenda` (entre los años 2000 y 2100)."""

    professional_id: uuid.UUID
    start_at: Fecha
    end_at: Fecha


class EnvioCuerpo(_Entrada):
    """Recordatorio y cambio llevan `booking_id`; aviso de hueco, `aviso_hueco_id`; recuperación, `end_customer_id`."""

    tipo: Literal["recordatorio", "cambio", "aviso_hueco", "recuperacion"]
    booking_id: uuid.UUID | None = None
    aviso_hueco_id: uuid.UUID | None = None
    end_customer_id: uuid.UUID | None = None
