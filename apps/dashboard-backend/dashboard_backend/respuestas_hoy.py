"""Modelos de respuesta de `GET /hoy` (ARCHITECTURE.md §7.1). Las horas salen en la zona del negocio."""

import uuid
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from dashboard_backend.respuestas_comunes import FechaHora


class TitularOut(BaseModel):
    situacion: Literal[
        "sin_turnos", "cerrado", "todo_lleno", "todo_flojo", "tranqui_a_full", "a_full_a_tranqui", "parejo"
    ]
    linea1: str
    linea2: str
    # Solo cuando las mitades del día son distintas.
    hora: FechaHora | None
    turnos: int


class MediaHoraOut(BaseModel):
    start_at: FechaHora
    end_at: FechaHora
    ocupados: int
    activos: int
    # `alta`: dos tercios o más. Null si nadie atiende en esa media hora.
    nivel: Literal["alta", "baja"] | None
    # Es parte del hueco destacado.
    hueco: bool


class HuecoDeHoyOut(BaseModel):
    professional_id: uuid.UUID
    professional_name: str
    start_at: FechaHora
    end_at: FechaHora
    personas_en_espera: int


class DestinatarioDeTareaOut(BaseModel):
    end_customer_id: uuid.UUID
    customer_name: str
    enviado: bool
    enviado_at: FechaHora | None


class TurnoSinConfirmarOut(DestinatarioDeTareaOut):
    booking_id: uuid.UUID
    service_name: str
    professional_name: str
    start_at: FechaHora


class ClienteParaRecuperarOut(DestinatarioDeTareaOut):
    ultima_visita: date
    dias_desde_ultima: int
    intervalo_dias: int


class TareaAprobarOut(BaseModel):
    tipo: Literal["aprobar"]
    cantidad: int
    turnos_nuevos: int
    cambios: int
    # El vencimiento más próximo.
    vence_at: FechaHora


class TareaHuecoOut(BaseModel):
    tipo: Literal["hueco"]
    cantidad: int
    destinatarios: list[DestinatarioDeTareaOut]


class TareaConfirmarOut(BaseModel):
    tipo: Literal["confirmar"]
    cantidad: int
    destinatarios: list[TurnoSinConfirmarOut]


class TareaRecuperarOut(BaseModel):
    tipo: Literal["recuperar"]
    cantidad: int
    destinatarios: list[ClienteParaRecuperarOut]


class ProfesionalSinAtencionOut(BaseModel):
    id: uuid.UUID
    name: str


class TareaSinAtencionOut(BaseModel):
    """Turnos futuros de quien ya no atiende. Solo para quien puede ver y gestionar turnos."""

    tipo: Literal["sin_atencion"]
    cantidad: int
    # La del turno más próximo primero.
    profesionales: list[ProfesionalSinAtencionOut]
    primero_at: FechaHora


TareaOut = Annotated[
    TareaSinAtencionOut | TareaAprobarOut | TareaHuecoOut | TareaConfirmarOut | TareaRecuperarOut,
    Field(discriminator="tipo"),
]


class HoyOut(BaseModel):
    dia: date
    ahora: FechaHora
    zona_horaria: str
    # Hoy no atiende nadie: sin horarios o todo bloqueado.
    cerrado: bool
    # Null si está cerrado y no hay turnos.
    apertura: FechaHora | None
    cierre: FechaHora | None
    titular: TitularOut
    onda: list[MediaHoraOut]
    hueco: HuecoDeHoyOut | None
    # En orden: sin_atencion y después, como mucho tres entre aprobar, hueco, confirmar y recuperar.
    tareas: list[TareaOut]
