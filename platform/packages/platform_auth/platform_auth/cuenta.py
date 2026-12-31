"""Lo que es de la CUENTA y no de un negocio: la lista de sus negocios y sus invitaciones sin aceptar.

La RLS no deja ver filas de otros negocios: las dos lecturas pasan por funciones SECURITY DEFINER que filtran por la
cuenta fijada en la transacción (`actor_tx`), nunca por un parámetro. `pool` es el de `dashboard_service`.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from platform_tenancy import actor_tx

_SQL_NEGOCIOS = "select tenant_id, nombre, is_owner from public.listar_negocios_de_cuenta()"
# Las que la cuenta del actor puede aceptar. La función repite las condiciones de `aceptar_pertenencia` (del actor,
# pertenencia activa y negocio activo): si cambian en una, cambian en la otra.
_SQL_INVITACIONES = "select tenant_user_id, nombre from public.listar_invitaciones_de_cuenta()"
_SQL_ACEPTAR = "select tenant_id, aceptada_ahora from public.aceptar_pertenencia($1)"


@dataclass(frozen=True)
class NegocioDeCuenta:
    id: uuid.UUID
    nombre: str
    is_owner: bool


@dataclass(frozen=True)
class InvitacionDeCuenta:
    id: uuid.UUID  # el `tenant_user` a aceptar
    nombre: str  # el negocio


async def listar_negocios(pool: Any, user_id: uuid.UUID) -> list[NegocioDeCuenta]:
    """Los negocios vigentes (pertenencia aceptada y activa, negocio activo) de la cuenta."""
    async with actor_tx(pool, user_id) as conn:
        filas = await conn.fetch(_SQL_NEGOCIOS)
    return [NegocioDeCuenta(f["tenant_id"], f["nombre"], f["is_owner"] is True) for f in filas]


async def aceptar_pertenencia(conn: Any, tenant_user_id: uuid.UUID) -> tuple[uuid.UUID, bool] | None:
    """Acepta una pertenencia de la cuenta fijada en la transacción: `(negocio, si la aceptó ahora)`.

    `None` si no corresponde: una ajena no se distingue de una inexistente, desactivada o de un negocio no activo.
    """
    fila = await conn.fetchrow(_SQL_ACEPTAR, tenant_user_id)
    return None if fila is None else (fila["tenant_id"], fila["aceptada_ahora"] is True)


async def listar_invitaciones(pool: Any, user_id: uuid.UUID) -> list[InvitacionDeCuenta]:
    """Las invitaciones que la cuenta puede aceptar y todavía no aceptó (pertenencia activa, negocio activo)."""
    async with actor_tx(pool, user_id) as conn:
        filas = await conn.fetch(_SQL_INVITACIONES)
    return [InvitacionDeCuenta(f["tenant_user_id"], f["nombre"]) for f in filas]
