"""Lo que responden la lista de espera y el enlace de un aviso de hueco, sin FastAPI."""

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel


class PedidoEsperaOut(BaseModel):
    id: uuid.UUID
    servicio_id: uuid.UUID
    servicio: str
    # Nulos: "cualquiera".
    profesional_id: uuid.UUID | None
    profesional: str | None
    dia: date
    franja: Literal["manana", "tarde", "cualquiera"]
    estado: Literal["activo", "cumplido", "cancelado"]


class PedidosEsperaOut(BaseModel):
    pedidos: list[PedidoEsperaOut]


class HuecoOfrecidoOut(BaseModel):
    """Lo único que muestra el enlace."""

    negocio: str
    servicio: str
    profesional: str
    inicio: datetime
    fin: datetime
