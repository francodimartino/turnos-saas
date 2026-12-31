"""Acceso de clientes por código enviado a su email (ARCHITECTURE.md §2.12).

  POST /negocios/{slug}/codigos        pide un código: verifica Turnstile, respeta los topes y lo envía por email
  POST /negocios/{slug}/sesion         canjea el código por una sesión: la cookie `HttpOnly` lleva el token
  GET  /negocios/{slug}/sesion         dice si la cookie es una sesión vigente de este negocio, con el email enmascarado
  POST /negocios/{slug}/sesion/cerrar  revoca la sesión al instante
  POST /negocios/{slug}/sesion/reautenticar  canjea un código nuevo y renueva la verificación reciente de la sesión

El negocio es el que resuelve la base a partir del slug (el mismo que en `rutas_negocio`): los códigos y las
sesiones son de ese negocio y un token de otro no vale acá. El pedido de código responde lo mismo exista o no el
email. Cualquier rechazo del código (inexistente, vencido, usado, sin intentos o equivocado) es el mismo 401
`codigo_invalido`. Una sesión ausente, revocada, vencida o de otro negocio es 401 `sesion_invalida` y borra la
cookie. Los topes pasados son 429 `demasiados_pedidos` con `Retry-After`, igual para el de email que para el de IP.
Canjear (en `/sesion` y en `/sesion/reautenticar`) tiene sus propios topes de intentos fallidos por IP: pasados, 429
`demasiados_intentos` con `Retry-After`, igual con o sin un código pedido y para cualquiera de los dos topes.
El captcha inválido es 400 `turnstile_invalido`; si Turnstile no responde, 503 `turnstile_no_disponible`; si el
proveedor de email falla, 503 `envio_no_disponible` (el mismo para todos los emails). Reautenticar sin una sesión
vigente es el 401 `sesion_invalida` de siempre (y no gasta el código); con la sesión, un código que no sirve es el mismo
401 `codigo_invalido`.

Los endpoints que cambian datos (`POST`) exigen `Origin` propio (`MiddlewareOrigen`, en `app.py`). Este módulo solo
traduce HTTP: las reglas están en `acceso`, las llamadas externas en `externos` y el SQL en `consultas_acceso`.

Canjear un código (`/sesion` y `/sesion/reautenticar`) admite además un máximo de pedidos en curso por IP, antes de
tomar una conexión (`dependencias.lugar_por_ip`): el canje hace fila en un candado por IP.
"""

import logging
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from turnos_http import error_http
from turnos_observabilidad import reportar_a_sentry
from turnos_proteccion_login import ip_real, ip_visitante

from web_backend import acceso, cookie_sesion, datos_propios, eventos, externos
from web_backend.dependencias import (
    abrir_negocio,
    config_actual,
    correo_actual,
    fijar_tenant_para_logs,
    lugar_por_ip,
    ocupando_lugar_de_la_ip,
    pool_actual,
    turnstile_actual,
)
from web_backend.esquemas_acceso import IniciarSesionIn, PedirCodigoIn, ReautenticarIn
from web_backend.peticion import cuerpo_json, leer_cuerpo, sesion_de_la_cookie, sin_sesion
from web_backend.respuestas_acceso import (
    CodigoPedidoOut,
    ReautenticadaOut,
    SesionActualOut,
    SesionCerradaOut,
    SesionIniciadaOut,
)
from web_backend.respuestas_error import COOKIE_BORRADA, COOKIE_DE_SESION, errores
from web_backend.rutas_negocio import Slug, resolver_negocio

_log = logging.getLogger(__name__)

router = APIRouter(tags=["acceso"])

CON_LUGAR_POR_IP = [Depends(lugar_por_ip)]  # máximo de pedidos en curso por IP
Pool = Annotated[Any, Depends(pool_actual)]
Configuracion = Annotated[Any, Depends(config_actual)]
Turnstile = Annotated[Any, Depends(turnstile_actual)]
Correo = Annotated[Any, Depends(correo_actual)]

ESPERA_SERVICIO_EXTERNO_SEG = 5


def _con_espera(error: HTTPException, segundos: int) -> HTTPException:
    error.headers = {"Retry-After": str(segundos)}
    return error


