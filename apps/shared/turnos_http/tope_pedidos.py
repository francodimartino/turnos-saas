"""Tope de pedidos por sesión de las API autenticadas de los paneles (ARCHITECTURE.md §6).

Se cuenta con el token ya verificado y antes de tocar la base: frena a una sesión robada o a un panel que entra en
bucle. Cada backend decide dónde lo llama; el panel del negocio le suma su tope por negocio (`tope_pedidos` de
`dashboard-backend`).

El contador vive en la memoria del proceso (el mismo `LimitadorIntentos` del login): un reinicio lo vacía y con N
instancias cada una cuenta por separado (el tope efectivo sería hasta N veces el configurado).

El pedido que pasa el tope responde 429 `demasiados_pedidos` con `Retry-After` y deja el aviso `tope_de_pedidos` en el
log que indique el backend, sin la sesión ni la cuenta.
"""

import hashlib
import logging
import math
import time
import uuid
from collections.abc import Callable
from typing import Generic, TypeVar

from platform_auth import IdentidadJWT
from turnos_proteccion_login import LimitadorIntentos

from .errores import error_http

VENTANA_SEG = 60
LIMITE_SESION_DEFECTO = 300
CODIGO_DEMASIADOS_PEDIDOS = "demasiados_pedidos"
MENSAJE_DEMASIADOS_PEDIDOS = "Hiciste demasiados pedidos seguidos. Esperá un momento y volvé a probar."

Identidad = TypeVar("Identidad", bound=IdentidadJWT)


def clave_de_sesion(identidad: IdentidadJWT) -> str:
    """La sesión del token; sin `session_id` en él, la cuenta.

    Resumida: el identificador de la sesión no queda ni en la memoria del contador ni en sus variables locales."""
    return hashlib.sha256(str(identidad.session_id or identidad.user_id).encode()).hexdigest()


class TopePorSesion(Generic[Identidad]):
    """`Identidad` es la del backend: el panel usa la suya, con el negocio del pedido."""

    def __init__(self, por_sesion: int, *, log: logging.Logger, reloj: Callable[[], float] = time.monotonic):
        self._log = log
        self._sesiones = LimitadorIntentos(por_sesion, VENTANA_SEG, reloj=reloj)

    def contar_sesion(self, identidad: Identidad) -> None:
        """429 si la sesión ya gastó su cupo."""
        self._contar(self._sesiones, clave_de_sesion(identidad), "sesion")

    def _contar(
        self,
        limitador: LimitadorIntentos,
        clave: str,
        motivo: str,
        negocio: Callable[[], uuid.UUID | None] = lambda: None,
    ) -> None:
        """Cuenta un pedido en `limitador`; 429 si `clave` ya gastó su cupo. `negocio` solo se consulta al rechazar."""
        resultado = limitador.intentar(clave)
        if resultado.permitido:
            return
        campos = {"codigo_error": CODIGO_DEMASIADOS_PEDIDOS, "motivo": motivo}
        if (tenant_id := negocio()) is not None:
            campos["tenant_id"] = str(tenant_id)
        self._log.warning("tope_de_pedidos", extra=campos)
        error = error_http(429, CODIGO_DEMASIADOS_PEDIDOS, MENSAJE_DEMASIADOS_PEDIDOS)
        error.headers = {"Retry-After": str(max(1, math.ceil(resultado.espera_seg)))}
        raise error
