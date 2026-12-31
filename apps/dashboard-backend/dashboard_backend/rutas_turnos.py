"""Endpoints `/turnos` y `/packs`: gestión de la agenda desde el dashboard (ARCHITECTURE.md §7.1, §2.6).

Permisos (§2.4), chequeados en vivo dentro de la misma transacción del endpoint (el owner vivo los tiene todos):

Todo cambio de un turno exige además `view_bookings` (la respuesta trae los datos del cliente): vale para cada ruta de
abajo que escribe en `/turnos`, también para el profesional vinculado. `POST /packs` no cambia turnos y no lo pide.

  GET  /turnos, GET /turnos/{id}, GET /packs      `view_bookings`  (`GET /turnos?cambio_pendiente=true` lista, sin
                                                  rango de fechas, los turnos con un cambio de horario por resolver)
  POST /turnos/{id}/cambio/aprobar | /rechazar    `approve_bookings`  (resuelve el cambio de horario que pidió el
                                                  cliente: aprobar mueve al horario nuevo, rechazar deja el original)
  POST /turnos                                    `approve_bookings`  (alta del negocio: nace `confirmed`)
  POST /turnos/{id}/aprobar | /rechazar           `approve_bookings`, o el profesional vinculado al turno (rechazar
                                                  admite un `motivo` opcional, que ve el cliente)
                                                  (`professionals.tenant_user_id`); solo sobre turnos `pending`
  POST /turnos/{id}/enlace/anular                 `approve_bookings`  (revoca el enlace privado del turno: el que tenía
                                                  el cliente deja de funcionar; no cambia el turno ni le avisa)
  POST /turnos/{id}/cancelar | /mover | /completar `approve_bookings`  (el negocio es el único que cancela y mueve
                                                  en el piloto; mover y completar solo sobre `confirmed`)
  POST /turnos/cancelar-por-email                 `approve_bookings`  (cancela en bloque los turnos futuros de la ficha
                                                  con ese email: primero la vista previa con la cantidad, después la
                                                  confirmación con motivo y esa cantidad; hasta
                                                  `TOPE_CANCELACION_EN_BLOQUE` por pedido)
  POST /packs                                     `approve_bookings`  (siempre `origin='manual_grant'`)

El listado y el detalle dicen si hay recordatorio enviado y si el cliente confirmó; solo el detalle trae las notas de
la ficha, y por eso cada detalle cuenta para la alerta de lectura masiva de clientes (§6.3). El listado, que trae solo
nombres y la agenda pide todo el tiempo, no cuenta.

No hay DELETE: los turnos se cancelan. Un turno o cliente de otro tenant es indistinguible de uno inexistente (404).

Este módulo solo traduce HTTP: las reglas y el SQL están en `gestion_turnos` y `turnos`, la etapa posterior al COMMIT
en `cierre_turnos` y los avisos en `avisos_turnos`, que no conocen FastAPI.

Cada cambio corre en dos etapas. Primero UNA transacción (una sola conexión) que cubre la sesión viva, el permiso, el
bloqueo del turno, el chequeo de estado, el cambio, el `audit_log` y el aviso encolado en el outbox, y hace COMMIT al
salir. Recién después, con el cambio confirmado, `cierre_turnos.cerrar` sincroniza Google Calendar y programa los
envíos sin ninguna conexión tomada mientras se espera a la red. Esa segunda etapa, con sus transacciones cortas
propias (incluido el audit de un fallo de Calendar), es la única excepción a "una transacción por request". Un fallo
de Calendar o del aviso nunca revierte ni oculta un cambio ya confirmado: la respuesta dice qué pasó
(`calendario`, `aviso`).

El alta y el movimiento repiten la transacción entera ante un deadlock o un fallo de serialización.

El router es de módulo (`router = APIRouter()`): la fábrica de Calendar (`app.state.calendario`) y las opciones de
avisos (`app.state.opciones_avisos`) se resuelven con `Depends` en cada request.
"""

import uuid
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from platform_auth import ErrorAuth, IdentidadDashboard
from turnos_http import error_http, http_desde_error_auth
from turnos_http.fechas import Instante
from turnos_observabilidad import contexto_log

