"""Modelos de respuesta del acceso por código y de los datos propios, sin FastAPI.

Ninguna lleva el token ni el código; el email solo viaja en `MisDatosOut`, y es el de la propia persona.
"""

from datetime import datetime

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


class ReautenticadaOut(BaseModel):
    """La verificación reciente se renovó: vale `vigencia_minutos` para ver o borrar los propios datos."""

    estado: str
    vigencia_minutos: int


class CanalOut(BaseModel):
    canal: str
    identificador: str
    verificado: bool


class PoliticaOut(BaseModel):
    version: str
    aceptada_at: datetime


class MisDatosOut(BaseModel):
    """Solo lo que la persona dio y la web guarda de ella: nunca ids internos, otros negocios ni otras personas."""

    nombre: str | None
    telefono: str | None
    email: str | None
    canales: list[CanalOut]
    politica: PoliticaOut | None
