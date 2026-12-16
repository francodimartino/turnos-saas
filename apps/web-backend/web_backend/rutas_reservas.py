"""Reservar un turno y ver los propios (ARCHITECTURE.md §2.12).

  POST /negocios/{slug}/reservas   crea el turno de la persona de la sesión (y, la primera vez, su consentimiento)
  GET  /negocios/{slug}/mis-turnos  los turnos vigentes de esa persona

Los dos exigen la sesión del acceso por código (la cookie de este negocio): sin ella, revocada, vencida o de otro
negocio es 401 `sesion_invalida` y borra la cookie. La persona es siempre la ficha de la sesión; nada del pedido elige
otra. `POST` exige `Origin` propio (`MiddlewareOrigen`, en `app.py`). Los errores de la reserva son los de
`reservas.ErrorReserva`, cada uno con su estado y código, sin repetir lo recibido; el tope por IP agrega `Retry-After`.

Este módulo solo traduce HTTP: las reglas están en `reservas`, el SQL en `consultas_reservas`. La respuesta no envía
nada: los avisos quedan en el outbox y los manda el servicio enviador.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from turnos_http import error_http
from turnos_proteccion_login import ip_real

from web_backend import acceso, cookie_sesion, reservas
from web_backend.acceso import IP_DESCONOCIDA
from web_backend.dependencias import (
    abrir_negocio,
    config_actual,
    fijar_tenant_para_logs,
    pool_actual,
    reloj_actual,
)
from web_backend.esquemas_reservas import ReservaIn
from web_backend.negocio import SlugResuelto
from web_backend.respuestas_reservas import MisTurnosOut, ReservaOut, TurnoPropioOut
from web_backend.rutas_negocio import Slug, resolver_negocio

router = APIRouter(tags=["reservas"])

Pool = Annotated[Any, Depends(pool_actual)]
Configuracion = Annotated[Any, Depends(config_actual)]
Reloj = Annotated[Any, Depends(reloj_actual)]


def _sin_sesion(resuelto: SlugResuelto):
    error = error_http(401, "sesion_invalida", "La sesión no es válida o venció. Ingresá de nuevo.")
    error.headers = {"Set-Cookie": cookie_sesion.encabezado_de_borrado(resuelto.tenant_id)}
    return error


def _http(error: reservas.ErrorReserva):
    http = error_http(error.estado, error.codigo, error.mensaje)
    if error.espera_seg is not None:
        http.headers = {"Retry-After": str(error.espera_seg)}
    return http


async def _sesion(conn: Any, request: Request, resuelto: SlugResuelto) -> acceso.SesionVigente:
    token = request.cookies.get(cookie_sesion.nombre(resuelto.tenant_id))
    sesion = await acceso.sesion_vigente(conn, resuelto.tenant_id, token)
    if sesion is None:
        raise _sin_sesion(resuelto)
    return sesion


@router.post("/negocios/{slug}/reservas", status_code=201, response_model=ReservaOut)
async def reservar(slug: Slug, datos: ReservaIn, request: Request, pool: Pool, config: Configuracion, reloj: Reloj):
    try:
        pedido = reservas.PedidoDeReserva(
            servicio_id=uuid.UUID(datos.servicio_id),
            profesional_id=uuid.UUID(datos.profesional_id),
            inicio=reservas.parsear_inicio(datos.inicio),
            nombre=reservas.limpiar_nombre(datos.nombre),
            telefono=reservas.normalizar_telefono(datos.telefono),
            acepta_politica=datos.acepta_politica,
            version_politica=datos.version_politica,
        )
    except reservas.ErrorReserva as error:
        raise _http(error) from None
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        ip = ip_real(request, config.ip)
        try:
            async with abrir_negocio(pool, resuelto.tenant_id) as conn:
                sesion = await _sesion(conn, request, resuelto)
                creada = await reservas.reservar(
                    conn,
                    tenant_id=resuelto.tenant_id,
                    ficha_id=sesion.end_customer_id,
                    pedido=pedido,
                    ip=None if ip == IP_DESCONOCIDA else ip,
                    clave=config.clave_hmac,
                    limite_por_ip=config.limite_reservas_por_ip,
                    ahora=reloj(),
                )
        except reservas.FichaNoDisponible:
            raise _sin_sesion(resuelto) from None
        except reservas.ErrorReserva as error:
            raise _http(error) from None
    return ReservaOut(
        id=creada.id,
        estado=creada.estado,
        servicio=creada.servicio,
        profesional=creada.profesional,
        inicio=creada.inicio,
        fin=creada.fin,
        vence_en=creada.vence_en,
    )


@router.get("/negocios/{slug}/mis-turnos", response_model=MisTurnosOut)
async def ver_mis_turnos(slug: Slug, request: Request, pool: Pool):
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        async with abrir_negocio(pool, resuelto.tenant_id) as conn:
            sesion = await _sesion(conn, request, resuelto)
            propios = await reservas.mis_turnos(conn, resuelto.tenant_id, sesion.end_customer_id)
    return MisTurnosOut(
        turnos=[
            TurnoPropioOut(
                id=t.id, servicio=t.servicio, profesional=t.profesional, inicio=t.inicio, fin=t.fin, estado=t.estado
            )
            for t in propios
        ]
    )
