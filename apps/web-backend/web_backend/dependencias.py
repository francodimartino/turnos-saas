"""Dependencias de FastAPI de la web pública (ARCHITECTURE.md §3.1.3, §5.4.3).

Los routers de módulo resuelven en cada request lo que `crear_app` dejó en `app.state`: el pool de `web_reservas`, el
reloj, la configuración y los clientes de Turnstile y del email. Una prueba puede reemplazar `app.state` o cada
función en `app.dependency_overrides`.

El tenant de una transacción sale siempre de resolver el slug con la base, nunca del body, el query ni los headers.
"""

import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi import Request
from platform_tenancy import tenant_tx
from turnos_http import error_http
from turnos_observabilidad import contexto_log
from turnos_proteccion_login import ip_real

# Donde la ruta deja el negocio ya resuelto para que el log de la petición lo lleve como `tenant_id`.
CLAVE_TENANT_EN_SCOPE = "tenant_id_del_negocio"
# Conexiones de la base que los pedidos de una IP pueden tener a la vez, en todas las rutas juntas. Menor que el pool de
# la web (5): un solo origen no deja sin conexiones a los demás.
MAX_PEDIDOS_SIMULTANEOS_IP = 3
# Lo que un pedido espera, sin conexión tomada, a que se libere un lugar de su IP antes del 429: quienes comparten IP y
# la propia web (que deja en curso los pedidos que cancela al cambiar de semana) no chocan por una coincidencia.
ESPERA_POR_LUGAR_SEG = 3.0
MAX_PEDIDOS_EN_FILA_IP = 24


def fijar_tenant_para_logs(request: Request, tenant_id: uuid.UUID):
    """Marca el negocio resuelto en el pedido y devuelve el contexto de log (`tenant_id`) para el trabajo que sigue."""
    request.scope[CLAVE_TENANT_EN_SCOPE] = str(tenant_id)
    return contexto_log(tenant_id=str(tenant_id))


def pool_actual(request: Request) -> Any:
    """El pool de `web_reservas` de esta app."""
    pool = request.app.state.pool.pool
    if pool is None:
        raise RuntimeError("el pool de la base no está inicializado")
    return pool


def reloj_actual(request: Request) -> Callable[[], datetime]:
    """Devuelve la función que da el instante actual con zona horaria."""
    return request.app.state.reloj


def config_actual(request: Request) -> Any:
    """La configuración validada al arrancar."""
    return request.app.state.config


def turnstile_actual(request: Request) -> Any:
    """El verificador de Turnstile, con su cliente HTTP creado al arrancar."""
    return request.app.state.turnstile


def correo_actual(request: Request) -> Any:
    """El cliente de email (Resend), creado al arrancar."""
    return request.app.state.cliente_email


@dataclass
class _PedidoEnCurso:
    """El pedido HTTP que se está atendiendo, para contarle las conexiones que toma a su IP."""

    scope: dict
    admitido: bool = False  # ya consiguió lugar una vez: no vuelve a contar para el tope de la fila
    con_lugar: bool = False  # tiene un lugar ahora: una conexión dentro de otra no cuenta dos veces
    sin_rechazo: bool = False


_pedido: ContextVar[_PedidoEnCurso | None] = ContextVar("pedido_en_curso", default=None)


class MiddlewarePedidoEnCurso:
    """ASGI puro: deja el pedido a la vista de `abrir_negocio` y `abrir_sin_contexto`."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        marca = _pedido.set(_PedidoEnCurso(scope))
        try:
            await self.app(scope, receive, send)
        finally:
            _pedido.reset(marca)


@contextmanager
def sin_rechazar_por_el_lugar() -> Iterator[None]:
    """Para el trabajo que sigue a un efecto ya hecho (un email que salió): espera su lugar sin plazo ni 429."""
    pedido = _pedido.get()
    if pedido is None:
        yield
        return
    anterior, pedido.sin_rechazo = pedido.sin_rechazo, True
    try:
        yield
    finally:
        pedido.sin_rechazo = anterior


@asynccontextmanager
async def _lugar_de_la_ip() -> AsyncIterator[None]:
    """Un lugar de la IP mientras dura el bloque, que es lo que dura la conexión. Fuera de un pedido HTTP no hay tope.
    Sin lugar tras la espera, 429 `demasiados_intentos` con `Retry-After`."""
    pedido = _pedido.get()
    if pedido is None or pedido.con_lugar:
        yield
        return
    request = Request(pedido.scope)
    ip = ip_real(request, request.app.state.config.ip)
    simultaneos = request.app.state.pedidos_simultaneos
    lugar = simultaneos.lugar_en_fila(ip, sin_rechazo=pedido.sin_rechazo, sin_tope_de_fila=pedido.admitido)
    async with lugar as hay_lugar:
        if not hay_lugar:
            error = error_http(429, "demasiados_intentos", "Hay demasiados pedidos a la vez. Probá de nuevo.")
            error.headers = {"Retry-After": "1"}
            raise error
        pedido.admitido = pedido.con_lugar = True
        try:
            yield
        finally:
            pedido.con_lugar = False


@asynccontextmanager
async def abrir_sin_contexto(pool: Any) -> AsyncIterator[Any]:
    """Una conexión sin contexto de tenant: para resolver el slug con la función pública de la base y para las
    denuncias."""
    async with _lugar_de_la_ip(), pool.acquire() as conn:
        yield conn


@asynccontextmanager
async def abrir_negocio(pool: Any, tenant_id: uuid.UUID) -> AsyncIterator[Any]:
    """Transacción con `app.current_tenant_id` del negocio ya resuelto: la RLS limita todo a ese negocio."""
    async with _lugar_de_la_ip(), tenant_tx(pool, tenant_id) as conn:
        yield conn