from dashboard_backend import eventos, idempotencia
from dashboard_backend import gestion_turnos as g
from dashboard_backend.avisos_turnos import OpcionesAvisos, abrir_tx
from dashboard_backend.cierre_turnos import CambioConfirmado, cerrar
from dashboard_backend.dependencias import (
    ACTOR_TYPE,
    Transaccion,
    con_transaccion,
    dependencias_de,
    identidad_actual,
    pool_actual,
    transaccion_con_permiso,
)
from dashboard_backend.errores_db import reintentar_transaccion, traducir_errores_db
from dashboard_backend.esquemas_turnos import (
    AltaPack,
    AltaTurno,
    CancelacionEnBloque,
    MoverTurno,
    RechazoTurno,
)
from dashboard_backend.idempotencia_http import ClaveIdempotencia, respuesta_repetida
from dashboard_backend.idempotencia_http import ejecutar as ejecutar_idempotente
from dashboard_backend.respuestas_turnos import (
    CancelacionEnBloqueOut,
    EnlaceAnuladoOut,
    ListaPacksOut,
    ListaTurnosOut,
    PackOut,
    TurnoCambiadoOut,
    TurnoDetalleOut,
)

PERMISO_VER = g.PERMISO_VER
PERMISO_GESTIONAR = g.PERMISO_GESTIONAR

router = APIRouter(tags=["turnos"])


def fabrica_calendario(request: Request) -> Any:
    """Fábrica de servicios de Calendar de la app (`app.state.calendario`)."""
    return request.app.state.calendario


def opciones_avisos(request: Request) -> OpcionesAvisos:
    """Opciones de los avisos al cliente (`app.state.opciones_avisos`, las arma `crear_app` con un cliente seguro)."""
    return request.app.state.opciones_avisos


Identidad = Annotated[IdentidadDashboard, Depends(identidad_actual)]
Ver = Annotated[Transaccion, con_transaccion(transaccion_con_permiso(PERMISO_VER))]
Gestionar = Annotated[Transaccion, con_transaccion(transaccion_con_permiso(PERMISO_GESTIONAR))]
VerYGestionar = Annotated[Transaccion, con_transaccion(transaccion_con_permiso(PERMISO_GESTIONAR, PERMISO_VER))]
Pool = Annotated[Any, Depends(pool_actual)]
Fabrica = Annotated[Any, Depends(fabrica_calendario)]
Opciones = Annotated[OpcionesAvisos, Depends(opciones_avisos)]


async def _transaccional(
    abrir: Callable[[], Any], operacion: Callable[[Transaccion], Awaitable[Any]], *, repetir: bool
):
    """Una transacción: sesión, permiso y cambio. Devuelve `(sesion, resultado)` ya con COMMIT hecho."""

    async def intento() -> tuple[Any, Any]:
        try:
            async with abrir() as tx:
                with traducir_errores_db():
                    return tx.sesion, await operacion(tx)
        except g.ErrorTurno as e:
            raise error_http(e.estado, e.codigo, e.texto) from None
        except ErrorAuth as e:
            raise http_desde_error_auth(e) from None

    return await (reintentar_transaccion(intento) if repetir else intento())


async def _cerrar(
    pool: Any,
    opciones: OpcionesAvisos,
    fabrica: Any,
    sesion: Any,
    tareas: BackgroundTasks,
    cambio: CambioConfirmado,
) -> dict[str, Any]:
    with contexto_log(tenant_id=str(sesion.tenant_id), actor_type=ACTOR_TYPE):
        return await cerrar(pool, sesion, tareas, opciones, fabrica, cambio)


async def _cambiar(
    request: Request,
    identidad: IdentidadDashboard,
    tareas: BackgroundTasks,
    pool: Any,
    opciones: OpcionesAvisos,
    fabrica: Any,
    turno_id: uuid.UUID,
    **regla: Any,
):
    deps = dependencias_de(request)
    sesion, cambio = await _transaccional(
        lambda: deps.abrir_sesion(identidad),
        lambda tx: g.cambiar_estado(tx.conn, tx.sesion, turno_id, **regla),
        repetir=False,
    )
    return await _cerrar(pool, opciones, fabrica, sesion, tareas, cambio)


@router.get("/turnos", response_model=ListaTurnosOut)
async def listar(
    tx: Ver,
    desde: Annotated[Instante | None, Query()] = None,
    hasta: Annotated[Instante | None, Query()] = None,
    estado: Annotated[list[str] | None, Query()] = None,
    professional_id: uuid.UUID | None = None,
    cambio_pendiente: bool = False,
    limite: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0,
) -> Any:
    try:
        return await g.listar(
            tx.conn, tx.sesion.tenant_id, desde, hasta, estado, professional_id, limite, offset, cambio_pendiente
        )
    except g.ErrorTurno as e:
        raise error_http(e.estado, e.codigo, e.texto) from None


@router.get("/turnos/{turno_id}", response_model=TurnoDetalleOut)
async def detalle(turno_id: uuid.UUID, tx: Ver) -> Any:
    try:
        turno = await g.detalle(tx.conn, tx.sesion.tenant_id, turno_id)
    except g.ErrorTurno as e:
        raise error_http(e.estado, e.codigo, e.texto) from None
    # Trae el teléfono y las notas de la ficha: cuenta como abrirla. El listado trae solo nombres y no cuenta.
    eventos.lectura_cliente(tx.sesion, turno["end_customer_id"])
    return turno


