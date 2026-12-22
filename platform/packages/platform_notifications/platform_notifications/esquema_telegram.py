"""Esquema de lo que Telegram entrega al webhook (Pydantic). Todo update se valida acá antes de usarse.

Elección de `extra`: se IGNORAN los campos de más. La Bot API agrega campos sin avisar y un update válido no puede
descartarse por eso; el esquema declara solo lo que el bot lee. Se RECHAZAN, en cambio, los tipos incorrectos (los ids
son enteros, los textos son textos: nada se convierte en silencio con `str()`) y los campos requeridos ausentes
(`update_id`, `chat.id`, `from.id` de un botón). Los topes de tamaño son los de la propia API de Telegram (texto de
4096 caracteres, datos de un botón de 64): un update que los supera no viene de Telegram.

`validar_update` devuelve el update tipado o levanta `UpdateInvalido`, que nombra los campos con problema pero nunca
trae sus valores: un texto o un teléfono del cliente no llega a un log ni a un reporte de errores.
"""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError

MAX_TEXTO = 4096
MAX_DATOS_BOTON = 64
MAX_CAMPOS_REPORTADOS = 10
_ID_MAXIMO = 2**63 - 1


class UpdateInvalido(ValueError):
    """El update no cumple el esquema. `campos`: caminos de los campos con problema (`message.chat.id`), sin valores."""

    def __init__(self, campos: list[str]) -> None:
        self.campos = campos
        super().__init__("update de Telegram inválido: " + (", ".join(campos) or "update"))


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore")


class UsuarioTelegram(_Base):
    id: StrictInt


class ChatTelegram(_Base):
    id: StrictInt
    type: StrictStr = Field(default="private", max_length=32)


class ContactoTelegram(_Base):
    phone_number: StrictStr = Field(max_length=64)
    user_id: StrictInt | None = None


class MensajeTelegram(_Base):
    chat: ChatTelegram
    de: UsuarioTelegram | None = Field(default=None, alias="from")
    text: StrictStr | None = Field(default=None, max_length=MAX_TEXTO)
    contact: ContactoTelegram | None = None


class OrigenDelBoton(_Base):
    chat: ChatTelegram


class BotonTelegram(_Base):
    id: StrictStr = Field(max_length=128)
    de: UsuarioTelegram = Field(alias="from")
    data: StrictStr | None = Field(default=None, max_length=MAX_DATOS_BOTON)
    message: OrigenDelBoton | None = None


class UpdateTelegram(_Base):
    update_id: StrictInt = Field(ge=0, le=_ID_MAXIMO)
    message: MensajeTelegram | None = None
    callback_query: BotonTelegram | None = None


def validar_update(payload: Any) -> UpdateTelegram:
    """El update tipado, o `UpdateInvalido` (sin el contenido del payload) si no cumple el esquema."""
    try:
        return UpdateTelegram.model_validate(payload)
    except ValidationError as error:
        campos: list[str] = []
        for detalle in error.errors(include_input=False, include_url=False):
            camino = ".".join(str(parte) for parte in detalle["loc"]) or "update"
            if camino not in campos:
                campos.append(camino)
        raise UpdateInvalido(campos[:MAX_CAMPOS_REPORTADOS]) from None
