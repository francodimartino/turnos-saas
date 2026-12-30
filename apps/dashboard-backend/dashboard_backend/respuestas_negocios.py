"""Respuestas de la lista de negocios de la cuenta y de la entrada a uno."""

from pydantic import BaseModel


class NegocioOut(BaseModel):
    id: str
    nombre: str
    is_owner: bool


class NegociosOut(BaseModel):
    negocios: list[NegocioOut]


class ContextoNegocioOut(BaseModel):
    tenant_id: str
    is_owner: bool
    permisos: list[str]
