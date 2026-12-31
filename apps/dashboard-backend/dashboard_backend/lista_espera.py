"""La lista de espera vista desde el panel (ARCHITECTURE.md §2.12, §7.1): listar y dar de baja pedidos, sin FastAPI.

Los pedidos los crea la persona desde la web de reservas. El negocio los ve (solo los activos) y los puede dar de baja:
es pasarlos a `cancelado` (el rol no tiene `delete`), con lo que sus enlaces de hueco dejan de servir. La auditoría
lleva solo el id del pedido.
"""

import uuid
from datetime import date
from typing import Any

from platform_audit import registrar

AUDIT_PEDIDO_DADO_DE_BAJA = "waitlist_entry_cancelled"

# $2 es el día pedido (nulo: de `$3`, hoy, en adelante).
SQL_LISTAR = """
select l.id, l.end_customer_id, ec.name as customer_name, ec.phone as customer_phone,
       l.service_id, s.name as service_name, l.professional_id, p.name as professional_name,
       l.dia, l.franja, l.created_at
from public.lista_espera l
join public.end_customers ec on ec.id = l.end_customer_id and ec.tenant_id = $1 and ec.deleted_at is null
join public.services s on s.id = l.service_id and s.tenant_id = $1
left join public.professionals p on p.id = l.professional_id and p.tenant_id = $1
where l.tenant_id = $1 and l.estado = 'activo'
  and case when $2::date is null then l.dia >= $3::date else l.dia = $2::date end
order by l.dia, l.created_at, l.id
limit $4 offset $5
"""

SQL_DAR_DE_BAJA = """
update public.lista_espera set estado = 'cancelado'
where tenant_id = $1 and id = $2 and estado = 'activo'
returning id
"""

SQL_EXISTE = "select id from public.lista_espera where tenant_id = $1 and id = $2"


class ErrorPedidoInexistente(Exception):
    """El pedido no existe (o es de otro negocio)."""


class ErrorPedidoCerrado(Exception):
    """El pedido ya se cumplió o ya se dio de baja."""


async def listar(
    conn: Any, tenant_id: uuid.UUID, dia: date | None, hoy: date, limite: int, offset: int
) -> list[dict[str, Any]]:
    return [dict(f) for f in await conn.fetch(SQL_LISTAR, tenant_id, dia, hoy, limite, offset)]


async def dar_de_baja(conn: Any, tenant_id: uuid.UUID, pedido_id: uuid.UUID) -> None:
    if await conn.fetchrow(SQL_DAR_DE_BAJA, tenant_id, pedido_id) is None:
        if await conn.fetchrow(SQL_EXISTE, tenant_id, pedido_id) is None:
            raise ErrorPedidoInexistente
        raise ErrorPedidoCerrado
    await registrar(conn, AUDIT_PEDIDO_DADO_DE_BAJA, "lista_espera", pedido_id, {})
