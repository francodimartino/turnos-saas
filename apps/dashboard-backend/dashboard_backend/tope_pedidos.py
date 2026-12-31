"""Tope de pedidos de la API autenticada del panel, por sesión y por negocio (ARCHITECTURE.md §6).

Por sesión se cuenta al entrar (con el token ya verificado, antes de tocar la base): frena a una sesión robada o a un
panel que entra en bucle. Por negocio se cuenta recién cuando la base confirmó en vivo que la cuenta pertenece a él:
con el `X-Negocio-Id` sin validar, cualquiera podría gastar el cupo de un negocio ajeno. Cada pedido cuenta una sola
vez por negocio, aunque abra varias transacciones.

El contador vive en la memoria del proceso (el mismo `LimitadorIntentos` del login): un reinicio lo vacía y con N
instancias cada una cuenta por separado (el tope efectivo sería hasta N veces el configurado).

El aviso `tope_de_pedidos` lleva el `tenant_id` cuando se conoce, para saber a quién ajustarle el tope. El de negocio
siempre lo sabe. El de sesión corta antes de validar la pertenencia, así que usa el último negocio validado en esa
sesión; si no hay ninguno, o el pedido declara otro, el aviso sale sin él (nunca con el `X-Negocio-Id` sin validar).
"""

import hashlib
import logging
import math
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

from platform_auth import IdentidadDashboard
from turnos_http import error_http
from turnos_proteccion_login import LimitadorIntentos

VENTANA_SEG = 60
LIMITE_SESION_DEFECTO = 300
LIMITE_NEGOCIO_DEFECTO = 300
SESIONES_RECORDADAS = 10_000  # sesiones de las que se recuerda el negocio; al pasarse se olvida la menos usada
CODIGO_DEMASIADOS_PEDIDOS = "demasiados_pedidos"
MENSAJE_DEMASIADOS_PEDIDOS = "Hiciste demasiados pedidos seguidos. Esperá un momento y volvé a probar."

_log = logging.getLogger("dashboard_backend.tope_pedidos")


class TopePedidos:
    def __init__(self, por_sesion: int, por_negocio: int, *, reloj: Callable[[], float] = time.monotonic):
        self._sesiones = LimitadorIntentos(por_sesion, VENTANA_SEG, reloj=reloj)
        self._negocios = LimitadorIntentos(por_negocio, VENTANA_SEG, reloj=reloj)
        self._negocio_de_sesion: OrderedDict[str, uuid.UUID] = OrderedDict()

    def contar_sesion(self, identidad: IdentidadDashboard) -> None:
        """429 si la sesión ya gastó su cupo. Sin `session_id` en el token se cuenta por cuenta."""
        # Resumida: el identificador de la sesión no queda ni en la memoria del contador ni en sus variables locales.
        clave = hashlib.sha256(str(identidad.session_id or identidad.user_id).encode()).hexdigest()
        identidad.estado_pedido.clave_sesion = clave
        _contar(self._sesiones, clave, "sesion", lambda: self._negocio_conocido(identidad, clave))

    def contar_negocio(self, pedido: Any, tenant_id: uuid.UUID) -> None:
        """429 si el negocio ya gastó su cupo. Solo con un `tenant_id` validado en vivo; `pedido` es el
        `request.state` (`IdentidadDashboard.estado_pedido`), donde se anota lo ya contado."""
        self._recordar_negocio(getattr(pedido, "clave_sesion", None), tenant_id)
        contados: frozenset[uuid.UUID] = getattr(pedido, "negocios_contados", frozenset())
        if tenant_id in contados:
            return
        _contar(self._negocios, str(tenant_id), "negocio", lambda: tenant_id)
        pedido.negocios_contados = contados | {tenant_id}

    def _recordar_negocio(self, clave: str | None, tenant_id: uuid.UUID) -> None:
        if clave is None:
            return
        self._negocio_de_sesion[clave] = tenant_id
        self._negocio_de_sesion.move_to_end(clave)
        while len(self._negocio_de_sesion) > SESIONES_RECORDADAS:
            self._negocio_de_sesion.popitem(last=False)

    def _negocio_conocido(self, identidad: IdentidadDashboard, clave: str) -> uuid.UUID | None:
        if identidad.negocio_activo is not None:
            return identidad.negocio_activo
        anterior = self._negocio_de_sesion.get(clave)
        return anterior if identidad.negocio_pedido in (None, anterior) else None


def _contar(limitador: LimitadorIntentos, clave: str, motivo: str, negocio: Callable[[], uuid.UUID | None]) -> None:
    resultado = limitador.intentar(clave)
    if resultado.permitido:
        return
    campos = {"codigo_error": CODIGO_DEMASIADOS_PEDIDOS, "motivo": motivo}
    if (tenant_id := negocio()) is not None:
        campos["tenant_id"] = str(tenant_id)
    _log.warning("tope_de_pedidos", extra=campos)
    error = error_http(429, CODIGO_DEMASIADOS_PEDIDOS, MENSAJE_DEMASIADOS_PEDIDOS)
    error.headers = {"Retry-After": str(max(1, math.ceil(resultado.espera_seg)))}
    raise error
