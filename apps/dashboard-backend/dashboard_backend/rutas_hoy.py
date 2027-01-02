"""La pantalla Hoy (ARCHITECTURE.md §7.1).

Permisos (§2.4; el owner vivo siempre los tiene):

  GET /hoy      `view_bookings`; la tarea `sin_atencion` además pide `approve_bookings`

Este módulo solo traduce HTTP: las reglas y el SQL están en `hoy` y `hoy_reglas`, que no conocen FastAPI.
"""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter
from platform_auth import Permiso
from turnos_negocio import ZONA_HORARIA

from dashboard_backend import hoy, turnos_sin_resolver
from dashboard_backend.dependencias import Transaccion, con_transaccion, transaccion_con_permiso
from dashboard_backend.respuestas_hoy import HoyOut

router = APIRouter(tags=["hoy"])

Ver = Annotated[Transaccion, con_transaccion(transaccion_con_permiso(Permiso.VER_TURNOS))]


@router.get("/hoy", response_model=HoyOut)
async def ver_hoy(tx: Ver) -> Any:
    puede = await turnos_sin_resolver.puede_resolver(tx.conn, tx.sesion)
    return await hoy.ver_hoy(tx.conn, tx.sesion.tenant_id, datetime.now(ZONA_HORARIA), resuelve_turnos=puede)
