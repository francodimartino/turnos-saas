"""Lo que es de la CUENTA y no de un negocio: la lista de sus negocios y sus invitaciones sin aceptar.

La RLS no deja ver filas de otros negocios: las dos lecturas pasan por funciones SECURITY DEFINER que filtran por la
cuenta fijada en la transacción (`actor_tx`), nunca por un parámetro. `pool` es el de `dashboard_service`.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from platform_tenancy import actor_tx

_SQL_NEGOCIOS = "select tenant_id, nombre, is_owner from public.listar_negocios_de_cuenta()"
# La única función que sabe qué invitación puede aceptar una cuenta es la que la acepta.
_SQL_ACEPTAR = "select tenant_id, aceptada_ahora from public.aceptar_pertenencia($1)"


@dataclass(frozen=True)
class NegocioDeCuenta:
    id: uuid.UUID
    nombre: str
    is_owner: bool


class _Revertir(Exception):
    def __init__(self, pendiente: bool):
        super().__init__()
        self.pendiente = pendiente


async def listar_negocios(pool: Any, user_id: uuid.UUID) -> list[NegocioDeCuenta]:
    """Los negocios vigentes (pertenencia aceptada y activa, negocio activo) de la cuenta."""
    async with actor_tx(pool, user_id) as conn:
        filas = await conn.fetch(_SQL_NEGOCIOS)
    return [NegocioDeCuenta(f["tenant_id"], f["nombre"], f["is_owner"] is True) for f in filas]


async def invitacion_pendiente(pool: Any, user_id: uuid.UUID, tenant_user_id: uuid.UUID) -> bool:
    """¿La cuenta puede aceptar esta invitación y todavía no lo hizo? No la acepta: la transacción se revierte.

    Una invitación de otra cuenta, inexistente, ya aceptada, desactivada o de un negocio suspendido da False.
    """
    try:
        async with actor_tx(pool, user_id) as conn:
            fila = await conn.fetchrow(_SQL_ACEPTAR, tenant_user_id)
            raise _Revertir(fila is not None and fila["aceptada_ahora"] is True)
    except _Revertir as resultado:
        return resultado.pendiente
