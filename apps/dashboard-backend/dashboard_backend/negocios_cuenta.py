"""Aceptar una invitación, entrar a un negocio y el contexto de la sesión en él. Sin HTTP: lo usa `rutas_auth`."""

import dataclasses
import uuid
from types import SimpleNamespace
from typing import Any

from platform_audit import registrar
from platform_auth import IdentidadDashboard, aceptar_pertenencia, listar_permisos_vivos
from platform_tenancy import actor_tx, fijar_tenant

AUDIT_NEGOCIO_SELECCIONADO = "auth_negocio_seleccionado"
AUDIT_INVITACION_ACEPTADA = "staff_invitation_accepted"


async def aceptar_invitacion(pool: Any, user_id: uuid.UUID, tenant_user_id: uuid.UUID) -> tuple[uuid.UUID, bool] | None:
    """La cuenta acepta su invitación y queda auditado en ese negocio, en la misma transacción. Devuelve `(negocio, si
    ya era parte)`, o `None` si no hay una pertenencia de la cuenta que aceptar. Repetirlo no vuelve a auditar."""
    async with actor_tx(pool, user_id) as conn:
        aceptada = await aceptar_pertenencia(conn, tenant_user_id)
        if aceptada is None:
            return None
        negocio, ahora = aceptada
        if ahora:
            await fijar_tenant(conn, negocio, user_id)
            await registrar(conn, AUDIT_INVITACION_ACEPTADA, "tenant_user", tenant_user_id)
    return negocio, not ahora


def pedir_negocio(identidad: IdentidadDashboard, tenant_id: uuid.UUID) -> IdentidadDashboard:
    """La misma cuenta, pidiendo `tenant_id` en vez de lo que declare el header. Sigue sin estar validado."""
    return dataclasses.replace(identidad, negocio_pedido=tenant_id, estado_pedido=SimpleNamespace())


async def contexto_del_negocio(conn: Any, sesion: Any) -> dict[str, Any]:
    """El negocio activo y los permisos vivos en él (nunca del JWT: el frontend filtra la navegación con ellos)."""
    return {
        "tenant_id": str(sesion.tenant_id),
        "is_owner": sesion.is_owner,
        "permisos": await listar_permisos_vivos(conn, sesion),
    }


async def registrar_entrada(conn: Any, sesion: Any) -> None:
    """Deja en el `audit_log` del negocio de la transacción que esta cuenta entró a él."""
    await registrar(conn, AUDIT_NEGOCIO_SELECCIONADO, "auth", sesion.user_id)
