"""Lista de espera desde el panel (ARCHITECTURE.md §2.12, §7.1).

Permisos (§2.4; el owner vivo siempre los tiene):

  GET    /lista-espera[?dia=&limite=&offset=]   `view_bookings`     (con nombre y teléfono; cada ficha entregada
                                                                    cuenta para la alerta de lectura masiva)
  DELETE /lista-espera/{pedido_id}              `approve_bookings`  (da de baja el pedido)

Sin `dia` se listan los pedidos activos desde hoy (zona del negocio). Un pedido de otro negocio es indistinguible de
uno inexistente (404 `pedido_no_encontrado`); uno ya cumplido o dado de baja, 409 `pedido_cerrado`. Este módulo solo
traduce HTTP: las reglas y el SQL están en `lista_espera`, que no conoce FastAPI.
"""

import uuid
from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response
from platform_auth import Permiso
from turnos_http import error_http
from turnos_negocio import ZONA_HORARIA

from dashboard_backend import eventos, lista_espera
from dashboard_backend.dependencias import Transaccion, con_transaccion, transaccion_con_permiso
from dashboard_backend.errores_db import traducir_errores_db
from dashboard_backend.rango_de_fechas import PRIMER_DIA, ULTIMO_DIA
from dashboard_backend.respuestas_lista_espera import ListaEsperaOut

router = APIRouter(prefix="/lista-espera", tags=["lista de espera"])

Ver = Annotated[Transaccion, con_transaccion(transaccion_con_permiso(Permiso.VER_TURNOS))]
Gestionar = Annotated[Transaccion, con_transaccion(transaccion_con_permiso(Permiso.APROBAR_TURNOS))]


@router.get("", response_model=ListaEsperaOut)
async def listar(
    tx: Ver,
    dia: Annotated[date | None, Query(ge=PRIMER_DIA, le=ULTIMO_DIA)] = None,
    limite: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0,
) -> Any:
    hoy = datetime.now(ZONA_HORARIA).date()
    pedidos = await lista_espera.listar(tx.conn, tx.sesion.tenant_id, dia, hoy, limite, offset)
    eventos.lectura_clientes(tx.sesion, [p["end_customer_id"] for p in pedidos])
    return {"pedidos": pedidos, "limite": limite, "offset": offset}


@router.delete("/{pedido_id}", status_code=204, response_class=Response)
async def dar_de_baja(pedido_id: uuid.UUID, tx: Gestionar) -> None:
    try:
        with traducir_errores_db():
            await lista_espera.dar_de_baja(tx.conn, tx.sesion.tenant_id, pedido_id)
    except lista_espera.ErrorPedidoInexistente:
        raise error_http(404, "pedido_no_encontrado", "Pedido no encontrado") from None
    except lista_espera.ErrorPedidoCerrado:
        raise error_http(409, "pedido_cerrado", "El pedido ya estaba cerrado") from None
