"""Ver y borrar los propios datos (ARCHITECTURE.md §2.12, "Datos personales").

  GET    /negocios/{slug}/mis-datos  nombre, teléfono, email, canales, política aceptada y pedidos de
                                     la lista de espera de la propia ficha
  DELETE /negocios/{slug}/mis-datos  anonimiza la propia ficha, cierra todas sus sesiones y borra la cookie (204)
  PATCH  /negocios/{slug}/mis-datos  cambia nombre y teléfono, con las mismas validaciones que al reservar
  POST   /negocios/{slug}/mis-datos/email/codigos  envía un código al email nuevo (Turnstile y los topes de siempre);
                                     responde igual sea de quien sea ese email
  POST   /negocios/{slug}/mis-datos/email  con ese código cambia el email, avisa al anterior, cierra las otras sesiones
                                     y pone una cookie nueva; 409 `email_no_disponible` si es de otra ficha

Confirmar el cambio de email exige la sesión y el código (que solo se pudo pedir con una verificación reciente). Todos
los demás exigen una sesión vigente de este negocio (401 `sesion_invalida`, que borra la cookie) y, además, un código
verificado hace menos de 10 minutos: el del ingreso o el de `POST /negocios/{slug}/sesion/reautenticar`. Sin esa
verificación reciente responden 403 `requiere_codigo_reciente`; la sesión sigue valiendo. La ficha es siempre la de la
sesión: ningún dato del pedido elige de quién se leen o se borran los datos. El borrado repetido, también
si es simultáneo, es un 401, porque la sesión desapareció con la ficha. Si la base no puede
pseudonimizar el canal de chat de la ficha, 503 `borrado_no_disponible` y no se toca nada.
`DELETE` exige `Origin` propio como cualquier método que escribe (`MiddlewareOrigen`).

`PATCH` admite `datos_propios.MAX_CAMBIOS_DE_DATOS_HORA` cambios por ficha y por hora (429 `demasiados_intentos`).
Confirmar el email tiene además el máximo de pedidos en curso por IP (`dependencias.lugar_por_ip`).
"""

import logging
import uuid
from dataclasses import asdict
from typing import Annotated, Any

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from turnos_http import error_http, no_encontrado
from turnos_observabilidad import reportar_a_sentry
from turnos_proteccion_login import ip_real

from web_backend import acceso, cambio_email, cookie_sesion, datos_propios, eventos, externos, reservas
from web_backend.dependencias import (
    abrir_negocio,
    config_actual,
    correo_actual,
    fijar_tenant_para_logs,
    lugar_por_ip,
    pool_actual,
    turnstile_actual,
)
from web_backend.esquemas_acceso import ConfirmarCambioEmailIn, EditarDatosIn, PedirCambioEmailIn
from web_backend.peticion import cuerpo_json, leer_cuerpo, sesion_de_la_cookie, sin_sesion
from web_backend.respuestas_acceso import CanalOut, CodigoPedidoOut, MisDatosOut, PoliticaOut
from web_backend.respuestas_error import COOKIE_BORRADA, COOKIE_DE_SESION, errores
from web_backend.respuestas_espera import PedidoEsperaOut
from web_backend.rutas_acceso import (
    _demasiados_intentos,
    _email_invalido,
    _limites_de_fallos,
    pedir_y_enviar_codigo,
)
from web_backend.rutas_negocio import Slug, resolver_negocio

router = APIRouter(tags=["datos propios"])
_log = logging.getLogger("web_backend")

CON_LUGAR_POR_IP = [Depends(lugar_por_ip)]  # máximo de pedidos en curso por IP
Pool = Annotated[Any, Depends(pool_actual)]
Configuracion = Annotated[Any, Depends(config_actual)]
Turnstile = Annotated[Any, Depends(turnstile_actual)]
Correo = Annotated[Any, Depends(correo_actual)]


def _sin_verificacion_reciente() -> HTTPException:
    return error_http(
        403,
        "requiere_codigo_reciente",
        "Para ver o borrar tus datos, pedí un código nuevo y confirmalo.",
    )


async def _sesion_con_verificacion_reciente(
    conn: Any, request: Request, tenant_id: uuid.UUID, *, sondeo: bool = False
) -> acceso.SesionVigente:
    """La sesión de la cookie, siempre que haya verificado un código hace menos de 10 minutos. Con `sondeo` (la web
    pregunta si todavía puede leer los datos), que la verificación haya vencido es un 403 pero no un acceso denegado;
    una sesión que no vale lo sigue siendo."""
    token = request.cookies.get(cookie_sesion.nombre(tenant_id))
    sesion = await acceso.sesion_vigente(conn, tenant_id, token)
    if sesion is None:
        raise sin_sesion(tenant_id)
    request.scope[eventos.CLAVE_ACTOR_EN_SCOPE] = sesion.end_customer_id
    if not acceso.verificacion_reciente(sesion):
        if sondeo:
            request.scope[eventos.CLAVE_SIN_EVENTO_DE_DENEGACION] = True
        raise _sin_verificacion_reciente()
    return sesion


