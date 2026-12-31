"""Tope de pedidos de la API autenticada del panel, por sesión y por negocio (ARCHITECTURE.md §6).

El conteo por sesión, el 429 y el aviso son los comunes a los dos paneles (`turnos_http.tope_pedidos`); acá está lo del
negocio. Por sesión se cuenta al entrar (con el token ya verificado, antes de tocar la base). Por negocio se cuenta
recién cuando la base confirmó en vivo que la cuenta pertenece a él: con el `X-Negocio-Id` sin validar, cualquiera
podría gastar el cupo de un negocio ajeno. Cada pedido cuenta una sola vez por negocio, aunque abra varias
transacciones. El contador de negocios también vive en la memoria del proceso.

El aviso `tope_de_pedidos` lleva el `tenant_id` cuando se conoce, para saber a quién ajustarle el tope. El de negocio
siempre lo sabe. El de sesión corta antes de validar la pertenencia, así que usa el último negocio validado en esa
sesión; si no hay ninguno, o el pedido declara otro, el aviso sale sin él (nunca con el `X-Negocio-Id` sin validar).
"""

import logging
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

from platform_auth import IdentidadDashboard
from turnos_http.tope_pedidos import VENTANA_SEG, TopePorSesion, clave_de_sesion
from turnos_proteccion_login import LimitadorIntentos

LIMITE_NEGOCIO_DEFECTO = 900
SESIONES_RECORDADAS = 10_000  # sesiones de las que se recuerda el negocio; al pasarse se olvida la menos usada

_log = logging.getLogger("dashboard_backend.tope_pedidos")


class TopePedidos(TopePorSesion[IdentidadDashboard]):
    def __init__(self, por_sesion: int, por_negocio: int, *, reloj: Callable[[], float] = time.monotonic):
        super().__init__(por_sesion, log=_log, reloj=reloj)
        self._negocios = LimitadorIntentos(por_negocio, VENTANA_SEG, reloj=reloj)
        self._negocio_de_sesion: OrderedDict[str, uuid.UUID] = OrderedDict()

    def contar_sesion(self, identidad: IdentidadDashboard) -> None:
        """429 si la sesión ya gastó su cupo. Sin `session_id` en el token se cuenta por cuenta."""
        clave = clave_de_sesion(identidad)
        identidad.estado_pedido.clave_sesion = clave
        self._contar(self._sesiones, clave, "sesion", lambda: self._negocio_conocido(identidad, clave))

    def contar_negocio(self, pedido: Any, tenant_id: uuid.UUID) -> None:
        """429 si el negocio ya gastó su cupo. Solo con un `tenant_id` validado en vivo; `pedido` es el
        `request.state` (`IdentidadDashboard.estado_pedido`), donde se anota lo ya contado."""
        self._recordar_negocio(getattr(pedido, "clave_sesion", None), tenant_id)
        contados: frozenset[uuid.UUID] = getattr(pedido, "negocios_contados", frozenset())
        if tenant_id in contados:
            return
        self._contar(self._negocios, str(tenant_id), "negocio", lambda: tenant_id)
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
