"""Modelos de respuesta del acceso por código y de los datos propios, sin FastAPI.

Ninguna lleva el token ni el código; el email completo solo viaja en `MisDatosOut` (el de la propia persona);
`SesionActualOut` lo lleva enmascarado.
"""

from datetime import datetime

from pydantic import BaseModel

from web_backend.respuestas_espera import PedidoEsperaOut


class CodigoPedidoOut(BaseModel):
    """Igual exista o no el email: no dice si había una ficha, ni si el envío ya salió."""

    estado: str
    vigencia_minutos: int


class SesionIniciadaOut(BaseModel):
    """El token viaja solo en la cookie `HttpOnly`; acá solo el estado y cuánto dura."""

    estado: str
    expira_en_seg: int


class SesionActualOut(BaseModel):
    """`email_enmascarado` (`f***@gmail.com`) deja mostrar "reservás como..." en un dispositivo compartido sin exponer
    el email: el completo solo sale en `MisDatosOut`, con un código verificado hace menos de 10 minutos."""

    autenticada: bool
    expira_en_seg: int
    email_enmascarado: str | None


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
    lista_espera: list[PedidoEsperaOut]
