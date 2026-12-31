"""Tope de pedidos de la API autenticada de la administración, por sesión (ARCHITECTURE.md §6).

Se cuenta con el token ya verificado (administrador, con la firma y el vencimiento en regla) y antes de tocar la base:
frena a una sesión robada o a un panel que entra en bucle. Un token que no pasa la verificación no gasta el cupo de
nadie. Acá no hay tope por negocio: la administración no trabaja sobre un negocio activo.

El contador vive en la memoria del proceso (el mismo `LimitadorIntentos` del login): un reinicio lo vacía y con N
instancias cada una cuenta por separado (el tope efectivo sería hasta N veces el configurado).
"""

import hashlib
import logging
import math
import time
from collections.abc import Callable

from platform_auth import IdentidadJWT
from turnos_http import error_http
from turnos_proteccion_login import LimitadorIntentos

VENTANA_SEG = 60
LIMITE_SESION_DEFECTO = 300
CODIGO_DEMASIADOS_PEDIDOS = "demasiados_pedidos"
MENSAJE_DEMASIADOS_PEDIDOS = "Hiciste demasiados pedidos seguidos. Esperá un momento y volvé a probar."

_log = logging.getLogger("admin_backend.tope_pedidos")


class TopePedidos:
    def __init__(self, por_sesion: int, *, reloj: Callable[[], float] = time.monotonic):
        self._sesiones = LimitadorIntentos(por_sesion, VENTANA_SEG, reloj=reloj)

    def contar_sesion(self, identidad: IdentidadJWT) -> None:
        """429 si la sesión ya gastó su cupo. Sin `session_id` en el token se cuenta por cuenta."""
        # Resumida: el identificador de la sesión no queda ni en la memoria del contador ni en sus variables locales.
        clave = hashlib.sha256(str(identidad.session_id or identidad.user_id).encode()).hexdigest()
        resultado = self._sesiones.intentar(clave)
        if resultado.permitido:
            return
        _log.warning("tope_de_pedidos", extra={"codigo_error": CODIGO_DEMASIADOS_PEDIDOS, "motivo": "sesion"})
        error = error_http(429, CODIGO_DEMASIADOS_PEDIDOS, MENSAJE_DEMASIADOS_PEDIDOS)
        error.headers = {"Retry-After": str(max(1, math.ceil(resultado.espera_seg)))}
        raise error
