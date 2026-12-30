"""En qué negocio se escribe el audit de un evento de autenticación (§3.1.5). Sin HTTP: lo usa `rutas_auth`."""

import logging
import uuid
from typing import Any

from platform_audit import registrar
from platform_auth import SQL_NEGOCIOS_DE_LA_CUENTA
from platform_tenancy import actor_tx, fijar_tenant, tenant_tx

_log = logging.getLogger("dashboard_backend.auth")


async def auditar_autenticacion(
    obtener_pool: Any, quien: Any, accion: str, metadata: dict[str, Any] | None = None
) -> None:
    """Escribe una fila de audit de autenticación en el negocio elegido de `quien`. Nunca rompe el flujo.

    `quien` es una sesión (tiene `tenant_id`) o solo la cuenta. En ese caso el negocio elegido es el que declara el
    pedido (`negocio_pedido`) si la cuenta pertenece a él, o su único negocio; si no hay ninguno no se escribe nada:
    el hecho queda solo como evento de seguridad sin negocio."""
    tenant_id: uuid.UUID | None = getattr(quien, "tenant_id", None)
    if tenant_id is None and not getattr(quien, "tiene_negocio", False):
        return
    try:
        pool = obtener_pool()
        abrir = actor_tx(pool, quien.user_id) if tenant_id is None else tenant_tx(pool, tenant_id, quien.user_id)
        async with abrir as conn:
            if tenant_id is None:
                propios = [fila["tenant_id"] for fila in await conn.fetch(SQL_NEGOCIOS_DE_LA_CUENTA)]
                pedido = getattr(quien, "negocio_pedido", None)
                if pedido in propios:
                    elegido = pedido
                elif len(propios) == 1:
                    elegido = propios[0]
                else:
                    return
                await fijar_tenant(conn, elegido, quien.user_id)
            await registrar(conn, accion, "auth", quien.user_id, metadata)
    except Exception as e:  # noqa: BLE001 - el audit es de mejor esfuerzo; el detalle puede nombrar datos
        _log.error("audit_auth_fallo", extra={"codigo_error": accion, "error_tipo": type(e).__name__})