def _demasiados_intentos(tope: acceso.TopeDeFallosExcedido) -> HTTPException:
    return _con_espera(
        error_http(429, "demasiados_intentos", "Hiciste demasiados intentos. Probá de nuevo más tarde."),
        tope.espera_seg,
    )


def _demasiados_pedidos(tope: acceso.TopeExcedido) -> HTTPException:
    """El mismo 429 para cualquier tope de pedidos (email, IP o servicio): no dice cuál se pasó."""
    return _con_espera(
        error_http(429, "demasiados_pedidos", "Pediste demasiados códigos. Probá de nuevo más tarde."),
        tope.espera_seg,
    )


def _alertar_tope_del_servicio(request: Request, tenant_id: Any) -> None:
    """Una alerta a Sentry por ventana de 15 minutos y por proceso: un abuso no inunda la bandeja de alertas."""
    periodo = acceso.periodo_de(acceso._ahora())
    estado = request.app.state
    if getattr(estado, "periodo_alertado", None) == periodo:
        return
    estado.periodo_alertado = periodo
    reportar_a_sentry("tope_global_de_codigos_lleno", tenant_id=tenant_id)


def _limites_de_fallos(config: Any) -> acceso.LimitesDeFallos:
    return acceso.LimitesDeFallos(config.limite_fallos_por_ip_codigo, config.limite_fallos_por_ip_hora)


def _email_invalido() -> HTTPException:
    return error_http(422, "email_invalido", "El email no es válido.")


def _envio_no_disponible() -> HTTPException:
    return _con_espera(
        error_http(503, "envio_no_disponible", "No pudimos enviar el código. Probá de nuevo en unos minutos."),
        ESPERA_SERVICIO_EXTERNO_SEG,
    )


async def _abandonar_pedido(pool: Any, tenant_id: Any, codigo_id: Any) -> None:
    """Mejora de mejor esfuerzo: sin esto el pedido igual nunca se activa y el código anterior sigue vigente."""
    try:
        async with abrir_negocio(pool, tenant_id) as conn:
            await acceso.abandonar_codigo(conn, tenant_id=tenant_id, codigo_id=codigo_id)
    except Exception:
        _log.warning("abandono_de_codigo_fallido")


async def pedir_y_enviar_codigo(
    request: Request,
    *,
    pool: Any,
    config: Any,
    turnstile: Any,
    correo: Any,
    resuelto: Any,
    email: str,
    token_captcha: str | None,
    ficha_de_cambio: uuid.UUID | None = None,
) -> CodigoPedidoOut:
    """Captcha, topes, alta del código y envío: el camino del código de ingreso y el del cambio de email."""
    ip = ip_real(request, config.ip)
    eventos.pedido_codigo(resuelto.tenant_id, email, ip)
    ip_captcha = ip_visitante(request, config.ip)  # a Turnstile va la IP real, no la clave agrupada del tope
    try:
        await externos.verificar_captcha(turnstile, token_captcha, ip_captcha, "pedir_codigo")
    except externos.CaptchaInvalido:
        eventos.login_fallido(resuelto.tenant_id, email, ip, "turnstile_invalido")
        raise error_http(400, "turnstile_invalido", "No pudimos verificar que sos una persona.") from None
    except externos.CaptchaNoDisponible:
        eventos.fallo_integracion(resuelto.tenant_id, "turnstile", "no_disponible")
        raise _con_espera(
            error_http(
                503,
                "turnstile_no_disponible",
                "No pudimos verificar que sos una persona. Probá de nuevo en unos minutos.",
            ),
            ESPERA_SERVICIO_EXTERNO_SEG,
        ) from None
    limites = acceso.LimitesDeCodigos(
        config.limite_codigos_por_email,
        config.limite_codigos_por_ip,
        config.limite_codigos_por_email_total,
        config.limite_codigos_por_servicio,
    )
    try:
        # El lugar dura solo la transacción: el captcha y el envío del email no tienen una conexión tomada.
        with ocupando_lugar_de_la_ip(request):
            async with abrir_negocio(pool, resuelto.tenant_id) as conn:
                pedido = await acceso.pedir_codigo(
                    conn,
                    tenant_id=resuelto.tenant_id,
                    email=email,
                    ip=ip,
                    clave=config.clave_hmac,
                    limites=limites,
                    ficha_de_cambio=ficha_de_cambio,
                )
    except acceso.TopeDelServicioExcedido as tope:
        # Sin email, IP ni hash: es una alerta de capacidad, no de una persona.
        _log.warning("tope_global_de_codigos_lleno")
        _alertar_tope_del_servicio(request, resuelto.tenant_id)
        raise _demasiados_pedidos(tope) from None
    except acceso.TopeExcedido as tope:
        raise _demasiados_pedidos(tope) from None
    # La transacción ya terminó: el envío nunca ocurre con una conexión de la base abierta. El pedido está pendiente
    # y no es el código vigente hasta que el envío salga bien; una cancelación o un cierre del proceso en medio del
    # envío lo dejan sin activar, y el anterior sigue valiendo.
    try:
        await externos.enviar_codigo(
            correo, email, resuelto.nombre, pedido.codigo, de_cambio=ficha_de_cambio is not None
        )
    except Exception as error:
        if not isinstance(error, externos.EnvioNoDisponible):
            _log.warning("envio_codigo_inesperado")
            # Solo el tipo: el mensaje de la excepción puede traer el email o la IP.
            reportar_a_sentry("envio_codigo_inesperado", motivo=type(error).__name__)
        await _abandonar_pedido(pool, resuelto.tenant_id, pedido.id)
        eventos.fallo_integracion(resuelto.tenant_id, "email", "envio_fallido")
        raise _envio_no_disponible() from None
    try:
        async with abrir_negocio(pool, resuelto.tenant_id) as conn:
            activado = await acceso.activar_codigo(conn, tenant_id=resuelto.tenant_id, codigo_id=pedido.id)
    except Exception as error:
        _log.warning("activacion_de_codigo_fallida")
        reportar_a_sentry("activacion_de_codigo_fallida", motivo=type(error).__name__)
        raise _envio_no_disponible() from None
    if not activado:
        _log.warning("activacion_de_codigo_sin_efecto")
        raise _envio_no_disponible()
    return CodigoPedidoOut(estado="enviado", vigencia_minutos=acceso.VIGENCIA_CODIGO_MIN)


