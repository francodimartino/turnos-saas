"""Cuerpos de los endpoints de turnos y packs (ARCHITECTURE.md §7.1): modelos de entrada, sin FastAPI.

Todas las fechas exigen zona horaria. Los modelos descartan los campos que no corresponden (`extra="ignore"`): el
tenant sale siempre de la sesión y el estado inicial lo decide el servidor.
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator
from turnos_http.fechas import Instante

MAX_SESIONES_PACK = 1000
MAX_LARGO_EMAIL_CUERPO = 320  # cota del cuerpo; el formato lo valida el dominio con `clientes.normalizar_email`
MAX_LARGO_MOTIVO = 200
MAX_CANTIDAD_ESPERADA = 1_000_000


def _aware(valor: datetime) -> datetime:
    if valor.tzinfo is None or valor.tzinfo.utcoffset(valor) is None:
        raise ValueError("la fecha debe incluir zona horaria (por ejemplo 2030-03-04T10:00:00-03:00)")
    return valor


class AltaTurno(BaseModel):
    # `extra="ignore"`: un `tenant_id` o un `status` en el body se descartan; el tenant sale de la sesión.
    model_config = ConfigDict(extra="ignore")

    end_customer_id: uuid.UUID
    service_id: uuid.UUID
    professional_id: uuid.UUID
    start_at: Instante
    booking_pack_id: uuid.UUID | None = None

    @field_validator("start_at")
    @classmethod
    def _inicio_con_zona(cls, valor: datetime) -> datetime:
        return _aware(valor)


class MoverTurno(BaseModel):
    model_config = ConfigDict(extra="ignore")

    start_at: Instante

    @field_validator("start_at")
    @classmethod
    def _inicio_con_zona(cls, valor: datetime) -> datetime:
        return _aware(valor)


class AltaPack(BaseModel):
    # `origin` y `payment_status` no se aceptan del cliente: acá siempre es `manual_grant`.
    model_config = ConfigDict(extra="ignore")

    end_customer_id: uuid.UUID
    service_id: uuid.UUID
    total_sessions: int = Field(ge=1, le=MAX_SESIONES_PACK)
    expires_at: Instante | None = None

    @field_validator("expires_at")
    @classmethod
    def _vencimiento_con_zona(cls, valor: datetime | None) -> datetime | None:
        return None if valor is None else _aware(valor)


class RechazoTurno(BaseModel):
    """Rechazar un turno por aprobar. El `motivo` es opcional y lo ve el cliente (en el aviso y en la web)."""

    model_config = ConfigDict(extra="ignore")

    motivo: str | None = Field(default=None, max_length=MAX_LARGO_MOTIVO)


class CancelacionEnBloque(BaseModel):
    """Cancelar los turnos futuros de la ficha con ese email. Sin `confirmar` solo cuenta (vista previa).

    Para confirmar hacen falta el `motivo` (queda en `audit_log`) y la `cantidad_esperada` que mostró la vista
    previa: si en el medio cambió, no se cancela nada.
    """

    model_config = ConfigDict(extra="ignore")

    email: str = Field(max_length=MAX_LARGO_EMAIL_CUERPO)
    confirmar: bool = False
    cantidad_esperada: int | None = Field(default=None, ge=0, le=MAX_CANTIDAD_ESPERADA)
    motivo: str | None = Field(default=None, max_length=MAX_LARGO_MOTIVO)
