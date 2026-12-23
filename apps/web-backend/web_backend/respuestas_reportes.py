"""Respuesta de la denuncia de un negocio: siempre la misma, exista o no el negocio denunciado."""

from typing import Literal

from pydantic import BaseModel


class DenunciaOut(BaseModel):
    estado: Literal["recibida"]
