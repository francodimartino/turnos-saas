"""Cancelar y mover un turno propio, y los horarios para moverlo (ARCHITECTURE.md §2.12).

  POST /negocios/{slug}/reservas/{id}/cancelar  cancela el turno
  POST /negocios/{slug}/reservas/{id}/mover     lo mueve a `{"inicio": "<fecha y hora con zona>"}`
  GET  /negocios/{slug}/reservas/{id}/huecos    los horarios libres para moverlo (`desde` y `hasta`, `AAAA-MM-DD`), con
                                                `limite_alcanzado` y `ultima_fecha` como los de reservar

Las tres exigen la sesión del acceso por código (la cookie de este negocio): sin ella, revocada, vencida o de otro
negocio es 401 `sesion_invalida` y borra la cookie, antes de mirar el id, el cuerpo o los parámetros. El turno es
siempre uno de la persona de la sesión: uno de otra persona, de otro negocio, inexistente o con un id que no es un
id dan el mismo 404 `no_encontrado`. Los `POST` exigen `Origin` propio (`MiddlewareOrigen`, en `app.py`).

Los errores son los de `cambios_turno.ErrorCambio` (y los de fechas de `huecos.ErrorHuecos`), cada uno con su estado y
código, sin repetir lo recibido. Pasado el plazo del negocio es 409 `fuera_de_plazo` con `horas_plazo`, para que la web
le diga a la persona que contacte al negocio.

Este módulo solo traduce HTTP: las reglas están en `cambios_turno` y en `turnos_dominio`, el SQL en
`consultas_reservas`. La respuesta no envía nada: los avisos quedan en el outbox y los manda el servicio enviador.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from turnos_dominio import Ventana
from turnos_http import error_http
from turnos_negocio import ZONA_HORARIA

from web_backend import cambios_turno, huecos, reservas
from web_backend.dependencias import abrir_negocio, fijar_tenant_para_logs, pool_actual, reloj_actual
from web_backend.esquemas_reservas import MovimientoIn
from web_backend.peticion import cuerpo_json, leer_cuerpo, sesion_de_la_cookie
from web_backend.respuestas_error import datos_de_horario_ocupado, errores
from web_backend.respuestas_negocio import HuecoOut, HuecosMoverOut
from web_backend.respuestas_reservas import CancelacionOut, MovimientoOut
from web_backend.rutas_negocio import Slug, resolver_negocio

router = APIRouter(tags=["cambios de turno"])

Pool = Annotated[Any, Depends(pool_actual)]
Reloj = Annotated[Any, Depends(reloj_actual)]

LARGO_FECHA = 10  # `AAAA-MM-DD`


def _http(error: cambios_turno.ErrorCambio | reservas.ErrorReserva | huecos.ErrorHuecos):
    if isinstance(error, huecos.ErrorHuecos):
        http = error_http(error.estado, error.codigo, error.mensaje)
        if error.espera_seg is not None:
            http.headers = {"Retry-After": str(error.espera_seg)}
        return http
    extra = error.extra if isinstance(error, cambios_turno.ErrorCambio) else {}
    if isinstance(error, cambios_turno.HorarioOcupado):
        extra = datos_de_horario_ocupado(error.alternativas)
    http = error_http(getattr(error, "estado", 422), error.codigo, error.mensaje, **extra)
    espera = getattr(error, "espera_seg", None)
    if espera is not None:
        http.headers = {"Retry-After": str(espera)}
    return http


@router.post(
    "/negocios/{slug}/reservas/{reserva_id}/cancelar",
    response_model=CancelacionOut,
    responses=errores(401, 409, escribe=True, cambio_de_turno=True),
)
async def cancelar_turno(slug: Slug, reserva_id: str, request: Request, pool: Pool, reloj: Reloj):
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        try:
            async with abrir_negocio(pool, resuelto.tenant_id) as conn:
                sesion = await sesion_de_la_cookie(conn, request, resuelto)
                cancelado = await cambios_turno.cancelar(
                    conn,
                    tenant_id=resuelto.tenant_id,
                    ficha_id=sesion.end_customer_id,
                    turno_id=cambios_turno.parsear_id(reserva_id),
                    ahora=reloj(),
                )
        except cambios_turno.ErrorCambio as error:
            raise _http(error) from None
    return CancelacionOut(id=cancelado.id, estado="cancelled", inicio=cancelado.inicio, fin=cancelado.fin)


@router.post(
    "/negocios/{slug}/reservas/{reserva_id}/mover",
    response_model=MovimientoOut,
    responses=errores(401, 409, escribe=True, cambio_de_turno=True, horario_ocupado=True),
    openapi_extra=cuerpo_json(MovimientoIn),
)
async def mover_turno(slug: Slug, reserva_id: str, request: Request, pool: Pool, reloj: Reloj):
    await request.body()  # el cuerpo se lee (con su tope) antes de tomar una conexión; se valida después de la sesión
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        try:
            async with abrir_negocio(pool, resuelto.tenant_id) as conn:
                sesion = await sesion_de_la_cookie(conn, request, resuelto)
                turno_id = cambios_turno.parsear_id(reserva_id)
                datos = await leer_cuerpo(request, MovimientoIn)
                movido = await cambios_turno.mover(
                    conn,
                    tenant_id=resuelto.tenant_id,
                    ficha_id=sesion.end_customer_id,
                    turno_id=turno_id,
                    nuevo_inicio=reservas.parsear_inicio(datos.inicio),
                    ahora=reloj(),
                )
        except (cambios_turno.ErrorCambio, reservas.ErrorReserva) as error:
            raise _http(error) from None
    return MovimientoOut(
        id=movido.id,
        resultado=movido.resultado,
        inicio=movido.inicio,
        fin=movido.fin,
        inicio_propuesto=movido.inicio_propuesto,
        fin_propuesto=movido.fin_propuesto,
        cambio_vence_en=movido.vence_en,
    )


def _fecha(request: Request, nombre: str):
    texto = request.query_params.get(nombre)
    if texto is None or len(texto) > LARGO_FECHA:
        raise huecos.FechaInvalida
    return huecos.parsear_fecha(texto)


@router.get(
    "/negocios/{slug}/reservas/{reserva_id}/huecos",
    response_model=HuecosMoverOut,
    responses=errores(401, 409, cambio_de_turno=True),
)
async def horarios_para_mover(slug: Slug, reserva_id: str, request: Request, pool: Pool, reloj: Reloj):
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        ahora = reloj()
        try:
            async with abrir_negocio(pool, resuelto.tenant_id) as conn:
                sesion = await sesion_de_la_cookie(conn, request, resuelto)
                turno_id = cambios_turno.parsear_id(reserva_id)
                desde, hasta = _fecha(request, "desde"), _fecha(request, "hasta")
                hoy = huecos.validar_rango(desde, hasta, ahora)
                dias = await huecos.anticipacion_del_negocio(conn, resuelto.tenant_id)
                acotado = huecos.acotar_rango(desde, hasta, hoy, dias)
                # Si el pedido empieza después del último día consultable no hay nada que calcular, pero el turno se
                # valida igual (propio, vigente, dentro del plazo) mirando ese último día: la respuesta no cambia
                # según el turno sea o no de la persona.
                rango: Ventana = acotado.rango or huecos.ventana_del_dia(acotado.ultima_fecha)
                libres = await cambios_turno.horarios_para_mover(
                    conn,
                    tenant_id=resuelto.tenant_id,
                    ficha_id=sesion.end_customer_id,
                    turno_id=turno_id,
                    rango=rango,
                    ahora=ahora,
                )
                if acotado.rango is None:
                    libres = []
        except (cambios_turno.ErrorCambio, huecos.ErrorHuecos) as error:
            raise _http(error) from None
    return HuecosMoverOut(
        zona_horaria=str(ZONA_HORARIA),
        huecos=[HuecoOut(inicio=h.inicio, fin=h.fin) for h in libres],
        limite_alcanzado=acotado.limite_alcanzado,
        ultima_fecha=acotado.ultima_fecha.isoformat(),
    )
