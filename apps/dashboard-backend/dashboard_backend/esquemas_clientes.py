"""Cuerpos de entrada de `/clientes`: validación de forma, sin reglas de negocio ni FastAPI."""

import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from turnos_dominio.valores_json import contiene_no_finito


def _sin_no_finitos(valor: dict[str, Any] | None) -> dict[str, Any] | None:
    """Infinity/NaN, aun anidados, no entran en jsonb: sin esto terminaban en un 500 al insertar."""
    if valor is not None and contiene_no_finito(valor):
        raise ValueError("extra_data no admite valores no finitos (Infinity, NaN)")
    return valor


class AltaCliente(BaseModel):
    # `extra="ignore"`: un `tenant_id` en el body se descarta; el tenant sale de la sesión.
    model_config = ConfigDict(extra="ignore")

    phone: str = Field(max_length=64)
    name: str = Field(max_length=200)
    # Sin tope acá: el largo lo valida `normalizar_email` y responde `email_invalido` (error de dominio con código).
    email: str | None = None
    extra_data: dict[str, Any] = Field(default_factory=dict)

    _finito = field_validator("extra_data")(_sin_no_finitos)


class UnionClientes(BaseModel):
    """La ficha de la ruta es la que queda; `absorber_id` es la que se absorbe y se anonimiza.

    `email_mostrado` es el que la persona vio antes de confirmar (`GET /clientes/{id}/unir`), null si no había. Es
    obligatorio: sin él no se une.
    """

    model_config = ConfigDict(extra="ignore")

    absorber_id: uuid.UUID
    email_mostrado: str | None = Field(max_length=320)


class ConfirmacionTelefono(BaseModel):
    """El número que la persona tenía en pantalla: se confirma ese y ningún otro."""

    model_config = ConfigDict(extra="ignore")

    telefono: str = Field(min_length=1, max_length=64)


class EdicionCliente(BaseModel):
    model_config = ConfigDict(extra="ignore")

    phone: str | None = Field(default=None, max_length=64)
    name: str | None = Field(default=None, max_length=200)
    # Sin tope acá: el largo lo valida `normalizar_email` y responde `email_invalido` (error de dominio con código).
    email: str | None = None
    extra_data: dict[str, Any] | None = None
    # Notas internas del negocio; null o vacío las borra. El tope es el de la base.
    notas: str | None = Field(default=None, max_length=1000)

    _finito = field_validator("extra_data")(_sin_no_finitos)
