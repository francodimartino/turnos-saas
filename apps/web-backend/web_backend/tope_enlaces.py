"""Tope de intentos con un enlace que no sirve, por IP y negocio: enlaces de un aviso de hueco y de un turno.

`MAX_FALLOS_ENLACE_IP_HORA` por hora. Se cuentan en `fallos_codigo_web` con un HMAC propio por tipo de enlace (`de`),
así no se mezclan entre sí ni con los del código de ingreso. Un intento que sirve no escribe nada. Como el intento
fallido se anota en la transacción, quien llama la confirma y recién después responde el error. Sin FastAPI.
"""

import hashlib
import hmac
import uuid
from typing import Any, Literal

from web_backend import consultas_acceso as sql_acceso
from web_backend import reservas

MAX_FALLOS_ENLACE_IP_HORA = 10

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


async def exigir_cupo(conn: Any, tenant_id: uuid.UUID, clave: str, ip: str, de: TipoDeEnlace) -> str:
    """Levanta `DemasiadosIntentos` si la IP agotó el tope; si no, devuelve su hash para `anotar_fallo`.

    Toma un lock por (negocio, IP) antes de contar: los intentos simultáneos no pasan todos el tope.
    """
    ip_hash = _hmac(clave, f"ip_enlace_{de}", str(tenant_id), ip)
    await conn.fetchval(sql_acceso.SQL_BLOQUEAR_PEDIDOS, f"enlace:{tenant_id}:{ip_hash}")
    fila = await conn.fetchrow(sql_acceso.SQL_ESPERA_TOPE_FALLOS_HORA, tenant_id, ip_hash, MAX_FALLOS_ENLACE_IP_HORA)
    if fila is not None:
        raise DemasiadosIntentos(int(fila["espera_seg"]))
    return ip_hash


async def anotar_fallo(conn: Any, tenant_id: uuid.UUID, clave: str, ip_hash: str, de: TipoDeEnlace) -> None:
    await conn.fetchval(
        sql_acceso.SQL_REGISTRAR_FALLO, tenant_id, _hmac(clave, f"enlace_{de}", str(tenant_id)), ip_hash
    )
