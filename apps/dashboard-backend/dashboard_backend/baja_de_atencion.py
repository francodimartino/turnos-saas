"""Al dar de baja una cuenta: desactivar además su perfil de profesional (la persona deja de atender).

Corre en la transacción de la baja, con el permiso `manage_staff`, el mismo de desactivar desde Profesionales. Sus
turnos no se tocan: se siguen viendo y gestionando, y se pueden pasar a otra persona.
"""

import uuid
from typing import Any

from platform_audit import registrar

SQL_DESACTIVAR_PERFIL = (
    "update public.professionals set is_active = false "
    "where tenant_id = $1 and tenant_user_id = $2 and is_active returning id"
)


async def dejar_de_atender(conn: Any, tenant_id: uuid.UUID, staff_id: uuid.UUID) -> None:
    for fila in await conn.fetch(SQL_DESACTIVAR_PERFIL, tenant_id, staff_id):
        await registrar(conn, "professional_deactivated", "professionals", fila["id"], {"campos": ["is_active"]})
