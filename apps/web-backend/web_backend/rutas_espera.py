"""La lista de espera y el enlace de un aviso de hueco (ARCHITECTURE.md §2.12).

  POST   /negocios/{slug}/lista-espera              anota a la persona de la sesión (201; 200 si ya estaba)
  GET    /negocios/{slug}/lista-espera              sus pedidos activos
  DELETE /negocios/{slug}/lista-espera/{pedido_id}  da de baja un pedido propio (204)
  POST   /negocios/{slug}/aviso-hueco               lo que ofrece un enlace; sin sesión y sin escribir nada
  POST   /negocios/{slug}/aviso-hueco/confirmar     toma el hueco (crea el turno); exige la sesión

El token del enlace viaja solo en el cuerpo: nunca en la ruta ni en la query, así no queda en ningún log. Las rutas de
la lista y la de confirmar exigen la sesión antes de mirar el cuerpo. Este módulo solo traduce HTTP: las reglas están en
`lista_espera` y `aviso_hueco`, el SQL en `consultas_espera`.

Las dos rutas de `aviso-hueco` admiten un máximo de pedidos en curso por IP (`dependencias.lugar_por_ip`).
"""

import uuid
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from turnos_proteccion_login import ip_real

from web_backend import aviso_hueco, lista_espera, reservas
from web_backend.acceso import IP_DESCONOCIDA
from web_backend.dependencias import (
    abrir_negocio,
    config_actual,
    fijar_tenant_para_logs,
    lugar_por_ip,
    pool_actual,
    reloj_actual,
)
from web_backend.esquemas_espera import AvisoHuecoIn, PedidoEsperaIn, TomarHuecoIn
from web_backend.peticion import cuerpo_json, leer_cuerpo, sesion_de_la_cookie, sin_sesion
from web_backend.respuestas_error import errores
from web_backend.respuestas_espera import HuecoOfrecidoOut, PedidoEsperaOut, PedidosEsperaOut
from web_backend.respuestas_reservas import ReservaOut
from web_backend.rutas_negocio import Slug, resolver_negocio
from web_backend.rutas_reservas import http_de_reserva

router = APIRouter(tags=["lista de espera"])

CON_LUGAR_POR_IP = [Depends(lugar_por_ip)]  # máximo de pedidos en curso por IP
Pool = Annotated[Any, Depends(pool_actual)]
Configuracion = Annotated[Any, Depends(config_actual)]
Reloj = Annotated[Any, Depends(reloj_actual)]


@router.post(
    "/negocios/{slug}/lista-espera",
    status_code=201,
    response_model=PedidoEsperaOut,
    responses={
        **errores(401, 409, 429, escribe=True),
        200: {"model": PedidoEsperaOut, "description": "Ese pedido ya estaba anotado: no se duplica."},
    },
    openapi_extra=cuerpo_json(PedidoEsperaIn),
)
async def anotarse(slug: Slug, request: Request, response: Response, pool: Pool, config: Configuracion, reloj: Reloj):
    await request.body()  # el cuerpo se lee (con su tope) antes de tomar una conexión; se valida después de la sesión
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        ip = ip_real(request, config.ip)
        try:
            async with abrir_negocio(pool, resuelto.tenant_id) as conn:
                sesion = await sesion_de_la_cookie(conn, request, resuelto)
                datos = await leer_cuerpo(request, PedidoEsperaIn)
                pedido = lista_espera.PedidoNuevo(
                    servicio_id=uuid.UUID(datos.servicio_id),
                    profesional_id=None if datos.profesional_id is None else uuid.UUID(datos.profesional_id),
                    dia=datos.dia,
                    franja=datos.franja,
                    nombre=reservas.limpiar_nombre(datos.nombre),
                    telefono=reservas.normalizar_telefono(datos.telefono),
                    acepta_politica=datos.acepta_politica,
                    version_politica=datos.version_politica,
                )
                anotado, nuevo = await lista_espera.anotar(
                    conn,
                    tenant_id=resuelto.tenant_id,
                    ficha_id=sesion.end_customer_id,
                    pedido=pedido,
                    ip=None if ip == IP_DESCONOCIDA else ip,
                    clave=config.clave_hmac,
                    ahora=reloj(),
                )
        except reservas.FichaNoDisponible:
            raise sin_sesion(resuelto.tenant_id) from None
        except reservas.ErrorReserva as error:
            raise http_de_reserva(error) from None
    if not nuevo:
        response.status_code = 200
    return PedidoEsperaOut(**asdict(anotado))


