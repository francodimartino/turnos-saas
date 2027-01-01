"""Reservar un turno y ver los propios (ARCHITECTURE.md §2.12).

  POST /negocios/{slug}/reservas   crea el turno de la persona de la sesión (y, la primera vez, su consentimiento);
                                   sin `profesional_id`, con quien corresponda entre los libres
  GET  /negocios/{slug}/mis-turnos  los turnos vigentes de esa persona y los cancelados recientes, con
                                    su desenlace (rechazado, vencido o cancelado)

Los dos exigen la sesión del acceso por código (la cookie de este negocio): sin ella, revocada, vencida o de otro
negocio es 401 `sesion_invalida` y borra la cookie, antes de mirar el cuerpo (un cuerpo inválido sin sesión es 401).
La persona es siempre la ficha de la sesión; nada del pedido elige otra. `POST` exige `Origin` propio
(`MiddlewareOrigen`, en `app.py`). Los errores de la reserva son los de `reservas.ErrorReserva`, cada uno con su estado
y código, sin repetir lo recibido; el tope por IP agrega `Retry-After`.

`POST` acepta la cabecera `Idempotency-Key` (un UUID que genera quien reserva, uno por intento): con ella, repetir el
mismo pedido (por ejemplo tras un corte de red después de que el turno ya se creó) devuelve el mismo turno con el mismo
cuerpo y estado 201 más `Idempotent-Replayed: true`, sin crear otro turno ni gastar cupo; con otro pedido es 409
`clave_reutilizada`; si ese turno ya no está vigente es 409 `reserva_ya_no_vigente`. Sin la cabecera se reserva como
siempre. La cabecera se valida después de la sesión y antes de tocar la base.

Este módulo solo traduce HTTP: las reglas están en `reservas`, el SQL en `consultas_reservas`. La respuesta no envía
nada: los avisos quedan en el outbox y los manda el servicio enviador.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from turnos_http import error_http
from turnos_proteccion_login import ip_real

from web_backend import reservas
from web_backend.acceso import IP_DESCONOCIDA
from web_backend.dependencias import (
    abrir_negocio,
    config_actual,
    fijar_tenant_para_logs,
    pool_actual,
    reloj_actual,
)
from web_backend.errores_db import ERRORES_BASE_NO_DISPONIBLE
from web_backend.esquemas_reservas import ReservaIn
from web_backend.peticion import cuerpo_json, leer_cuerpo, sesion_de_la_cookie, sin_sesion
from web_backend.respuestas_error import datos_de_horario_ocupado, errores
from web_backend.respuestas_reservas import MisTurnosOut, ReservaOut, TurnoCanceladoOut, TurnoPropioOut
from web_backend.rutas_negocio import Slug, resolver_negocio

router = APIRouter(tags=["reservas"])

CABECERA_CLAVE = "Idempotency-Key"
CABECERA_REPETIDA = "Idempotent-Replayed"
SQLSTATE_CLAVE_FORANEA = "23503"
_PARAMETRO_CLAVE = {
    "name": CABECERA_CLAVE,
    "in": "header",
    "required": False,
    "description": (
        "Identifica un intento de reserva (un UUID que genera quien reserva). Repetir el mismo pedido con la misma "
        "clave devuelve el mismo turno sin crear otro; la misma clave con otro pedido es 409 `clave_reutilizada`. "
        "Las claves se conservan 24 horas."
    ),
    "schema": {"type": "string", "format": "uuid"},
}
_RESPUESTA_CREADA = {
    "description": "El turno quedó creado, o ya lo estaba (clave repetida: el mismo turno y `Idempotent-Replayed`).",
    "headers": {
        CABECERA_REPETIDA: {
            "description": "`true` si es el turno que ya había creado un pedido anterior con la misma clave.",
            "schema": {"type": "string", "enum": ["true"]},
        }
    },
}

Pool = Annotated[Any, Depends(pool_actual)]
Configuracion = Annotated[Any, Depends(config_actual)]
Reloj = Annotated[Any, Depends(reloj_actual)]


def http_de_reserva(error: reservas.ErrorReserva):
    """El error de dominio de una reserva (o de la lista de espera) como respuesta HTTP."""
    extra = datos_de_horario_ocupado(error.alternativas) if isinstance(error, reservas.HorarioOcupado) else {}
    http = error_http(error.estado, error.codigo, error.mensaje, **extra)
    if error.espera_seg is not None:
        http.headers = {"Retry-After": str(error.espera_seg)}
    return http


def _pedido(datos: ReservaIn) -> reservas.PedidoDeReserva:
    return reservas.PedidoDeReserva(
        servicio_id=uuid.UUID(datos.servicio_id),
        profesional_id=None if datos.profesional_id is None else uuid.UUID(datos.profesional_id),
        inicio=reservas.parsear_inicio(datos.inicio),
        nombre=reservas.limpiar_nombre(datos.nombre),
        telefono=reservas.normalizar_telefono(datos.telefono),
        acepta_politica=datos.acepta_politica,
        version_politica=datos.version_politica,
    )


def _clave_de_la_cabecera(request: Request) -> str | None:
    """La clave de idempotencia ya validada, o `None` si no vino. Dos cabeceras o una vacía son inválidas."""
    valores = request.headers.getlist(CABECERA_CLAVE)
    if len(valores) > 1:
        raise reservas.ClaveIdempotenciaInvalida
    return reservas.validar_clave_idempotencia(valores[0] if valores else None)


@router.post(
    "/negocios/{slug}/reservas",
    status_code=201,
    response_model=ReservaOut,
    responses={**errores(401, 409, 429, escribe=True, horario_ocupado=True), 201: _RESPUESTA_CREADA},
    openapi_extra={**cuerpo_json(ReservaIn), "parameters": [_PARAMETRO_CLAVE]},
)
async def reservar(slug: Slug, request: Request, response: Response, pool: Pool, config: Configuracion, reloj: Reloj):
    await request.body()  # el cuerpo se lee (con su tope) antes de tomar una conexión; se valida después de la sesión
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        ip = ip_real(request, config.ip)
        try:
            async with abrir_negocio(pool, resuelto.tenant_id) as conn:
                sesion = await sesion_de_la_cookie(conn, request, resuelto)
                pedido = _pedido(await leer_cuerpo(request, ReservaIn))
                clave_idempotencia = _clave_de_la_cabecera(request)
                creada = await reservas.reservar(
                    conn,
                    tenant_id=resuelto.tenant_id,
                    ficha_id=sesion.end_customer_id,
                    pedido=pedido,
                    ip=None if ip == IP_DESCONOCIDA else ip,
                    clave=config.clave_hmac,
                    limite_por_ip=config.limite_reservas_por_ip,
                    ahora=reloj(),
                    clave_idempotencia=clave_idempotencia,
                )
        except reservas.FichaNoDisponible:
            raise sin_sesion(resuelto.tenant_id) from None
        except reservas.ErrorReserva as error:
            raise http_de_reserva(error) from None
        except ERRORES_BASE_NO_DISPONIBLE as error:
            # La clave tiene una FK diferida al turno: si la transacción se cierra sin él, la base responde 23503 al
            # cerrar. Es un pedido que no se completó (no quedó nada), no una caída: la persona reintenta igual.
            if getattr(error, "sqlstate", None) == SQLSTATE_CLAVE_FORANEA:
                raise http_de_reserva(reservas.ReservaNoCompletada()) from None
            raise
    if creada.repetida:
        response.headers[CABECERA_REPETIDA] = "true"
    return ReservaOut(
        id=creada.id,
        estado=creada.estado,
        servicio=creada.servicio,
        profesional=creada.profesional,
        inicio=creada.inicio,
        fin=creada.fin,
        vence_en=creada.vence_en,
    )


@router.get("/negocios/{slug}/mis-turnos", response_model=MisTurnosOut, responses=errores(401))
async def ver_mis_turnos(slug: Slug, request: Request, pool: Pool, reloj: Reloj):
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        async with abrir_negocio(pool, resuelto.tenant_id) as conn:
            sesion = await sesion_de_la_cookie(conn, request, resuelto)
            propios = await reservas.mis_turnos(conn, resuelto.tenant_id, sesion.end_customer_id, reloj())
            cancelados = await reservas.mis_cancelados(conn, resuelto.tenant_id, sesion.end_customer_id, reloj())
    return MisTurnosOut(
        turnos=[
            TurnoPropioOut(
                id=t.id,
                codigo=t.codigo,
                servicio=t.servicio,
                profesional=t.profesional,
                inicio=t.inicio,
                fin=t.fin,
                estado=t.estado,
                inicio_propuesto=t.inicio_propuesto,
                fin_propuesto=t.fin_propuesto,
                cambio_vence_en=t.cambio_vence_en,
                resultado_cambio=t.resultado_cambio,
                atendia_antes=t.atendia_antes,
                profesional_atiende=t.profesional_atiende,
            )
            for t in propios
        ],
        cancelados=[
            TurnoCanceladoOut(
                id=t.id,
                servicio=t.servicio,
                profesional=t.profesional,
                inicio=t.inicio,
                fin=t.fin,
                desenlace=t.desenlace,
                motivo=t.motivo,
            )
            for t in cancelados
        ],
    )