def _demasiados_cambios(tope: datos_propios.DemasiadosCambios) -> HTTPException:
    error = error_http(429, "demasiados_intentos", "Hiciste demasiados cambios. Probá de nuevo más tarde.")
    error.headers = {"Retry-After": str(tope.espera_seg)}
    return error


@router.get("/negocios/{slug}/mis-datos", response_model=MisDatosOut, responses=errores(401, 403))
async def ver_mis_datos(slug: Slug, request: Request, pool: Pool):
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        async with abrir_negocio(pool, resuelto.tenant_id) as conn:
            sesion = await _sesion_con_verificacion_reciente(conn, request, resuelto.tenant_id, sondeo=True)
            datos = await datos_propios.leer(conn, resuelto.tenant_id, sesion.end_customer_id)
    return _salida(datos)


def _salida(datos: datos_propios.DatosPropios | None) -> MisDatosOut:
    if datos is None:
        raise no_encontrado("La ficha")
    return MisDatosOut(
        nombre=datos.nombre,
        telefono=datos.telefono,
        email=datos.email,
        canales=[
            CanalOut(canal=c.canal, identificador=c.identificador, verificado=c.verificado) for c in datos.canales
        ],
        politica=None
        if datos.politica is None
        else PoliticaOut(version=datos.politica.version, aceptada_at=datos.politica.aceptada_at),
        lista_espera=[PedidoEsperaOut(**asdict(p)) for p in datos.lista_espera],
    )


@router.delete(
    "/negocios/{slug}/mis-datos",
    status_code=204,
    response_class=Response,
    responses={**errores(401, escribe=True), 204: {"headers": COOKIE_BORRADA}},
)
async def borrar_mis_datos(slug: Slug, request: Request, pool: Pool):
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        try:
            async with abrir_negocio(pool, resuelto.tenant_id) as conn:
                sesion = await _sesion_con_verificacion_reciente(conn, request, resuelto.tenant_id)
                if not await datos_propios.borrar(conn, resuelto.tenant_id, sesion.id, sesion.end_customer_id):
                    # Otro borrado con esta misma sesión terminó primero: la sesión ya no existe.
                    raise sin_sesion(resuelto.tenant_id)
        except asyncpg.CheckViolationError as error:
            eventos.borrado_datos(resuelto.tenant_id, sesion.end_customer_id, hecho=False)
            # Sin la clave de Vault la función no puede pseudonimizar el canal de chat y falla cerrada: la transacción
            # se deshace, la ficha queda entera y la sesión sigue. Nada de lo recibido ni de la persona va al log.
            _log.warning(
                "borrado_no_disponible", extra={"error_tipo": type(error).__name__, "sqlstate": error.sqlstate}
            )
            raise error_http(
                503,
                "borrado_no_disponible",
                "No pudimos borrar tus datos ahora. Probá de nuevo en unos minutos.",
            ) from None
    eventos.borrado_datos(resuelto.tenant_id, sesion.end_customer_id, hecho=True)
    respuesta = Response(status_code=204)
    cookie_sesion.borrar(respuesta, resuelto.tenant_id)
    return respuesta


@router.patch(
    "/negocios/{slug}/mis-datos",
    response_model=MisDatosOut,
    responses=errores(401, 403, 429, escribe=True),
    openapi_extra=cuerpo_json(EditarDatosIn),
)
async def editar_mis_datos(slug: Slug, request: Request, pool: Pool):
    await request.body()  # se lee (con su tope) antes de tomar una conexión; se valida después de la sesión
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        async with abrir_negocio(pool, resuelto.tenant_id) as conn:
            sesion = await _sesion_con_verificacion_reciente(conn, request, resuelto.tenant_id)
            cuerpo = await leer_cuerpo(request, EditarDatosIn)
            try:
                nombre = reservas.limpiar_nombre(cuerpo.nombre)
                telefono = reservas.normalizar_telefono(cuerpo.telefono)
            except reservas.ErrorReserva as error:
                raise error_http(422, error.codigo, error.mensaje) from None
            if nombre is None and telefono is None:
                raise error_http(422, "sin_cambios", "No mandaste ningún dato para cambiar.")
            try:
                editado = await datos_propios.editar(
                    conn,
                    resuelto.tenant_id,
                    sesion.id,
                    sesion.end_customer_id,
                    nombre=nombre,
                    telefono=telefono,
                    tope=request.app.state.tope_cambios_de_datos,
                )
            except datos_propios.DemasiadosCambios as tope:
                raise _demasiados_cambios(tope) from None
            if not editado:
                raise sin_sesion(resuelto.tenant_id)
            datos = await datos_propios.leer(conn, resuelto.tenant_id, sesion.end_customer_id)
    return _salida(datos)


