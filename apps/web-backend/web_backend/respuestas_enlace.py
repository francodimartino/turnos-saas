"""Lo que responde el enlace privado de un turno, sin FastAPI. Nunca lleva datos personales."""

from datetime import datetime

from pydantic import BaseModel

from web_backend.respuestas_error import DetalleFueraDePlazoOut


class EnlaceTurnoOut(BaseModel):
    """Lo único que muestra el enlace."""

    negocio: str
    codigo: str  # el código corto del turno, para el comprobante: no da acceso a nada
    servicio: str
    profesional: str
    inicio: datetime
    fin: datetime
    estado: str  # `confirmed`, o `pending` si el negocio todavía tiene que aprobarlo
    confirmado: bool  # la persona ya dijo que va a asistir
    inicio_propuesto: datetime | None  # el horario pedido, solo si espera la aprobación del negocio
    fin_propuesto: datetime | None
    cambio_vence_en: datetime | None
    en_plazo: bool  # todavía se puede cancelar o cambiar de horario desde el enlace
    horas_plazo: int
    contacto: str | None  # el del local, solo cuando ya no está en plazo
    # quién lo atendía, solo si el turno se pasó, esa persona ya no atiende y el turno no empezó
    atendia_antes: str | None
    profesional_atiende: bool  # falso: quien figura en el turno ya no atiende


class DetalleFueraDePlazoEnlaceOut(DetalleFueraDePlazoOut):
    contacto: str | None


class ErrorFueraDePlazoEnlaceOut(BaseModel):
    detail: DetalleFueraDePlazoEnlaceOut