@router.get("/negocios/{slug}/lista-espera", response_model=PedidosEsperaOut, responses=errores(401))
async def ver_lista_espera(slug: Slug, request: Request, pool: Pool, reloj: Reloj):
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        async with abrir_negocio(pool, resuelto.tenant_id) as conn:
            sesion = await sesion_de_la_cookie(conn, request, resuelto)
            pedidos = await lista_espera.listar(conn, resuelto.tenant_id, sesion.end_customer_id, reloj())
    return PedidosEsperaOut(pedidos=[PedidoEsperaOut(**asdict(p)) for p in pedidos])


@router.delete(
    "/negocios/{slug}/lista-espera/{pedido_id}",
    status_code=204,
    response_class=Response,
    responses=errores(401, escribe=True),
)
async def borrar_pedido(slug: Slug, pedido_id: str, request: Request, pool: Pool):
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        try:
            async with abrir_negocio(pool, resuelto.tenant_id) as conn:
                sesion = await sesion_de_la_cookie(conn, request, resuelto)
                await lista_espera.cancelar(conn, resuelto.tenant_id, sesion.end_customer_id, pedido_id)
        except reservas.ErrorReserva as error:
            raise http_de_reserva(error) from None
    return Response(status_code=204)


@router.post(
    "/negocios/{slug}/aviso-hueco",
    dependencies=CON_LUGAR_POR_IP,
    response_model=HuecoOfrecidoOut,
    responses=errores(429, escribe=True),
)
async def ver_aviso_hueco(slug: Slug, datos: AvisoHuecoIn, request: Request, pool: Pool, config: Configuracion):
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        try:
            # El intento que no sirve queda anotado: la transacción se confirma antes de responder el error.
            async with abrir_negocio(pool, resuelto.tenant_id) as conn:
                hueco = await aviso_hueco.leer(
                    conn,
                    tenant_id=resuelto.tenant_id,
                    token=datos.token,
                    ip=ip_real(request, config.ip),
                    clave=config.clave_hmac,
                )
            if hueco is None:
                raise aviso_hueco.HuecoNoDisponible
        except reservas.ErrorReserva as error:
            raise http_de_reserva(error) from None
    return HuecoOfrecidoOut(negocio=resuelto.nombre, **asdict(hueco))


@router.post(
    "/negocios/{slug}/aviso-hueco/confirmar",
    dependencies=CON_LUGAR_POR_IP,
    status_code=201,
    response_model=ReservaOut,
    responses=errores(401, 409, 429, escribe=True, horario_ocupado=True),
    openapi_extra=cuerpo_json(TomarHuecoIn),
)
async def tomar_hueco(slug: Slug, request: Request, pool: Pool, config: Configuracion, reloj: Reloj):
    await request.body()
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        ip = ip_real(request, config.ip)
        try:
            async with abrir_negocio(pool, resuelto.tenant_id) as conn:
                sesion = await sesion_de_la_cookie(conn, request, resuelto)
                datos = await leer_cuerpo(request, TomarHuecoIn)
                creada = await aviso_hueco.confirmar(
                    conn,
                    tenant_id=resuelto.tenant_id,
                    ficha_id=sesion.end_customer_id,
                    token=datos.token,
                    datos=aviso_hueco.DatosParaTomar(
                        nombre=reservas.limpiar_nombre(datos.nombre),
                        telefono=reservas.normalizar_telefono(datos.telefono),
                        acepta_politica=datos.acepta_politica,
                        version_politica=datos.version_politica,
                    ),
                    ip=None if ip == IP_DESCONOCIDA else ip,
                    ip_del_enlace=ip,
                    clave=config.clave_hmac,
                    limite_por_ip=config.limite_reservas_por_ip,
                    ahora=reloj(),
                )
            if creada is None:
                raise aviso_hueco.HuecoNoDisponible
        except reservas.FichaNoDisponible:
            raise sin_sesion(resuelto.tenant_id) from None
        except reservas.ErrorReserva as error:
            raise http_de_reserva(error) from None
    return ReservaOut(
        id=creada.id,
        estado=creada.estado,
        servicio=creada.servicio,
        profesional=creada.profesional,
        inicio=creada.inicio,
        fin=creada.fin,
        vence_en=creada.vence_en,
    )
