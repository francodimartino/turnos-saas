"""Reglas de la lista de espera y del enlace de un aviso de hueco que comparten los canales (ARCHITECTURE.md §2.12).

Quien ofrece un hueco genera la clave del enlace con `generar_clave_de_enlace` y guarda solo
`huella_de_clave_de_enlace`; quien atiende el enlace calcula la misma huella. La clave tiene 256 bits aleatorios,
así que alcanza con SHA-256 (sin un secreto compartido entre servicios).
"""

import hashlib
import re
import secrets
import uuid

FRANJAS = ("manana", "tarde", "cualquiera")
BYTES_CLAVE_DE_ENLACE = 32
# 32 bytes en base64 url-safe sin relleno: 43 caracteres. Se usa con `fullmatch`.
PATRON_CLAVE_DE_ENLACE = re.compile(r"[A-Za-z0-9_-]{43}")


def generar_clave_de_enlace() -> str:
    return secrets.token_urlsafe(BYTES_CLAVE_DE_ENLACE)


def huella_de_clave_de_enlace(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def profesional_compatible(del_pedido: uuid.UUID | None, del_hueco: uuid.UUID) -> bool:
    """Quien eligió un profesional solo recibe huecos de ese profesional; quien no eligió, de cualquiera."""
    return del_pedido is None or del_pedido == del_hueco
