"""Modelos de respuesta del acceso por código, sin FastAPI. Nunca llevan el token, el código ni el email."""

from pydantic import BaseModel


class CodigoPedidoOut(BaseModel):
    """Igual exista o no el email: no dice si había una ficha, ni si el envío ya salió."""

    estado: str
    vigencia_minutos: int


class SesionIniciadaOut(BaseModel):
    """El token viaja solo en la cookie `HttpOnly`; acá solo el estado y cuánto dura."""

    estado: str
    expira_en_seg: int


class SesionActualOut(BaseModel):
    autenticada: bool
    expira_en_seg: int


class SesionCerradaOut(BaseModel):
    estado: str
