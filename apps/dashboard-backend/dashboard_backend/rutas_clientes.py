"""Endpoints `/clientes`: gestión de `end_customers` y derecho al olvido (ARCHITECTURE.md §2.3, §2.4, §2.8, §3.5).

Permisos (§2.4), chequeados en vivo dentro de la misma transacción del endpoint (el owner vivo los tiene todos).
Las claves existen en el catálogo `permission_key` sembrado en la base; ver los clientes reutiliza `view_bookings`
(el catálogo no tiene una clave propia para ver clientes), y gestionar y anonimizar tienen clave propia:

  GET   /clientes, GET /clientes/{id}      `view_bookings`     (los clientes se ven junto a las reservas)
                                           (cada ficha entregada, en el listado o el detalle, cuenta para la alerta
                                           de lectura masiva)
  POST  /clientes, PATCH /clientes/{id}    `manage_customers`  (alta y corrección de datos)
  GET   /clientes/{id}/unir                `view_bookings`     (con qué email quedaría la ficha al unirla con otra)
  POST  /clientes/{id}/unir                `manage_customers`  (unir dos fichas de la misma persona; con
                                           `view_bookings`, 409 si queda otro email que el que se mostró)
  POST  /clientes/{id}/telefono/confirmar  `manage_customers`  (dar por comprobado un teléfono escrito en la web; el
                                           409 de "ya está en otra ficha" nombra a la otra solo con `view_bookings`;
                                           cada intento queda en la auditoría, también el que responde error)
  POST  /clientes/{id}/anonimizar          `delete_customers`  (acto irreversible: anonimizar; pide TOTP reciente a
                                           quien tiene segundo factor y la contraseña actual, en el cuerpo, a quien no)

El alta y la edición rechazadas porque el teléfono o el email ya es de otra ficha dicen cuál y quedan en la auditoría.

Las `notas` internas de la ficha salen en el detalle, el alta, la edición y la unión, nunca en el listado, y se
escriben con el PATCH (la auditoría nombra el campo, no su valor).

Escribir una ficha no es poder leerla: sin `view_bookings`, el alta (también la repetida con su clave de idempotencia),
la edición, la unión y la confirmación del teléfono se hacen igual, pero la respuesta trae `phone`, `email`, `notas` y
`extra_data` en null. Con ese permiso, la ficha entregada cuenta como lectura, igual que en el detalle. Un PATCH que no
manda ningún dato es 422 `sin_cambios`.

No hay ruta DELETE: `dashboard_service` no puede borrar `end_customers` (§3.2); borrar es anonimizar.

Este módulo solo traduce HTTP: las reglas, el SQL y la auditoría están en `gestion_clientes` y `clientes`, que no
conocen FastAPI. Listado, detalle, alta y edición usan una única transacción (la dependencia
`transaccion_con_permiso`) para la sesión viva, el permiso y la escritura.

Anonimizar también abre una sola transacción para la sesión viva, el permiso y la anonimización, y hace COMMIT al
salir de ella. Recién después, a propósito fuera de esa transacción, `limpiar_calendario` usa transacciones cortas
propias para limpiar Google Calendar sin ninguna conexión tomada mientras se espera a la red externa. Una falla del
calendario nunca deshace ni oculta un borrado ya confirmado. Esa segunda etapa es la única excepción a "una
transacción por request". La fábrica de Calendar sale de `app.state.calendario` con `Depends`.
"""

import json
import uuid
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from platform_auth import IdentidadDashboard, Permiso, PermisoDenegado, verificar_permiso
from turnos_http import error_http, respuesta_error
from turnos_observabilidad import contexto_log, log_evento_obligatorio
from turnos_telefonos import TelefonoInvalido

from dashboard_backend import clientes as c
from dashboard_backend import eventos, idempotencia
from dashboard_backend import gestion_clientes as g
from dashboard_backend.dependencias import (
    ACTOR_TYPE,
    Transaccion,
    con_transaccion,
    dependencias_de,
    identidad_actual,
    pool_actual,
    transaccion_con_permiso,
)
from dashboard_backend.errores_db import traducir_errores_db
from dashboard_backend.esquemas_clientes import AltaCliente, ConfirmacionTelefono, EdicionCliente, UnionClientes
from dashboard_backend.idempotencia_http import CABECERA_REPETIDA, ClaveIdempotencia
from dashboard_backend.idempotencia_http import ejecutar as ejecutar_idempotente
from dashboard_backend.reautenticacion import reautenticar_accion_irreversible
from dashboard_backend.respuestas_clientes import (
    AnonimizacionOut,
    ClienteFichaOut,
    ClienteOut,
    ListaClientesOut,
    UnionAnticipadaOut,
    UnionClientesOut,
)

