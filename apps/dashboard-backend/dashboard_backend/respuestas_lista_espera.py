"""Modelos de respuesta de `/lista-espera` (ARCHITECTURE.md §7.1)."""

import uuid
from datetime import date

from pydantic import BaseModel

from dashboard_backend.respuestas_comunes import FechaHora


class PedidoEnEsperaOut(BaseModel):
    id: uuid.UUID
    end_customer_id: uuid.UUID
    customer_name: str | None
    customer_phone: str | None
    service_id: uuid.UUID
    service_name: str
    # Los dos en null: cualquier profesional.
    professional_id: uuid.UUID | None
    professional_name: str | None
    dia: date
    # `manana`, `tarde` o `cualquiera`.
    franja: str
    created_at: FechaHora


class ListaEsperaOut(BaseModel):
    pedidos: list[PedidoEnEsperaOut]
    limite: int
    offset: int
