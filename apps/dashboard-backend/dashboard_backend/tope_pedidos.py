"""Tope de pedidos de la API autenticada del panel, por sesión y por negocio (ARCHITECTURE.md §6).

Por sesión se cuenta al entrar (con el token ya verificado, antes de tocar la base): frena a una sesión robada o a un
panel que entra en bucle. Por negocio se cuenta recién cuando la base confirmó en vivo que la cuenta pertenece a él:
con el `X-Negocio-Id` sin validar, cualquiera podría gastar el cupo de un negocio ajeno. Cada pedido cuenta una sola
vez por negocio, aunque abra varias transacciones.

El contador vive en la memoria del proceso (el mismo `LimitadorIntentos` del login): un reinicio lo vacía y con N
instancias cada una cuenta por separado (el tope efectivo sería hasta N veces el configurado).
"""

import hashlib
import logging
import math
import time
import uuid
from collections.abc import Callable
from typing import Any

from platform_auth import IdentidadDashboard
from turnos_http import error_http
from turnos_proteccion_login import LimitadorIntentos

VENTANA_SEG = 60
LIMITE_SESION_DEFECTO = 300
LIMITE_NEGOCIO_DEFECTO = 300
CODIGO_DEMASIADOS_PEDIDOS = "demasiados_pedidos"
MENSAJE_DEMASIADOS_PEDIDOS = "Hiciste demasiados pedidos seguidos. Esperá un momento y volvé a probar."

_log = logging.getLogger("dashboard_backend.tope_pedidos")


class TopePedidos:
    def __init__(self, por_sesion: int, por_negocio: int, *, reloj: Callable[[], float] = time.monotonic):
        self._sesiones = LimitadorIntentos(por_sesion, VENTANA_SEG, reloj=reloj)
        self._negocios = LimitadorIntentos(por_negocio, VENTANA_SEG, reloj=reloj)

    def contar_sesion(self, identidad: IdentidadDashboard) -> None:
        """429 si la sesión ya gastó su cupo. Sin `session_id` en el token se cuenta por cuenta."""
        # Resumida: el identificador de la sesión no queda ni en la memoria del contador ni en sus variables locales.
        clave = hashlib.sha256(str(identidad.session_id or identidad.user_id).encode()).hexdigest()
        _contar(self._sesiones, clave, "sesion")

    def contar_negocio(self, pedido: Any, tenant_id: uuid.UUID) -> None:
        """429 si el negocio ya gastó su cupo. Solo con un `tenant_id` validado en vivo; `pedido` es el
        `request.state` (`IdentidadDashboard.estado_pedido`), donde se anota lo ya contado."""
        contados: frozenset[uuid.UUID] = getattr(pedido, "negocios_contados", frozenset())
        if tenant_id in contados:
            return
        _contar(self._negocios, str(tenant_id), "negocio")
        pedido.negocios_contados = contados | {tenant_id}


def _contar(limitador: LimitadorIntentos, clave: str, motivo: str) -> None:
    resultado = limitador.intentar(clave)
    if resultado.permitido:
        return
    _log.warning("tope_de_pedidos", extra={"codigo_error": CODIGO_DEMASIADOS_PEDIDOS, "motivo": motivo})
    error = error_http(429, CODIGO_DEMASIADOS_PEDIDOS, MENSAJE_DEMASIADOS_PEDIDOS)
    error.headers = {"Retry-After": str(max(1, math.ceil(resultado.espera_seg)))}
    raise error