PERMISO_VER = Permiso.VER_TURNOS
PERMISO_GESTIONAR = Permiso.GESTIONAR_CLIENTES
PERMISO_ANONIMIZAR = Permiso.ELIMINAR_CLIENTES

router = APIRouter(prefix="/clientes", tags=["clientes"])

# Con nombre para poder reemplazarlas en `app.dependency_overrides`.
tx_ver = transaccion_con_permiso(PERMISO_VER)
tx_gestionar = transaccion_con_permiso(PERMISO_GESTIONAR)

Ver = Annotated[Transaccion, con_transaccion(tx_ver)]
Gestionar = Annotated[Transaccion, con_transaccion(tx_gestionar)]

_ERRORES = (TelefonoInvalido, c.ErrorExtraData, c.ErrorEmailInvalido, g.ErrorCliente)


def fabrica_calendario(request: Request) -> Any:
    """Fábrica de servicios de Calendar de la app (`app.state.calendario`)."""
    return request.app.state.calendario


async def _puede_ver(tx: Transaccion) -> bool:
    try:
        await verificar_permiso(tx.conn, tx.sesion, PERMISO_VER)
    except PermisoDenegado:
        return False
    return True


async def _ficha_segun_permiso(tx: Transaccion, ficha: dict[str, Any]) -> dict[str, Any]:
    """La ficha que responde una escritura, con lo que el permiso deja ver (`g.ficha_visible`); a quien ve turnos le
    cuenta como lectura."""
    puede_ver = await _puede_ver(tx)
    if puede_ver:
        sesion, cliente_id = tx.sesion, ficha["id"]
        tx.tras_confirmar(lambda: eventos.lectura_cliente(sesion, cliente_id))
    return g.ficha_visible(ficha, puede_ver=puede_ver)


def _traducir(e: Exception) -> HTTPException:
    """Errores de dominio de la gestión de clientes -> respuesta HTTP."""
    if isinstance(e, TelefonoInvalido):
        return error_http(422, "telefono_invalido", str(e))
    if isinstance(e, c.ErrorExtraData):
        return error_http(422, "extra_data_invalido", str(e))
    if isinstance(e, c.ErrorEmailInvalido):
        return error_http(422, "email_invalido", "El email no es válido")
    if isinstance(e, g.ErrorNombreInvalido):
        return error_http(422, "nombre_invalido", str(e) or "El nombre es obligatorio")
    if isinstance(e, g.ErrorNotasInvalidas):
        return error_http(422, "notas_invalidas", "Las notas contienen caracteres no válidos")
    if isinstance(e, g.ErrorCampoNulo):
        return error_http(422, "campo_nulo", "phone y name no pueden ser nulos")
    if isinstance(e, g.ErrorSinCambios):
        return error_http(422, "sin_cambios", "No mandaste ningún dato para cambiar.")
    if isinstance(e, g.ErrorClienteInexistente):
        return error_http(404, "cliente_no_encontrado", "Cliente no encontrado")
    if isinstance(e, g.ErrorUnionClienteAnonimizado):
        return error_http(409, "cliente_anonimizado", "Una de las fichas fue anonimizada y no se puede unir")
    if isinstance(e, g.ErrorClienteAnonimizado):
        return error_http(409, "cliente_anonimizado", "El cliente fue anonimizado y no se puede editar")
    if isinstance(e, g.ErrorUnionMismaFicha):
        return error_http(422, "union_misma_ficha", "No se puede unir una ficha consigo misma")
    if isinstance(e, g.ErrorUnionNotasLargas):
        return error_http(
            409,
            "notas_demasiado_largas",
            "Las notas de las dos fichas no entran juntas (1000 caracteres). Acortá las de una y volvé a unirlas.",
        )
    if isinstance(e, g.ErrorCanalEnConflicto):
        return error_http(
            409,
            "canal_en_conflicto",
            "Las fichas tienen el mismo canal con identificadores distintos y no se pueden unir",
        )
    if isinstance(e, g.ErrorEmailCambiado):
        return error_http(409, "email_cambiado", "El email cambió mientras lo mirabas. Revisalo antes de unir.")
    if isinstance(e, g.ErrorTelefonoCambiado):
        return error_http(409, "telefono_cambiado", "El teléfono de esta ficha cambió. Revisalo antes de confirmarlo.")
    if isinstance(e, g.ErrorClienteDuplicado):
        return error_http(
            409, "cliente_duplicado", "Ya existe un cliente con ese teléfono", cliente_id=str(e.cliente_id)
        )
    if isinstance(e, g.ErrorEmailExistente):
        return error_http(409, "cliente_existente", "Ya existe un cliente con ese email", cliente_id=str(e.cliente_id))
    return error_http(500, "error_interno", "Error interno")