@router.post("/turnos/{turno_id}/enlace/anular", response_model=EnlaceAnuladoOut)
async def anular_enlace(turno_id: uuid.UUID, tx: VerYGestionar) -> Any:
    try:
        with traducir_errores_db():
            return await g.anular_enlace(tx.conn, tx.sesion.tenant_id, turno_id)
    except g.ErrorTurno as e:
        raise error_http(e.estado, e.codigo, e.texto) from None


@router.post("/turnos", status_code=201, response_model=TurnoCambiadoOut)
async def crear(
    request: Request,
    datos: AltaTurno,
    identidad: Identidad,
    tareas: BackgroundTasks,
    pool: Pool,
    opciones: Opciones,
    fabrica: Fabrica,
    clave: ClaveIdempotencia,
):
    deps = dependencias_de(request)

    tomas: list[Any] = []

    async def alta(tx: Transaccion) -> Any:
        tomas.clear()  # un reintento de la transacción (deadlock) vuelve a tomar la clave
        if clave is None:
            return await g.crear(tx.conn, tx.sesion.tenant_id, datos)
        cambio, toma = await g.crear_con_clave(tx.conn, tx.sesion, datos, clave)
        if toma is not None:
            tomas.append(toma)
        return cambio

    sesion, resultado = await _transaccional(
        lambda: deps.abrir_con_permiso(identidad, PERMISO_VER, PERMISO_GESTIONAR), alta, repetir=True
    )
    if isinstance(resultado, idempotencia.RespuestaGuardada):
        return respuesta_repetida(resultado)
    respuesta = await _cerrar(pool, opciones, fabrica, sesion, tareas, resultado)
    if clave is not None and tomas:
        await g.completar_alta_con_clave(lambda: abrir_tx(pool, sesion), sesion, clave, tomas[0], respuesta)
    return respuesta


@router.post("/turnos/{turno_id}/aprobar", response_model=TurnoCambiadoOut)
async def aprobar(
    request: Request,
    turno_id: uuid.UUID,
    identidad: Identidad,
    tareas: BackgroundTasks,
    pool: Pool,
    opciones: Opciones,
    fabrica: Fabrica,
):
    return await _cambiar(
        request, identidad, tareas, pool, opciones, fabrica, turno_id,
        validos=("pending",), verbo="aprobar", nuevo="confirmed",
        accion_audit="booking_approved", plantilla="turno_confirmado", profesional_vinculado=True,
    )  # fmt: skip


@router.post("/turnos/{turno_id}/rechazar", response_model=TurnoCambiadoOut)
async def rechazar(
    request: Request,
    turno_id: uuid.UUID,
    identidad: Identidad,
    tareas: BackgroundTasks,
    pool: Pool,
    opciones: Opciones,
    fabrica: Fabrica,
    datos: RechazoTurno | None = None,
):
    return await _cambiar(
        request, identidad, tareas, pool, opciones, fabrica, turno_id,
        validos=("pending",), verbo="rechazar", nuevo="cancelled",
        accion_audit="booking_rejected", plantilla="turno_rechazado", profesional_vinculado=True,
        rechazo=True, motivo=None if datos is None else datos.motivo,
    )  # fmt: skip


async def _resolver_cambio(
    request: Request,
    identidad: IdentidadDashboard,
    tareas: BackgroundTasks,
    pool: Any,
    opciones: OpcionesAvisos,
    fabrica: Any,
    turno_id: uuid.UUID,
    *,
    aprobar: bool,
):
    deps = dependencias_de(request)
    sesion, cambio = await _transaccional(
        lambda: deps.abrir_con_permiso(identidad, PERMISO_VER, PERMISO_GESTIONAR),
        lambda tx: g.resolver_cambio(tx.conn, tx.sesion, turno_id, aprobar=aprobar),
        repetir=False,
    )
    return await _cerrar(pool, opciones, fabrica, sesion, tareas, cambio)


@router.post("/turnos/{turno_id}/cambio/aprobar", response_model=TurnoCambiadoOut)
async def aprobar_cambio(
    request: Request,
    turno_id: uuid.UUID,
    identidad: Identidad,
    tareas: BackgroundTasks,
    pool: Pool,
    opciones: Opciones,
    fabrica: Fabrica,
):
    return await _resolver_cambio(request, identidad, tareas, pool, opciones, fabrica, turno_id, aprobar=True)


