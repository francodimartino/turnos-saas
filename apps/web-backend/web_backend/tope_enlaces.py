"""Tope de intentos con un enlace que no sirve, por IP y negocio: enlaces de un aviso de hueco y de un turno.

`MAX_FALLOS_ENLACE_IP_HORA` por hora. Se cuentan en `fallos_codigo_web` con un HMAC propio por tipo de enlace (`de`),
así no se mezclan entre sí ni con los del código de ingreso. El tope es solo de los fallos: quien llama busca primero el
enlace y llega acá únicamente si no sirve, así un enlace que sirve no escribe, no toma ningún candado y no se frena por
los fallos de otros desde la misma red. Adivinar un enlace no es posible por su largo (256 bits al azar).

El candado por (negocio, IP) se intenta sin esperar, para que ningún pedido quede haciendo fila con una conexión tomada:
si está ocupado se responde el mismo 429, con una espera corta. Como el intento fallido se anota en la transacción,
quien llama la confirma y recién después responde el error. Sin FastAPI.
"""

import hashlib
import hmac
import uuid
from typing import Any, Literal

from web_backend import consultas_acceso as sql_acceso
from web_backend import reservas

MAX_FALLOS_ENLACE_IP_HORA = 10
ESPERA_CANDADO_OCUPADO_SEG = 1

TipoDeEnlace = Literal["hueco", "turno"]


class DemasiadosIntentos(reservas.ErrorReserva):
    estado = 429
    codigo = "demasiados_intentos"
    mensaje = "Hubo demasiados intentos. Probá de nuevo más tarde."

    def __init__(self, espera_seg: int) -> None:
        super().__init__("tope de intentos con enlaces excedido")
        self.espera_seg = espera_seg


def _hmac(clave: str, dominio: str, *partes: str) -> str:
    mensaje = "\x00".join((dominio, *partes)).encode()
    return hmac.new(clave.encode(), mensaje, hashlib.sha256).hexdigest()


async def anotar_fallo(conn: Any, tenant_id: uuid.UUID, clave: str, ip: str, de: TipoDeEnlace) -> None:
    """Anota el intento de una IP con un enlace que no sirve, o levanta `DemasiadosIntentos` sin escribir nada.

    El candado hace que los intentos simultáneos no pasen todos el tope.
    """
    ip_hash = _hmac(clave, f"ip_enlace_{de}", str(tenant_id), ip)
    if not await conn.fetchval(sql_acceso.SQL_INTENTAR_BLOQUEO, f"enlace:{tenant_id}:{ip_hash}"):
        raise DemasiadosIntentos(ESPERA_CANDADO_OCUPADO_SEG)
    fila = await conn.fetchrow(sql_acceso.SQL_ESPERA_TOPE_FALLOS_HORA, tenant_id, ip_hash, MAX_FALLOS_ENLACE_IP_HORA)
    if fila is not None:
        raise DemasiadosIntentos(int(fila["espera_seg"]))
    await conn.fetchval(
        sql_acceso.SQL_REGISTRAR_FALLO, tenant_id, _hmac(clave, f"enlace_{de}", str(tenant_id)), ip_hash
    )
