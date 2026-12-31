"""Dependencias de FastAPI de la web pública (ARCHITECTURE.md §3.1.3, §5.4.3).

Los routers de módulo resuelven en cada request lo que `crear_app` dejó en `app.state`: el pool de `web_reservas`, el
reloj, la configuración y los clientes de Turnstile y del email. Una prueba puede reemplazar `app.state` o cada
función en `app.dependency_overrides`.

El tenant de una transacción sale siempre de resolver el slug con la base, nunca del body, el query ni los headers.
"""

import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime
from typing import Any

from fastapi import Depends, Request
from platform_tenancy import tenant_tx
from turnos_http import error_http
from turnos_observabilidad import contexto_log
from turnos_proteccion_login import ip_real

# Donde la ruta deja el negocio ya resuelto para que el log de la petición lo lleve como `tenant_id`.
CLAVE_TENANT_EN_SCOPE = "tenant_id_del_negocio"
# Pedidos en curso a la vez desde una IP en lo que pasa por `ocupando_lugar_de_la_ip`, todo junto. Menor que el pool
# de la web (5): un solo origen no deja sin conexiones a los demás.
MAX_PEDIDOS_SIMULTANEOS_IP = 3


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


@contextmanager
def ocupando_lugar_de_la_ip(request: Request) -> Iterator[None]:
    """Ocupa un lugar de la IP mientras dura el bloque, que se abre antes de tomar la conexión que va a hacer fila en un
    candado. Sin lugar, 429 `demasiados_intentos` con `Retry-After`."""
    with request.app.state.pedidos_simultaneos.lugar(ip_real(request, request.app.state.config.ip)) as hay_lugar:
        if not hay_lugar:
            error = error_http(429, "demasiados_intentos", "Hay demasiados pedidos a la vez. Probá de nuevo.")
            error.headers = {"Retry-After": "1"}
            raise error
        yield


async def lugar_por_ip(request: Request) -> AsyncIterator[None]:
    """Dependencia de las rutas sin sesión con enlace y de las que canjean un código: el lugar dura todo el pedido."""
    with ocupando_lugar_de_la_ip(request):
        yield


CON_LUGAR_POR_IP = [Depends(lugar_por_ip)]  # para `dependencies=` de las rutas


@asynccontextmanager
async def abrir_sin_contexto(pool: Any) -> AsyncIterator[Any]:
    """Una conexión sin contexto de tenant: solo para resolver el slug con la función pública de la base."""
    async with pool.acquire() as conn:
        yield conn


def abrir_negocio(pool: Any, tenant_id: uuid.UUID) -> Any:
    """Transacción con `app.current_tenant_id` del negocio ya resuelto: la RLS limita todo a ese negocio."""
    return tenant_tx(pool, tenant_id)
