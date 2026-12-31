"""Agenda del día (ARCHITECTURE.md §7.1).

Permisos (§2.4; el owner vivo siempre los tiene):

  GET /agenda?dia=AAAA-MM-DD      `view_bookings`

El día es el del calendario de la zona del negocio y se acepta entre `PRIMER_DIA` y `ULTIMO_DIA`. Este módulo solo
traduce HTTP: las reglas y el SQL están en `agenda`, que no conoce FastAPI.
"""

from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query
from platform_auth import Permiso
from turnos_negocio import ZONA_HORARIA

from dashboard_backend import agenda
from dashboard_backend.dependencias import Transaccion, con_transaccion, transaccion_con_permiso
from dashboard_backend.rango_de_fechas import PRIMER_DIA, ULTIMO_DIA
from dashboard_backend.respuestas_agenda import AgendaOut

router = APIRouter(tags=["agenda"])

Ver = Annotated[Transaccion, con_transaccion(transaccion_con_permiso(Permiso.VER_TURNOS))]
Dia = Annotated[date, Query(ge=PRIMER_DIA, le=ULTIMO_DIA)]


@router.get("/agenda", response_model=AgendaOut)
async def ver_agenda(tx: Ver, dia: Dia) -> Any:
    return await agenda.ver_agenda(tx.conn, tx.sesion.tenant_id, dia, datetime.now(ZONA_HORARIA))
