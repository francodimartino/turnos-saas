"""Los turnos futuros de quien ya no atiende, que el negocio todavía no resolvió (ARCHITECTURE.md §7.1). Sin FastAPI.

Acá está la única definición de "turno futuro vivo": la usan el traspaso de turnos, la lista de profesionales y Hoy.
Solo los ve quien además puede pasarlos (ver y gestionar turnos).
"""

import uuid
from typing import Any

from platform_auth import Permiso, listar_permisos_vivos

# Un turno `b` que todavía no empezó y sigue en pie (un pendiente vencido ya no es un turno).
SQL_TURNO_VIVO = """
  b.status in ('pending', 'confirmed')
  and lower(b.time_range) > now() and not (b.status = 'pending' and b.pending_expires_at <= now())
"""
# Por persona inactiva con turnos vivos, la del turno más próximo primero.
SQL_SIN_RESOLVER = (
    """
select p.id, p.name, count(*) as cantidad, min(lower(b.time_range)) as primero_at
from public.bookings b
join public.professionals p on p.tenant_id = $1 and p.id = b.professional_id
where b.tenant_id = $1 and not p.is_active and """  # noqa: S608 - solo se unen constantes
    + SQL_TURNO_VIVO
    + """
group by p.id, p.name
order by min(lower(b.time_range)), p.name, p.id
"""
)


async def puede_resolver(conn: Any, sesion: Any) -> bool:
    """Si la sesión puede ver y gestionar turnos (el owner vivo siempre)."""
    return {Permiso.VER_TURNOS, Permiso.APROBAR_TURNOS} <= set(await listar_permisos_vivos(conn, sesion))


async def sin_resolver(conn: Any, tenant_id: uuid.UUID) -> list[Any]:
    return await conn.fetch(SQL_SIN_RESOLVER, tenant_id)
