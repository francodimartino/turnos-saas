"""En qué negocios se escribe el audit de un evento de autenticación (§3.1.5). Sin HTTP: lo usa `rutas_auth`.

Los cambios de la CUENTA (contraseña, recuperación y email) van al `audit_log` de cada negocio activo de la cuenta; el
resto, a un solo negocio: el elegido. Cada fila se ve igual que la de una cuenta con un único negocio: nada en ella
dice que haya otros."""

import logging
import uuid
from typing import Any

from platform_audit import registrar
from platform_auth import SQL_NEGOCIOS_DE_LA_CUENTA
from platform_tenancy import actor_tx, fijar_tenant, tenant_tx

_log = logging.getLogger("dashboard_backend.auth")

AUDIT_CONTRASENA_CAMBIADA = "auth_password_changed"
AUDIT_CONTRASENA_RECUPERADA = "auth_password_recovered"
AUDIT_EMAIL_CAMBIADO = "auth_email_changed"
# El pedido no cambia la cuenta: su fila queda solo en el negocio que guarda la solicitud (`cambio_email`).
AUDIT_EMAIL_CAMBIO_PEDIDO = "auth_email_change_requested"
ACCIONES_DE_CUENTA = frozenset({AUDIT_CONTRASENA_CAMBIADA, AUDIT_CONTRASENA_RECUPERADA, AUDIT_EMAIL_CAMBIADO})


async def auditar_autenticacion(
    obtener_pool: Any, quien: Any, accion: str, metadata: dict[str, Any] | None = None
) -> None:
    """Escribe el audit de autenticación de `quien`. Nunca rompe el flujo.

    Un cambio de la cuenta (`ACCIONES_DE_CUENTA`) va a cada negocio activo de ella. El resto, a una sola fila en el
    negocio elegido. `quien` es una sesión (tiene `tenant_id`) o solo la cuenta. En ese caso el negocio elegido es el
    que declara el pedido (`negocio_pedido`) si la cuenta pertenece a él, o su único negocio; si no hay ninguno no se
    escribe nada: el hecho queda solo como evento de seguridad sin negocio."""
    tenant_id: uuid.UUID | None = getattr(quien, "tenant_id", None)
    if tenant_id is None and not getattr(quien, "tiene_negocio", False):
        return
    if accion in ACCIONES_DE_CUENTA:
        await _auditar_en_cada_negocio(obtener_pool, quien.user_id, tenant_id, accion, metadata)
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


def _anotar_falla(accion: str, error: Exception) -> None:
    _log.error("audit_auth_fallo", extra={"codigo_error": accion, "error_tipo": type(error).__name__})


async def _auditar_en_cada_negocio(
    obtener_pool: Any,
    user_id: uuid.UUID,
    de_la_sesion: uuid.UUID | None,
    accion: str,
    metadata: dict[str, Any] | None,
) -> None:
    """Una fila por negocio activo de la cuenta, cada una en su transacción: si una falla, las demás quedan. El de la
    sesión, si hay una, va siempre, aunque no se puedan listar los demás."""
    negocios = set() if de_la_sesion is None else {de_la_sesion}
    try:
        pool = obtener_pool()
        async with actor_tx(pool, user_id) as conn:
            negocios.update(fila["tenant_id"] for fila in await conn.fetch(SQL_NEGOCIOS_DE_LA_CUENTA))
    except Exception as e:  # noqa: BLE001 - el audit es de mejor esfuerzo; el detalle puede nombrar datos
        _anotar_falla(accion, e)
    for negocio in sorted(negocios):
        try:
            async with tenant_tx(obtener_pool(), negocio, user_id) as conn:
                await registrar(conn, accion, "auth", user_id, metadata)
        except Exception as e:  # noqa: BLE001 - ídem
            _anotar_falla(accion, e)