@router.get("", response_model=ListaClientesOut)
async def listar(
    tx: Ver,
    busqueda: Annotated[str | None, Query(max_length=100)] = None,
    limite: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0,
) -> Any:
    pagina = await g.listar(tx.conn, tx.sesion.tenant_id, busqueda, limite, offset)
    # Cada ficha entregada cuenta para la alerta de lectura masiva: paginar no la esquiva. Una página vacía no suma.
    eventos.lectura_clientes(tx.sesion, [ficha["id"] for ficha in pagina["clientes"]])
    return pagina


@router.get("/{cliente_id}", response_model=ClienteFichaOut)
async def detalle(cliente_id: uuid.UUID, tx: Ver) -> Any:
    try:
        ficha = await g.ficha_con_visitas(tx.conn, tx.sesion.tenant_id, cliente_id)
    except _ERRORES as e:
        raise _traducir(e) from None
    eventos.lectura_cliente(tx.sesion, cliente_id)
    return ficha


@router.post("", status_code=201, response_model=ClienteOut)
async def alta(datos: AltaCliente, tx: Gestionar, clave: ClaveIdempotencia) -> Any:
    try:
        with traducir_errores_db():
            resultado = await g.anotando_datos_repetidos(
                tx.conn,
                lambda: ejecutar_idempotente(
                    tx,
                    clave,
                    idempotencia.OPERACION_CLIENTE,
                    datos.model_dump(mode="json", exclude_unset=True),
                    lambda: g.crear(
                        tx.conn,
                        tx.sesion.tenant_id,
                        datos.phone,
                        datos.name,
                        datos.extra_data,
                        set(datos.model_fields_set),
                        datos.email,
                    ),
                    modelo=ClienteOut,
                    estado_http=201,
                ),
            )
    except g.ERRORES_DE_DATO_REPETIDO as e:
        return _responder_sin_revertir(_traducir(e))
    except _ERRORES as e:
        raise _traducir(e) from None
    if not isinstance(resultado, JSONResponse):
        return await _ficha_segun_permiso(tx, resultado)
    # La repetición trae la respuesta guardada entera: el permiso es el de ahora.
    ficha = await _ficha_segun_permiso(tx, json.loads(bytes(resultado.body)))
    repetida = {CABECERA_REPETIDA: "true"}
    return JSONResponse(status_code=resultado.status_code, content=ficha, headers=repetida)


@router.patch("/{cliente_id}", response_model=ClienteOut)
async def editar(cliente_id: uuid.UUID, datos: EdicionCliente, tx: Gestionar) -> Any:
    try:
        with traducir_errores_db():
            ficha = await g.anotando_datos_repetidos(
                tx.conn,
                lambda: g.editar(
                    tx.conn,
                    tx.sesion.tenant_id,
                    cliente_id,
                    datos.phone,
                    datos.name,
                    datos.extra_data,
                    set(datos.model_fields_set),
                    datos.email,
                    datos.notas,
                ),
            )
    except g.ERRORES_DE_DATO_REPETIDO as e:
        return _responder_sin_revertir(_traducir(e))
    except _ERRORES as e:
        raise _traducir(e) from None
    return await _ficha_segun_permiso(tx, ficha)