@router.post(
    "/negocios/{slug}/codigos",
    status_code=202,
    response_model=CodigoPedidoOut,
    responses=errores(400, 429, escribe=True),
)
async def pedir_codigo(
    slug: Slug,
    datos: PedirCodigoIn,
    request: Request,
    pool: Pool,
    config: Configuracion,
    turnstile: Turnstile,
    correo: Correo,
):
    try:
        email = acceso.normalizar_email(datos.email)
    except acceso.ErrorEmailInvalido:
        raise _email_invalido() from None
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        return await pedir_y_enviar_codigo(
            request,
            pool=pool,
            config=config,
            turnstile=turnstile,
            correo=correo,
            resuelto=resuelto,
            email=email,
            token_captcha=datos.turnstile_token,
        )


@router.post(
    "/negocios/{slug}/sesion",
    dependencies=CON_LUGAR_POR_IP,
    response_model=SesionIniciadaOut,
    responses={**errores(401, 429, escribe=True, borra_cookie_en_401=False), 200: {"headers": COOKIE_DE_SESION}},
)
async def iniciar_sesion(
    slug: Slug, datos: IniciarSesionIn, request: Request, response: Response, pool: Pool, config: Configuracion
):
    try:
        email = acceso.normalizar_email(datos.email)
    except acceso.ErrorEmailInvalido:
        raise _email_invalido() from None
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        ip = ip_real(request, config.ip)
        try:
            async with abrir_negocio(pool, resuelto.tenant_id) as conn:
                sesion = await acceso.verificar_codigo(
                    conn,
                    tenant_id=resuelto.tenant_id,
                    email=email,
                    codigo=datos.codigo,
                    clave=config.clave_hmac,
                    ip=ip,
                    limites=_limites_de_fallos(config),
                )
        except acceso.TopeDeFallosExcedido as tope:
            eventos.login_fallido(resuelto.tenant_id, email, ip, "tope_de_intentos")
            raise _demasiados_intentos(tope) from None
    if sesion is None:
        eventos.login_fallido(resuelto.tenant_id, email, ip, "codigo_invalido")
        raise error_http(401, "codigo_invalido", "El código no es válido o venció. Pedí uno nuevo.")
    eventos.login_ok(resuelto.tenant_id, sesion.end_customer_id, ip)
    cookie_sesion.poner(response, resuelto.tenant_id, sesion.token, sesion.expira_en_seg)
    return SesionIniciadaOut(estado="sesion_iniciada", expira_en_seg=sesion.expira_en_seg)


