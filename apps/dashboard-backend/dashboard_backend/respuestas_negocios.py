"""Respuestas de la lista de negocios de la cuenta y de la entrada a uno."""

from pydantic import BaseModel


class NegocioOut(BaseModel):
    id: str
    nombre: str
    is_owner: bool


class CuentaOut(BaseModel):
    user_id: str


class NegociosOut(BaseModel):
    negocios: list[NegocioOut]


class ContextoNegocioOut(BaseModel):
    tenant_id: str
    is_owner: bool
    permisos: list[str]


class InvitacionAceptadaOut(BaseModel):
    """El negocio al que la cuenta acaba de sumarse. Hay que refrescar el token antes de entrar."""

    tenant_id: str