@router.post(
    "/negocios/{slug}/mis-datos/email/codigos",
    status_code=202,
    response_model=CodigoPedidoOut,
    responses=errores(400, 401, 403, 429, escribe=True),
    openapi_extra=cuerpo_json(PedirCambioEmailIn),
)
async def pedir_codigo_de_cambio_de_email(
    slug: Slug,
    request: Request,
    pool: Pool,
    config: Configuracion,
    turnstile: Turnstile,
    correo: Correo,
):
    await request.body()
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        async with abrir_negocio(pool, resuelto.tenant_id) as conn:
            sesion = await _sesion_con_verificacion_reciente(conn, request, resuelto.tenant_id)
            cuerpo = await leer_cuerpo(request, PedirCambioEmailIn)
            try:
                email = acceso.normalizar_email(cuerpo.email)
            except acceso.ErrorEmailInvalido:
                raise _email_invalido() from None
            datos = await datos_propios.leer(conn, resuelto.tenant_id, sesion.end_customer_id)
        if datos is not None and (datos.email or "").lower() == email:
            raise error_http(422, "email_sin_cambios", "Ese ya es tu email.")
        return await pedir_y_enviar_codigo(
            request,
            pool=pool,
            config=config,
            turnstile=turnstile,
            correo=correo,
            resuelto=resuelto,
            email=email,
            token_captcha=cuerpo.turnstile_token,
            ficha_de_cambio=sesion.end_customer_id,
        )


async def _avisar_al_anterior(correo: Any, resuelto: Any, anterior: str | None, nuevo: str) -> None:
    """El cambio ya está hecho: si el aviso no sale se registra, pero no se le falla el pedido a la persona."""
    if anterior is None:
        return
    try:
        await externos.avisar_cambio_de_email(
            correo, anterior.lower(), resuelto.nombre, datos_propios.enmascarar_email(nuevo)
        )
    except Exception as error:
        eventos.fallo_integracion(resuelto.tenant_id, "email", "envio_fallido")
        # Solo el tipo: el mensaje de la excepción puede traer el email.
        reportar_a_sentry("aviso_cambio_email_fallido", motivo=type(error).__name__)


@router.post(
    "/negocios/{slug}/mis-datos/email",
    dependencies=CON_LUGAR_POR_IP,
    response_model=MisDatosOut,
    responses={**errores(401, 409, 429, escribe=True), 200: {"headers": COOKIE_DE_SESION}},
    openapi_extra=cuerpo_json(ConfirmarCambioEmailIn),
)
async def confirmar_cambio_de_email(
    slug: Slug, request: Request, response: Response, pool: Pool, config: Configuracion, correo: Correo
):
    await request.body()
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        ip = ip_real(request, config.ip)
        no_disponible = error_http(
            409, "email_no_disponible", "No pudimos usar ese email. Escribile al negocio para cambiarlo."
        )
        sesion = None
        try:
            async with abrir_negocio(pool, resuelto.tenant_id) as conn:
                sesion = await sesion_de_la_cookie(conn, request, resuelto)
                cuerpo = await leer_cuerpo(request, ConfirmarCambioEmailIn)
                try:
                    email = acceso.normalizar_email(cuerpo.email)
                except acceso.ErrorEmailInvalido:
                    raise _email_invalido() from None
                resultado = await cambio_email.confirmar(
                    conn,
                    tenant_id=resuelto.tenant_id,
                    sesion=sesion,
                    email=email,
                    codigo=cuerpo.codigo,
                    clave=config.clave_hmac,
                    ip=ip,
                    limites=_limites_de_fallos(config),
                )
                if isinstance(resultado, cambio_email.CambioHecho):
                    datos = await datos_propios.leer(conn, resuelto.tenant_id, sesion.end_customer_id)
        except acceso.TopeDeFallosExcedido as tope:
            if sesion is not None:
                eventos.reautenticacion_fallida(resuelto.tenant_id, sesion.end_customer_id, ip, "tope_de_intentos")
            raise _demasiados_intentos(tope) from None
        except cambio_email.SesionPerdida:
            raise sin_sesion(resuelto.tenant_id) from None
        except asyncpg.UniqueViolationError:
            raise no_disponible from None
        if isinstance(resultado, cambio_email.CodigoInvalido):
            eventos.reautenticacion_fallida(resuelto.tenant_id, sesion.end_customer_id, ip, "codigo_invalido")
            raise error_http(401, "codigo_invalido", "El código no es válido o venció. Pedí uno nuevo.")
        if isinstance(resultado, cambio_email.EmailNoDisponible):
            raise no_disponible
        await _avisar_al_anterior(correo, resuelto, resultado.email_anterior, email)
    cookie_sesion.poner(response, resuelto.tenant_id, resultado.sesion.token, resultado.sesion.expira_en_seg)
    return _salida(datos)
