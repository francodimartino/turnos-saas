"""Mensajes de WhatsApp que el negocio manda a mano (ARCHITECTURE.md §7.1).

Todas exigen `approve_bookings` y además `view_bookings`, el permiso con el que se leen las fichas de clientes, porque
devuelven o usan nombre, teléfono y turno (§2.4; el owner vivo siempre los tiene). Sin alguno: 403, sin datos, sin
emitir enlaces y sin gastar cupo.

  POST /mensajes/borradores/recordatorio   texto, teléfono y enlace privado de un turno confirmado
  POST /mensajes/borradores/cambio         lo mismo para avisar cómo quedó un turno
  POST /mensajes/borradores/recuperacion   el mensaje a una persona que hace tiempo que no viene
  POST /mensajes/borradores/hueco          crea un aviso por cada persona de la lista de espera a la que le sirve
  POST /mensajes/envios                    "lo mandé": el único que registra un envío (exige `Idempotency-Key`)

Los borradores son `POST` porque emiten enlaces y quedan en la auditoría; ninguno registra un envío. Este módulo solo
traduce HTTP: las reglas y el SQL están en `mensajes` y los textos en `textos_mensajes`, que no conocen FastAPI.
"""

import math
from collections.abc import Awaitable
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from platform_auth import Permiso
from turnos_http import error_http
from turnos_negocio import ZONA_HORARIA

from dashboard_backend import eventos, idempotencia, mensajes
from dashboard_backend.dependencias import Transaccion, con_transaccion, transaccion_con_permiso
from dashboard_backend.errores_db import traducir_errores_db
from dashboard_backend.esquemas_mensajes import (
    BorradorDeHueco,
    BorradorDeRecuperacion,
    BorradorDeTurno,
    EnvioCuerpo,
)
from dashboard_backend.idempotencia_http import ClaveIdempotencia
from dashboard_backend.idempotencia_http import ejecutar as ejecutar_idempotente
from dashboard_backend.respuestas_mensajes import BorradoresDeHuecoOut, BorradorOut, EnvioOut

router = APIRouter(prefix="/mensajes", tags=["mensajes"])

Gestionar = Annotated[Transaccion, con_transaccion(transaccion_con_permiso(Permiso.APROBAR_TURNOS, Permiso.VER_TURNOS))]


def _contexto(request: Request, tx: Gestionar) -> mensajes.Contexto:
    estado = request.app.state
    return mensajes.Contexto(
        tx.conn,
        tx.sesion.tenant_id,
        estado.config.web_origin,
        estado.tope_mensajes,
        datetime.now(ZONA_HORARIA),
    )


Contexto = Annotated[mensajes.Contexto, Depends(_contexto, scope="function")]


async def _responder(accion: Awaitable[Any]) -> Any:
    try:
        with traducir_errores_db():
            return await accion
    except mensajes.DemasiadosMensajes as e:
        error = error_http(e.estado, e.codigo, e.texto)
        error.headers = {"Retry-After": str(math.ceil(e.espera_seg))}
        raise error from None
    except mensajes.ErrorMensaje as e:
        raise error_http(e.estado, e.codigo, e.texto) from None


def _contar_lecturas(tx: Transaccion, borradores: list[dict[str, Any]]) -> None:
    eventos.lectura_clientes(tx.sesion, [b["end_customer_id"] for b in borradores])


@router.post("/borradores/recordatorio", response_model=BorradorOut)
async def borrador_recordatorio(cuerpo: BorradorDeTurno, tx: Gestionar, c: Contexto) -> Any:
    borrador = await _responder(mensajes.borrador_de_turno(c, mensajes.TIPO_RECORDATORIO, cuerpo.booking_id))
    _contar_lecturas(tx, [borrador])
    return borrador


@router.post("/borradores/cambio", response_model=BorradorOut)
async def borrador_cambio(cuerpo: BorradorDeTurno, tx: Gestionar, c: Contexto) -> Any:
    borrador = await _responder(mensajes.borrador_de_turno(c, mensajes.TIPO_CAMBIO, cuerpo.booking_id))
    _contar_lecturas(tx, [borrador])
    return borrador


@router.post("/borradores/recuperacion", response_model=BorradorOut)
async def borrador_recuperacion(cuerpo: BorradorDeRecuperacion, tx: Gestionar, c: Contexto) -> Any:
    borrador = await _responder(mensajes.borrador_de_recuperacion(c, cuerpo.end_customer_id))
    _contar_lecturas(tx, [borrador])
    return borrador


@router.post("/borradores/hueco", response_model=BorradoresDeHuecoOut)
async def borradores_hueco(cuerpo: BorradorDeHueco, tx: Gestionar, c: Contexto) -> Any:
    resultado = await _responder(
        mensajes.borradores_de_hueco(c, cuerpo.professional_id, cuerpo.start_at, cuerpo.end_at)
    )
    _contar_lecturas(tx, [*resultado["borradores"], *resultado["sin_telefono"]])
    return resultado


@router.post("/envios", status_code=201, response_model=EnvioOut)
async def confirmar_envio(request: Request, cuerpo: EnvioCuerpo, tx: Gestionar, clave: ClaveIdempotencia) -> Any:
    if clave is None:
        raise error_http(422, "clave_idempotencia_requerida", "Falta la clave de idempotencia (Idempotency-Key).")
    referencia = mensajes.Referencia(cuerpo.booking_id, cuerpo.aviso_hueco_id, cuerpo.end_customer_id)
    tope = request.app.state.tope_mensajes

    def registrar_envio() -> Awaitable[Any]:
        return mensajes.confirmar_envio(
            tx.conn, tx.sesion.tenant_id, cuerpo.tipo, referencia, lambda: tope.envio(tx.sesion.tenant_id)
        )

    return await _responder(
        ejecutar_idempotente(
            tx,
            clave,
            idempotencia.OPERACION_ENVIO,
            cuerpo.model_dump(mode="json"),
            registrar_envio,
            modelo=EnvioOut,
            estado_http=201,
        )
    )
