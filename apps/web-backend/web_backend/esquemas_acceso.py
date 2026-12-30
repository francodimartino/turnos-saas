"""Cuerpos de los pedidos del acceso por código: solo forma y topes de tamaño, sin FastAPI.

Lo que no cumple es 422 `parametros_invalidos` con el nombre del campo, sin repetir el valor recibido.
"""

from pydantic import BaseModel, ConfigDict, Field

from web_backend.acceso import LARGO_CODIGO, MAX_LARGO_EMAIL
from web_backend.reservas import MAX_LARGO_NOMBRE, MAX_LARGO_TELEFONO

# Solo dígitos ASCII (`[0-9]`, no `\d`: el motor de patrones de pydantic acepta otros dígitos).
PATRON_CODIGO = f"^[0-9]{{{LARGO_CODIGO}}}$"
MAX_LARGO_TOKEN_CAPTCHA = 4096


class PedirCodigoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=1, max_length=MAX_LARGO_EMAIL + 64)
    turnstile_token: str | None = Field(default=None, max_length=MAX_LARGO_TOKEN_CAPTCHA)


class IniciarSesionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=1, max_length=MAX_LARGO_EMAIL + 64)
    codigo: str = Field(min_length=LARGO_CODIGO, max_length=LARGO_CODIGO, pattern=PATRON_CODIGO)


class ReautenticarIn(IniciarSesionIn):
    """Mismo cuerpo que el ingreso: el email de la sesión y un código nuevo."""


class PedirCambioEmailIn(PedirCodigoIn):
    """Mismo cuerpo que pedir un código de ingreso, con el email nuevo."""


class ConfirmarCambioEmailIn(IniciarSesionIn):
    """El email nuevo y el código que llegó ahí."""


class EditarDatosIn(BaseModel):
    """Lo que no se manda no se toca. El email no se edita acá: exige un código (`/mis-datos/email`)."""

    model_config = ConfigDict(extra="forbid")

    nombre: str | None = Field(default=None, max_length=MAX_LARGO_NOMBRE)
    telefono: str | None = Field(default=None, max_length=MAX_LARGO_TELEFONO)
