"""Modelos de respuesta de `/mensajes` (ARCHITECTURE.md §7.1). Las horas salen en la zona del negocio."""

import uuid
from typing import Literal

from pydantic import BaseModel

from dashboard_backend.respuestas_comunes import FechaHora

TipoDeMensaje = Literal["recordatorio", "cambio", "aviso_hueco", "recuperacion"]


class BorradorOut(BaseModel):
    """Un mensaje listo para abrir en WhatsApp. No está enviado hasta que se confirme en `POST /mensajes/envios`."""

    tipo: TipoDeMensaje
    end_customer_id: uuid.UUID
    customer_name: str | None
    # En formato E.164.
    customer_phone: str
    texto: str
    # El enlace que ya va dentro del texto.
    enlace: str
    # `wa.me` con el texto. Si el texto se edita, se arma de nuevo con `customer_phone` sin el `+`.
    whatsapp_url: str
    booking_id: uuid.UUID | None
    aviso_hueco_id: uuid.UUID | None
    start_at: FechaHora | None


class SinTelefonoOut(BaseModel):
    end_customer_id: uuid.UUID
    customer_name: str | None


class BorradoresDeHuecoOut(BaseModel):
    borradores: list[BorradorOut]
    # Les sirve el hueco pero no tienen un teléfono válido: no se les creó aviso.
    sin_telefono: list[SinTelefonoOut]
    # Les falta el aviso y quedaron fuera de esta tanda: salen en el pedido siguiente.
    restantes: int


class EnvioOut(BaseModel):
    id: uuid.UUID
    tipo: TipoDeMensaje
    end_customer_id: uuid.UUID
    booking_id: uuid.UUID | None
    aviso_hueco_id: uuid.UUID | None
    confirmado_at: FechaHora
