"""Cuerpo del pedido de denuncia de un negocio: solo forma y topes de tamaño, sin FastAPI.

Lo que no cumple es 422 `parametros_invalidos` con el nombre del campo, sin repetir el valor recibido. El motivo es de
una lista cerrada; el texto es opcional salvo con el motivo `otro`, tiene un largo máximo y no admite HTML ni
caracteres de control (el salto de línea sí).
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

MAX_LARGO_TEXTO = 500
MIN_LARGO_TEXTO_OTRO = 10
MAX_LARGO_TOKEN_CAPTCHA = 4096
_HTML = frozenset("<>")


def _es_de_control(caracter: str) -> bool:
    return (ord(caracter) < 32 and caracter != "\n") or ord(caracter) == 127 or 0x80 <= ord(caracter) < 0xA0


class DenunciaIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    motivo: Literal["suplantacion", "contenido_inapropiado", "fraude", "spam", "otro"]
    # Hasta 4 veces el tope antes de recortar los espacios: el largo real se valida ya normalizado.
    texto: str = Field(default="", max_length=MAX_LARGO_TEXTO * 4)
    turnstile_token: str | None = Field(default=None, max_length=MAX_LARGO_TOKEN_CAPTCHA)

    @field_validator("texto")
    @classmethod
    def _texto_valido(cls, valor: str, info: ValidationInfo) -> str:
        texto = valor.replace("\r\n", "\n").strip()
        if len(texto) > MAX_LARGO_TEXTO:
            raise ValueError("el texto es demasiado largo")
        if any(c in _HTML or _es_de_control(c) for c in texto):
            raise ValueError("el texto no admite HTML ni caracteres de control")
        if info.data.get("motivo") == "otro" and len(texto) < MIN_LARGO_TEXTO_OTRO:
            raise ValueError("con el motivo otro hace falta explicar el problema")
        return texto