@router.post("/turnos/{turno_id}/cambio/rechazar", response_model=TurnoCambiadoOut)
async def rechazar_cambio(
    request: Request,
    turno_id: uuid.UUID,
    identidad: Identidad,
    tareas: BackgroundTasks,
    pool: Pool,
    opciones: Opciones,
    fabrica: Fabrica,
):
    return await _resolver_cambio(request, identidad, tareas, pool, opciones, fabrica, turno_id, aprobar=False)


@router.post("/turnos/{turno_id}/cancelar", response_model=TurnoCambiadoOut)
async def cancelar(
    request: Request,
    turno_id: uuid.UUID,
    identidad: Identidad,
    tareas: BackgroundTasks,
    pool: Pool,
    opciones: Opciones,
    fabrica: Fabrica,
):
    # La sesión del pack la devuelve el trigger de la base al pasar a 'cancelled': acá no se toca `used_sessions`.
    return await _cambiar(
        request, identidad, tareas, pool, opciones, fabrica, turno_id,
        validos=("pending", "confirmed"), verbo="cancelar", nuevo="cancelled",
        accion_audit="booking_cancelled", plantilla="turno_cancelado",
    )  # fmt: skip


@router.post("/turnos/cancelar-por-email", response_model=CancelacionEnBloqueOut)
async def cancelar_por_email(
    request: Request,
    datos: CancelacionEnBloque,
    identidad: Identidad,
    tareas: BackgroundTasks,
    pool: Pool,
    opciones: Opciones,
    fabrica: Fabrica,
):
    deps = dependencias_de(request)
    sesion, hecha = await _transaccional(
        lambda: deps.abrir_con_permiso(identidad, PERMISO_VER, PERMISO_GESTIONAR),
        lambda tx: g.cancelar_en_bloque(tx.conn, tx.sesion, datos),
        repetir=True,
    )
    turnos = []
    for cambio in hecha.canceladas:  # uno por uno, con el cambio ya confirmado: un fallo de Calendar no frena al resto
        cerrado = await _cerrar(pool, opciones, fabrica, sesion, tareas, cambio)
        turnos.append({"id": cambio.fila["id"], "calendario": cerrado["calendario"], "aviso": cerrado["aviso"]})
    return {
        "confirmada": hecha.confirmada,
        "cantidad": hecha.cantidad,
        "tope": g.TOPE_CANCELACION_EN_BLOQUE,
        "canceladas": len(turnos),
        "omitidas": hecha.omitidas,
        "restantes": max(hecha.cantidad - len(turnos) - hecha.omitidas, 0) if hecha.confirmada else 0,
        "turnos": turnos,
    }


@router.post("/turnos/{turno_id}/completar", response_model=TurnoCambiadoOut)
async def completar(
    request: Request,
    turno_id: uuid.UUID,
    identidad: Identidad,
    tareas: BackgroundTasks,
    pool: Pool,
    opciones: Opciones,
    fabrica: Fabrica,
):
    return await _cambiar(
        request, identidad, tareas, pool, opciones, fabrica, turno_id,
        validos=("confirmed",), verbo="completar", nuevo="completed",
        accion_audit="booking_completed", plantilla=None,
    )  # fmt: skip


@router.post("/turnos/{turno_id}/mover", response_model=TurnoCambiadoOut)
async def mover(
    request: Request,
    turno_id: uuid.UUID,
    datos: MoverTurno,
    identidad: Identidad,
    tareas: BackgroundTasks,
    pool: Pool,
    opciones: Opciones,
    fabrica: Fabrica,
):
    deps = dependencias_de(request)
    sesion, cambio = await _transaccional(
        lambda: deps.abrir_sesion(identidad),
        lambda tx: g.mover(tx.conn, tx.sesion, turno_id, datos),
        repetir=True,
    )
    return await _cerrar(pool, opciones, fabrica, sesion, tareas, cambio)


@router.get("/packs", response_model=ListaPacksOut)
async def listar_los_packs(
    tx: Ver,
    end_customer_id: uuid.UUID | None = None,
    limite: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0,
) -> Any:
    return await g.listar_los_packs(tx.conn, tx.sesion.tenant_id, end_customer_id, limite, offset)


@router.post("/packs", status_code=201, response_model=PackOut)
async def asignar_pack(datos: AltaPack, tx: Gestionar, clave: ClaveIdempotencia) -> Any:
    try:
        with traducir_errores_db():
            return await ejecutar_idempotente(
                tx,
                clave,
                idempotencia.OPERACION_PACK,
                datos.model_dump(mode="json", exclude_unset=True),
                lambda: g.asignar_pack(tx.conn, tx.sesion.tenant_id, datos),
                modelo=PackOut,
                estado_http=201,
            )
    except g.ErrorTurno as e:
        raise error_http(e.estado, e.codigo, e.texto) from None
