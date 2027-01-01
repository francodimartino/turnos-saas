"""Modelos de respuesta de la conexión con Google Calendar: lo que sale por HTTP.

Ninguno trae el `code`, el `state` ni un token: la conexión se guarda en la base y la respuesta solo la describe.
"""

from typing import Literal

from pydantic import BaseModel

from dashboard_backend.respuestas_comunes import FechaHora


class UrlConexionOut(BaseModel):
    """Dirección de Google a la que el navegador manda al negocio a conceder el acceso."""

    url: str


class ResultadoCallbackOut(BaseModel):
    resultado: str
    profesional_id: str


class RetiroCalendarOut(BaseModel):
    """El retiro de la conexión tras una baja o un cambio de cuenta del perfil.

    `pendiente` mientras se borran eventos; `vencido` si pudieron quedar; `sin_revocar` si Google no aceptó revocar el
    permiso (puede haber además eventos sin borrar: `eventos_sin_borrar`).
    """

    estado: Literal["pendiente", "completo", "vencido", "sin_revocar"]
    eventos_sin_borrar: int
    desde: FechaHora
    cerrado: FechaHora | None


class EstadoCalendarOut(BaseModel):
    profesional_id: str
    conectado: bool
    conectado_desde: FechaHora | None
    google_configurado: bool
    puede_conectar: bool
    retiro: RetiroCalendarOut | None


class DesconexionOut(BaseModel):
    profesional_id: str
    conectado: bool
    habia_conexion: bool
