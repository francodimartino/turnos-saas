"""Endpoints para pasar a otra persona los turnos futuros de un profesional. Exigen ver y gestionar turnos.

  GET  /profesionales/{id}/turnos-futuros        los turnos futuros vivos, cuántos son y quién puede tomar cada uno
  POST /profesionales/{id}/turnos-futuros/pasar  pasa hasta `TOPE_POR_PEDIDO` turnos, cada uno a la persona elegida

El POST acepta `Idempotency-Key`. Las reglas están en `reasignacion`; acá solo se traduce HTTP.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from turnos_http import error_http
from turnos_http.fechas import Instante

from dashboard_backend import idempotencia
from dashboard_backend import reasignacion as r
from dashboard_backend.avisos_turnos import abrir_tx
from dashboard_backend.dependencias import Transaccion, dependencias_de
from dashboard_backend.gestion_turnos import PERMISO_GESTIONAR, PERMISO_VER
from dashboard_backend.idempotencia_http import ClaveIdempotencia, respuesta_repetida
from dashboard_backend.rutas_turnos import Fabrica, Identidad, Opciones, Pool, _transaccional

router = APIRouter()


class Asignacion(BaseModel):
    model_config = ConfigDict(extra="ignore")
    turno_id: uuid.UUID
    profesional_id: uuid.UUID


class PasarTurnos(BaseModel):
    model_config = ConfigDict(extra="ignore")
    asignaciones: list[Asignacion] = Field(min_length=1, max_length=r.TOPE_POR_PEDIDO)


class PersonaOut(BaseModel):
    id: uuid.UUID
    name: str


class TurnoFuturoOut(BaseModel):
    id: uuid.UUID
    start_at: Instante
    end_at: Instante
    status: str
    service_id: uuid.UUID
    service_name: str
    customer_name: str | None
    cambio_pendiente: bool
    pueden_tomarlo: list[PersonaOut]


class TurnosFuturosOut(BaseModel):
    total: int
    tope: int
    turnos: list[TurnoFuturoOut]


class EstadoCalendarioOut(BaseModel):
    estado: str


class PasadoOut(BaseModel):
    turno_id: uuid.UUID
    profesional_id: uuid.UUID
    profesional_name: str
    calendario: EstadoCalendarioOut
    calendario_anterior: str | None
    aviso: str


class NoPasadoOut(BaseModel):
    turno_id: uuid.UUID
    motivo: str


class PasarOut(BaseModel):
    pasados: list[PasadoOut]
    no_pasados: list[NoPasadoOut]
    restantes: int
    tope: int


def _no_encontrado() -> Exception:
    return error_http(404, "profesional_no_encontrado", "No encontramos esa persona.")


@router.get("/profesionales/{profesional_id}/turnos-futuros", response_model=TurnosFuturosOut)
async def turnos_futuros(
    request: Request,
    profesional_id: uuid.UUID,
    identidad: Identidad,
    limite: Annotated[int, Query(ge=1, le=r.TOPE_POR_PEDIDO)] = r.TOPE_POR_PEDIDO,
    desde: Annotated[int, Query(ge=0, le=100_000)] = 0,
    turno_id: Annotated[list[uuid.UUID] | None, Query(max_length=r.TOPE_POR_PEDIDO)] = None,
):
    async def leer(tx: Transaccion) -> Any:
        try:
            return await r.listar(
                tx.conn, tx.sesion.tenant_id, profesional_id, limite=limite, desde=desde, turno_ids=turno_id
            )
        except r.ProfesionalNoEncontrado:
            raise _no_encontrado() from None

    deps = dependencias_de(request)
    _, pagina = await _transaccional(
        lambda: deps.abrir_con_permiso(identidad, PERMISO_VER, PERMISO_GESTIONAR), leer, repetir=False
    )
    return pagina


@router.post("/profesionales/{profesional_id}/turnos-futuros/pasar", response_model=PasarOut)
async def pasar(
    request: Request,
    profesional_id: uuid.UUID,
    datos: PasarTurnos,
    identidad: Identidad,
    tareas: BackgroundTasks,
    pool: Pool,
    opciones: Opciones,
    fabrica: Fabrica,
    clave: ClaveIdempotencia,
):
    asignaciones = [(a.turno_id, a.profesional_id) for a in datos.asignaciones]
    if len({t for t, _ in asignaciones}) != len(asignaciones):
        raise error_http(422, "turno_repetido", "Cada turno puede ir una sola vez en el pedido.")
    tomas: list[Any] = []

    async def operar(tx: Transaccion) -> Any:
        tomas.clear()  # un reintento de la transacción (deadlock) vuelve a tomar la clave
        if clave is not None:
            pedido = {"profesional": str(profesional_id), **datos.model_dump(mode="json")}
            operacion = idempotencia.OPERACION_REASIGNACION
            toma = await idempotencia.reclamar(
                tx.conn,
                tx.sesion,
                clave,
                operacion,
                idempotencia.huella_del_pedido(clave, operacion, pedido),
                reconstruir=_tal_cual,  # si el proceso murió tras el COMMIT, lo guardado es lo que pasó
            )
            if isinstance(toma, idempotencia.RespuestaGuardada):
                return toma
            tomas.append(toma)
        try:
            pasados, no_pasados, restantes = await r.pasar(tx.conn, tx.sesion, profesional_id, asignaciones)
        except r.ProfesionalNoEncontrado:
            raise _no_encontrado() from None
        cuerpo = {"no_pasados": no_pasados, "restantes": restantes, "tope": r.TOPE_POR_PEDIDO}
        if clave is not None:
            provisional = [_sin_calendario(p) for p in pasados]
            await idempotencia.guardar_provisional(
                tx.conn, tx.sesion, clave, tomas[0], _json({**cuerpo, "pasados": provisional})
            )
        return pasados, cuerpo

    deps = dependencias_de(request)
    sesion, resultado = await _transaccional(
        lambda: deps.abrir_con_permiso(identidad, PERMISO_VER, PERMISO_GESTIONAR), operar, repetir=True
    )
    if isinstance(resultado, idempotencia.RespuestaGuardada):
        return respuesta_repetida(idempotencia.RespuestaGuardada(200, resultado.cuerpo))
    pasados, cuerpo = resultado
    hechos = await r.cerrar_pasados(pool, sesion, tareas, opciones, fabrica, pasados)
    respuesta = {**cuerpo, "pasados": hechos}
    if tomas:
        await idempotencia.guardar_aparte(
            lambda: abrir_tx(pool, sesion), sesion, clave or "", tomas[0], 200, _json(respuesta)
        )
    return respuesta


def _json(cuerpo: Any) -> Any:
    return idempotencia.serializar(PasarOut, cuerpo)


async def _tal_cual(provisional: Any) -> Any:
    return provisional


def _sin_calendario(pasado: r.Pasado) -> dict[str, Any]:
    return {
        "turno_id": pasado.cambio.fila["id"],
        "profesional_id": pasado.destino,
        "profesional_name": pasado.cambio.fila["professional_name"],
        "calendario": {"estado": "no_aplica"},
        "calendario_anterior": None,
        "aviso": pasado.aviso,
    }