@router.get("/negocios/{slug}/sesion", response_model=SesionActualOut, responses=errores(401))
async def ver_sesion(slug: Slug, request: Request, pool: Pool):
    resuelto = await resolver_negocio(pool, slug)
    # Preguntar si hay sesión es un sondeo de la web: sin sesión, la respuesta es un 401 pero no un acceso denegado.
    request.scope[eventos.CLAVE_SIN_EVENTO_DE_DENEGACION] = True
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        token = request.cookies.get(cookie_sesion.nombre(resuelto.tenant_id))
        async with abrir_negocio(pool, resuelto.tenant_id) as conn:
            sesion = await acceso.sesion_vigente(conn, resuelto.tenant_id, token)
            email_enmascarado = (
                None
                if sesion is None
                else await datos_propios.leer_email_enmascarado(conn, resuelto.tenant_id, sesion.end_customer_id)
            )
    if sesion is None:
        raise sin_sesion(resuelto.tenant_id)
    return SesionActualOut(autenticada=True, expira_en_seg=sesion.expira_en_seg, email_enmascarado=email_enmascarado)


@router.post(
    "/negocios/{slug}/sesion/cerrar",
    response_model=SesionCerradaOut,
    responses={**errores(401, escribe=True), 200: {"headers": COOKIE_BORRADA}},
)
async def cerrar_sesion(slug: Slug, request: Request, response: Response, pool: Pool):
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        token = request.cookies.get(cookie_sesion.nombre(resuelto.tenant_id))
        async with abrir_negocio(pool, resuelto.tenant_id) as conn:
            sesion = await acceso.sesion_vigente(conn, resuelto.tenant_id, token)
            if sesion is not None:
                await acceso.cerrar_sesion(conn, resuelto.tenant_id, sesion)
    if sesion is None:
        raise sin_sesion(resuelto.tenant_id)
    cookie_sesion.borrar(response, resuelto.tenant_id)
    return SesionCerradaOut(estado="sesion_cerrada")


@router.post(
    "/negocios/{slug}/sesion/reautenticar",
    dependencies=CON_LUGAR_POR_IP,
    response_model=ReautenticadaOut,
    responses=errores(401, 429, escribe=True),
    openapi_extra=cuerpo_json(ReautenticarIn),
)
async def reautenticar(slug: Slug, request: Request, pool: Pool, config: Configuracion):
    await request.body()  # el cuerpo se lee (con su tope) antes de tomar una conexión; se valida después de la sesión
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        ip = ip_real(request, config.ip)
        sesion = None
        try:
            async with abrir_negocio(pool, resuelto.tenant_id) as conn:
                # Sin sesión no se mira el cuerpo ni se toca el código: un rechazo acá no gasta intentos de nadie ni
                # le muestra a un anónimo qué forma espera el pedido.
                sesion = await sesion_de_la_cookie(conn, request, resuelto)
                datos = await leer_cuerpo(request, ReautenticarIn)
                try:
                    email = acceso.normalizar_email(datos.email)
                except acceso.ErrorEmailInvalido:
                    raise _email_invalido() from None
                renovada = await acceso.reautenticar(
                    conn,
                    tenant_id=resuelto.tenant_id,
                    sesion=sesion,
                    email=email,
                    codigo=datos.codigo,
                    clave=config.clave_hmac,
                    ip=ip,
                    limites=_limites_de_fallos(config),
                )
        except acceso.TopeDeFallosExcedido as tope:
            if sesion is not None:
                eventos.reautenticacion_fallida(resuelto.tenant_id, sesion.end_customer_id, ip, "tope_de_intentos")
            raise _demasiados_intentos(tope) from None
    if not renovada:
        eventos.reautenticacion_fallida(resuelto.tenant_id, sesion.end_customer_id, ip, "codigo_invalido")
        raise error_http(401, "codigo_invalido", "El código no es válido o venció. Pedí uno nuevo.")
    eventos.login_ok(resuelto.tenant_id, sesion.end_customer_id, ip, recurso=eventos.RECURSO_REAUTENTICACION)
    return ReautenticadaOut(estado="reautenticada", vigencia_minutos=acceso.VIGENCIA_VERIFICACION_SEG // 60)