@router.get("/{cliente_id}/unir", response_model=UnionAnticipadaOut)
async def anticipar_union(cliente_id: uuid.UUID, absorber_id: uuid.UUID, tx: Ver) -> Any:
    try:
        anticipo = await g.anticipar_union(tx.conn, tx.sesion.tenant_id, cliente_id, absorber_id)
    except _ERRORES as e:
        raise _traducir(e) from None
    # Entrega el email de una de las dos: las dos fichas cuentan como leídas.
    eventos.lectura_clientes(tx.sesion, [str(cliente_id), str(absorber_id)])
    return anticipo


@router.post("/{cliente_id}/unir", response_model=UnionClientesOut)
async def unir(cliente_id: uuid.UUID, datos: UnionClientes, tx: Gestionar) -> Any:
    try:
        union = await g.unir(
            tx.conn,
            tx.sesion.tenant_id,
            cliente_id,
            datos.absorber_id,
            datos.email_mostrado,
            puede_ver=await _puede_ver(tx),
        )
    except _ERRORES as e:
        raise _traducir(e) from None
    return {**union, "cliente": await _ficha_segun_permiso(tx, union["cliente"])}


def _responder_sin_revertir(error: HTTPException) -> JSONResponse:
    """El mismo error, devuelto en vez de levantado: así la transacción se confirma y queda lo que se anotó."""
    return respuesta_error(error.status_code, **cast(dict[str, Any], error.detail))


@router.post("/{cliente_id}/telefono/confirmar", response_model=ClienteOut)
async def confirmar_telefono(cliente_id: uuid.UUID, datos: ConfirmacionTelefono, tx: Gestionar) -> Any:
    try:
        with traducir_errores_db():
            ficha = await g.confirmar_telefono(
                tx.conn, tx.sesion.tenant_id, cliente_id, datos.telefono, puede_ver=await _puede_ver(tx)
            )
    except g.ErrorClienteDuplicado as e:
        extra = {"cliente_id": str(e.cliente_id)}
        if e.nombre is not None:
            extra["cliente_nombre"] = e.nombre
            eventos.lectura_cliente(tx.sesion, e.cliente_id)
        return _responder_sin_revertir(
            error_http(409, "cliente_duplicado", "Ese teléfono ya está en otra ficha", **extra)
        )
    except g.ErrorClienteInexistente as e:
        # No se anotó nada y se levanta: así deja su evento de acceso denegado.
        raise _traducir(e) from None
    except _ERRORES as e:
        return _responder_sin_revertir(_traducir(e))
    return await _ficha_segun_permiso(tx, ficha)


@router.post(
    "/{cliente_id}/anonimizar",
    response_model=AnonimizacionOut,
    dependencies=[Depends(reautenticar_accion_irreversible(PERMISO_ANONIMIZAR))],
)
async def anonimizar(
    cliente_id: uuid.UUID,
    request: Request,
    identidad: Annotated[IdentidadDashboard, Depends(identidad_actual)],
    pool: Annotated[Any, Depends(pool_actual)],
    fabrica: Annotated[Any, Depends(fabrica_calendario)],
) -> Any:
    # Una sola transacción: sesión viva + permiso + anonimización. Salir del `async with` sin error = COMMIT hecho.
    # No se usa la dependencia `transaccion_con_permiso` porque esa se cierra recién al terminar el endpoint, y la
    # limpieza de Calendar tiene que correr con el borrado ya confirmado.
    try:
        async with dependencias_de(request).abrir_con_permiso(identidad, PERMISO_ANONIMIZAR) as tx:
            sesion = tx.sesion
            await g.anonimizar(tx.conn, sesion.tenant_id, cliente_id)
            tx.tras_confirmar(lambda: eventos.borrado_datos(sesion, cliente_id))
    except _ERRORES as e:
        raise _traducir(e) from None
    with contexto_log(tenant_id=str(sesion.tenant_id), actor_type=ACTOR_TYPE):
        calendario = await g.limpiar_calendario(pool, sesion, cliente_id, fabrica)
        # `tenant_id` y `actor_type` ya viajan en el contexto de logs; acá solo ids opacos y conteos.
        log_evento_obligatorio(
            "anonymize_end_customer",
            end_customer_id=str(cliente_id),
            calendar_events=calendario["eventos"],
            calendar_not_scrubbed=calendario["no_limpiados"],
        )
    return {"id": str(cliente_id), "sin_cliente_identificable": True, "calendario": calendario}
