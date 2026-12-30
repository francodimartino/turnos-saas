"""Entrada a un negocio y contexto de la sesión en él. Sin HTTP: lo usa `rutas_auth`."""

import dataclasses
import uuid
from types import SimpleNamespace
from typing import Any

from platform_audit import registrar
from platform_auth import IdentidadDashboard, listar_permisos_vivos

AUDIT_NEGOCIO_SELECCIONADO = "auth_negocio_seleccionado"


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
