"""Fábrica de la app FastAPI del dashboard-backend (ARCHITECTURE.md §3.1.5, §5, §6).

`crear_app` recibe todo lo externo (config, verificador de JWT, pool, cliente de Supabase Auth) para poder probarla
con piezas simuladas; `dashboard_backend.main:crear_app_desde_entorno` es la fábrica de producción
(`uvicorn dashboard_backend.main:crear_app_desde_entorno --factory`).
"""

import asyncio
import logging
import time
from collections.abc import Sequence
from contextlib import asynccontextmanager
from typing import Any

import httpx
import sentry_sdk
from fastapi import Depends, FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from platform_auth import ClienteAuthAdmin, VerificadorJWT
from platform_calendar import ConfigGoogle
from platform_notifications import BASE_URL_OFICIAL
from platform_tenancy import ERRORES_SERVICIO_OCUPADO, crear_pool, cuerpo_servicio_ocupado
from starlette.exceptions import HTTPException as StarletteHTTPException
from turnos_almacenamiento import ClienteAlmacenamiento
from turnos_email import ClienteEmail
from turnos_http import (
    SaludOut,
    SondeoCacheado,
    crear_guardia,
    cuerpo_salud,
    es_cuerpo_ilegible,
    instalar_validacion,
    respuesta_error,
    respuesta_parametros_invalidos,
)
from turnos_observabilidad import (
    configurar_clave_eventos,
    configurar_logging,
    fijar_id_de_pedido,
    iniciar_sentry,
    nuevo_id_de_pedido,
)
from turnos_proteccion_login import LimitadorIntentos, VerificadorTurnstile
from turnos_seguridad_http import (
    MiddlewareHeadersSeguridad,
    MiddlewareLimiteBody,
    MiddlewareOrigenVerificado,
    transporte_seguro_para,
)
from turnos_sesion import MiddlewareSesionCookie, cerrar_al_vencer
from turnos_sesion import eventos as eventos_sesion
from turnos_sesion.rutas_auth import router as router_auth_compartido
from turnos_supabase_proxy import AuthNoDisponible, ClienteSupabaseAuth, ErrorSupabaseAuth

from dashboard_backend import cambio_email, eventos, mensajes, recuperacion, staff
from dashboard_backend.avisos_turnos import OpcionesAvisos
from dashboard_backend.calendario import FabricaCalendario, ProveedorCalendario
from dashboard_backend.config import Config
from dashboard_backend.dependencias import DependenciasDashboard, identidad_actual
from dashboard_backend.errores_db import (
    CODIGO_CONFLICTO_CONCURRENTE,
    CODIGO_RESULTADO_INCIERTO,
    CODIGO_SERVICIO_NO_DISPONIBLE,
    ERRORES_BASE_NO_DISPONIBLE,
    MENSAJE_CONFLICTO_CONCURRENTE,
    MENSAJE_RESULTADO_INCIERTO,
    MENSAJE_SERVICIO_NO_DISPONIBLE,
    ErrorResultadoIncierto,
    es_conflicto_de_concurrencia,
    es_falla_del_servicio,
)
from dashboard_backend.idempotencia import configurar_secreto as configurar_secreto_idempotencia
from dashboard_backend.idempotencia_http import instalar as instalar_idempotencia
from dashboard_backend.rutas_agenda import router as router_agenda
from dashboard_backend.rutas_auth import router as router_auth
from dashboard_backend.rutas_auth import servicios_auth
from dashboard_backend.rutas_avisos import router as router_avisos
from dashboard_backend.rutas_calendar import router as router_calendar
from dashboard_backend.rutas_catalogo import router as router_catalogo
from dashboard_backend.rutas_clientes import router as router_clientes
from dashboard_backend.rutas_cuenta import router as router_cuenta
from dashboard_backend.rutas_disponibilidad import router as router_disponibilidad
from dashboard_backend.rutas_hoy import router as router_hoy
from dashboard_backend.rutas_lista_espera import router as router_lista_espera
from dashboard_backend.rutas_marca import router as router_marca
from dashboard_backend.rutas_mensajes import router as router_mensajes
from dashboard_backend.rutas_reasignacion import router as router_reasignacion
from dashboard_backend.rutas_recuperacion import router as router_recuperacion
from dashboard_backend.rutas_settings import router as router_settings
from dashboard_backend.rutas_staff import router as router_staff
from dashboard_backend.rutas_turnos import router as router_turnos
from dashboard_backend.tope_pedidos import TopePedidos

SERVICIO = "dashboard-backend"

# Denegar por defecto (ARCHITECTURE.md §5.4.3.2): toda ruta exige sesión salvo estas (lista explícita y cerrada).
RUTAS_PUBLICAS = frozenset(
    {
        ("GET", "/health"),
        ("POST", "/auth/login"),
        ("POST", "/auth/logout"),
        ("POST", "/auth/invitacion/aceptar"),
        # Recuperar la contraseña olvidada: la credencial es el enlace del email.
        ("POST", "/auth/recuperar"),
        ("POST", "/auth/recuperar/confirmar"),
        # El destino al que Google redirige el navegador: solo lo reenvía al panel, sin tocar datos.
        ("GET", "/calendar/callback"),
    }
)
# Se autentican por su cuenta con otra credencial (el refresh token; el access token de quien todavía no tiene el
# segundo factor; el de una cuenta sin negocio): la prueba de rutas exige que un anónimo igual reciba 401.
RUTAS_CON_AUTENTICACION_PROPIA = frozenset(
    {
        ("POST", "/auth/refrescar"),
        ("POST", "/auth/mfa/enrolar"),
        ("POST", "/auth/mfa/verificar"),
        # La cuenta que acepta su primera invitación todavía no tiene negocio.
        ("GET", "/auth/cuenta"),
        ("GET", "/auth/invitaciones"),
        ("POST", "/auth/invitaciones/{tenant_user_id}/aceptar"),
    }
)
# Las únicas rutas con credencial que no cuentan para el tope de pedidos (`tope_pedidos`); las públicas tampoco.
# `/auth/refrescar` presenta el refresh token, no una sesión, y ya tiene su propio tope por IP.
RUTAS_SIN_TOPE_DE_PEDIDOS = frozenset({("POST", "/auth/refrescar")})
TIMEOUT_AVISOS_SEG = 15.0
TIMEOUT_HEALTH_SEG = 3.0
_log = logging.getLogger("dashboard_backend")


class _ContenedorPool:
    """Referencia al pool de `dashboard_service`; se llena al arrancar (o al construir, si se inyecta)."""

    def __init__(self, pool: Any = None):
        self.pool = pool

    def obtener(self) -> Any:
        if self.pool is None:
            raise RuntimeError("el pool de la base no está inicializado")
        return self.pool


class _LogDePeticiones:
    """ASGI puro: un log JSON por request (método, ruta, estado, duración). Sin cookies, headers ni cuerpos."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        inicio = time.monotonic()
        estado = 500

        async def _send(mensaje):
            nonlocal estado
            if mensaje["type"] == "http.response.start":
                estado = mensaje["status"]
            await send(mensaje)

        try:
            # Todo evento de seguridad de este pedido lleva el mismo `request_id` (un uuid propio, no el de un header).
            with fijar_id_de_pedido(nuevo_id_de_pedido()):
                await self.app(scope, receive, _send)
        finally:
            _log.info(
                "peticion",
                extra={
                    "metodo": scope["method"],
                    "ruta": scope["path"],
                    "estado": estado,
                    "duracion_ms": round((time.monotonic() - inicio) * 1000, 1),
                },
            )


async def _ping(pool: Any) -> None:
    async with pool.acquire() as conn:
        await conn.fetchval("select 1")


def crear_app(
    config: Config,
    *,
    verificador: VerificadorJWT,
    pool: Any = None,
    cliente_auth: ClienteSupabaseAuth | None = None,
    cliente_admin: ClienteAuthAdmin | None = None,
    almacenamiento: ClienteAlmacenamiento | None = None,
    cliente_email: ClienteEmail | None = None,
    fabrica_calendario: FabricaCalendario | None = None,
    config_google: ConfigGoogle | None = None,
    opciones_avisos: OpcionesAvisos | None = None,
    clientes_http: Sequence[httpx.AsyncClient] = (),
    base_url_telegram: str = BASE_URL_OFICIAL,
    verificador_turnstile: VerificadorTurnstile | None = None,
    configurar_observabilidad: bool = True,
) -> FastAPI:
    configurar_clave_eventos(config.clave_hmac)
    configurar_secreto_idempotencia(config.clave_hmac)
    if configurar_observabilidad:
        configurar_logging()
        iniciar_sentry(config.sentry_dsn, SERVICIO, cabecera_secreta=config.origen.para_sentry)

    contenedor = _ContenedorPool(pool)
    pool_inyectado = pool is not None
    # Calendar: una sola config (validada por quien arma la app), un solo cliente HTTP y una sola caché de tokens por
    # proceso. Una `fabrica_calendario` inyectada (tests) reemplaza al proveedor y no abre nada.
    proveedor = ProveedorCalendario(config_google)
    fabrica = fabrica_calendario or proveedor
    # Avisos por Telegram: sin opciones inyectadas, el cliente HTTP sale por `TransporteSeguro` con la Bot API
    # (el adapter de `platform_notifications` no arma uno propio). Lo cierra el lifespan.
    cliente_http_avisos: httpx.AsyncClient | None = None
    if opciones_avisos is None:
        cliente_http_avisos = httpx.AsyncClient(
            timeout=TIMEOUT_AVISOS_SEG, transport=transporte_seguro_para(base_url_telegram)
        )
        opciones_avisos = OpcionesAvisos(cliente_http=cliente_http_avisos, base_url_telegram=base_url_telegram)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if not pool_inyectado:
            contenedor.pool = await crear_pool(
                config.database_url, servicio="dashboard", statement_cache_size=config.statement_cache_size
            )
        await proveedor.abrir()
        await verificador.abrir()  # JWKS precargado y refrescado en segundo plano (no-op con secreto HS256)
        if fabrica_calendario is None and not proveedor.configurado:
            _log.info(
                "Calendar no configurado: sin variables de Google, los endpoints responden calendar_no_configurado"
            )
        try:
            yield
        finally:
            await verificador.cerrar()
            await proveedor.cerrar()
            if cliente_http_avisos is not None:
                await cliente_http_avisos.aclose()
            for cliente_http in clientes_http:  # los que armó `main` (Auth Admin): los cierra quien los usa
                await cliente_http.aclose()
            if almacenamiento is not None:
                await almacenamiento.cerrar()
            if cliente_email is not None:
                await cliente_email.cerrar()
            if not pool_inyectado and contenedor.pool is not None:
                await contenedor.pool.close()
                contenedor.pool = None

    async def _autenticar_con_tope(request: Request) -> None:
        # Toda ruta que pide sesión pasa por acá una vez por pedido, también las que se agreguen.
        request.app.state.tope_pedidos.contar_sesion(await identidad_actual(request))

    guardia = crear_guardia(
        publicas=RUTAS_PUBLICAS,
        con_autenticacion_propia=RUTAS_CON_AUTENTICACION_PROPIA,
        autenticar=_autenticar_con_tope,
    )
    app = FastAPI(
        title="turnos-saas dashboard-backend",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        dependencies=[Depends(guardia)],
    )
    cliente = cliente_auth or ClienteSupabaseAuth.desde_config(config)
    deps = DependenciasDashboard(verificador, contenedor.obtener, lambda: app.state.tope_pedidos)
    app.state.dependencias = deps
    app.state.auth = servicios_auth(config, cliente, deps, verificador, verificador_turnstile)
    app.state.config = config
    # Pedidos por minuto de la API autenticada, por sesión y por negocio.
    app.state.tope_pedidos = TopePedidos(config.pedidos_limite_sesion, config.pedidos_limite_negocio)
    # Mensajes a mano: tope de borradores y de envíos confirmados por negocio y hora.
    app.state.tope_mensajes = mensajes.TopeMensajes()
    # Topes de invitaciones de staff: por persona, y por negocio y hora y día.
    app.state.limites_invitacion = staff.LimitesInvitacion()
    # Intentos fallidos al confirmar la contraseña actual (cambios de la propia cuenta): el tope del login por email.
    app.state.limite_cuenta = LimitadorIntentos(config.login_limites.por_email, config.login_limites.ventana_seg)
    # Pedidos de cambio de email por persona y hora, y confirmaciones con un enlace que no existe o no es de la persona.
    app.state.limite_cambio_email = LimitadorIntentos(
        cambio_email.LIMITE_SOLICITUDES_POR_HORA, cambio_email.VENTANA_SOLICITUDES_SEG
    )
    app.state.limite_confirmacion_email = LimitadorIntentos(
        cambio_email.LIMITE_CONFIRMACIONES_FALLIDAS, cambio_email.VENTANA_CONFIRMACIONES_SEG
    )
    # Pedidos del enlace para recuperar la contraseña, por email y hora (exista o no la cuenta).
    app.state.limite_recuperacion = LimitadorIntentos(
        recuperacion.LIMITE_PEDIDOS_POR_EMAIL, recuperacion.VENTANA_PEDIDOS_SEG
    )
    # Cliente de email (Resend): lo crea `main` con la config validada al arrancar. Sin cliente (app armada a mano), el
    # pedido de cambio de email responde 503.
    app.state.cliente_email = cliente_email
    # Cliente de la Auth Admin API: lo crea `main` al arrancar (falla ahí si faltan las variables). Sin cliente
    # (app armada a mano), la invitación responde 503.
    app.state.cliente_admin = cliente_admin
    # Cliente de Supabase Storage (logo del local): lo crea `main` al arrancar, con su config validada ahí. Sin cliente
    # (app armada a mano), subir y borrar el logo responden 503.
    app.state.almacenamiento = almacenamiento
    app.state.opciones_avisos = opciones_avisos
    app.state.calendario = fabrica  # fábrica de servicios de Calendar (la inyectan los routers que la necesitan)

    @app.exception_handler(ErrorSupabaseAuth)
    async def _error_supabase(_request, error: ErrorSupabaseAuth):
        _log.warning("supabase_auth_rechazo", extra={"codigo_error": error.codigo, "estado": error.status_http})
        if isinstance(error, AuthNoDisponible):
            eventos.fallo_integracion(None, "supabase_auth", "no_disponible")
        return respuesta_error(error.status_http, error.codigo, error.mensaje)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, error: StarletteHTTPException):
        # La respuesta es la de siempre (el manejador de FastAPI); además, si es un acceso denegado, queda su evento.
        if es_cuerpo_ilegible(error):
            return respuesta_parametros_invalidos()
        eventos_sesion.acceso_denegado_de_pedido(request, error.status_code, error.detail, incluir_404=True)
        return await http_exception_handler(request, error)

    instalar_validacion(app)
    instalar_idempotencia(app)

    async def _servicio_ocupado(_request, error: BaseException):
        # Pool agotado o query colgada: 503 con código estable en vez de 500 (y sin traceback por cada request).
        _log.warning("servicio_ocupado: %s", type(error).__name__)
        eventos.fallo_integracion(None, "base_de_datos", "servicio_ocupado")
        return JSONResponse(status_code=503, content=cuerpo_servicio_ocupado(), headers={"Retry-After": "5"})

    for clase_error in ERRORES_SERVICIO_OCUPADO:
        app.add_exception_handler(clase_error, _servicio_ocupado)

    async def _base_no_disponible(_request, error: BaseException):
        if es_conflicto_de_concurrencia(error):
            # La base deshizo la transacción entera: no queda nada a medias y repetirla puede funcionar.
            _log.warning("conflicto_concurrente", extra={"sqlstate": getattr(error, "sqlstate", None)})
            return JSONResponse(
                status_code=409,
                content={"detail": {"codigo": CODIGO_CONFLICTO_CONCURRENTE, "mensaje": MENSAJE_CONFLICTO_CONCURRENTE}},
            )
        incierto = isinstance(error, ErrorResultadoIncierto)
        causa = (error.__cause__ or error) if incierto else error
        if not incierto and not es_falla_del_servicio(error):
            # Un error de Postgres que no es de disponibilidad sigue su camino de siempre (500 genérico y Sentry).
            raise error
        # No es un bug ni un dato inválido, pero sí hay que enterarse: va a Sentry y al log de error.
        sentry_sdk.capture_exception(causa)
        eventos.fallo_integracion(None, "base_de_datos", "resultado_incierto" if incierto else "no_disponible")
        _log.error(
            "resultado_incierto" if incierto else "base_no_disponible",
            extra={"error_tipo": type(causa).__name__, "sqlstate": getattr(causa, "sqlstate", None)},
        )
        codigo, mensaje = (
            (CODIGO_RESULTADO_INCIERTO, MENSAJE_RESULTADO_INCIERTO)
            if incierto
            else (CODIGO_SERVICIO_NO_DISPONIBLE, MENSAJE_SERVICIO_NO_DISPONIBLE)
        )
        return JSONResponse(
            status_code=503,
            content={"detail": {"codigo": codigo, "mensaje": mensaje}},
            headers={"Retry-After": "5"},
        )

    # Los vencimientos del pool (`TimeoutError` es un `OSError`) siguen en su manejador: Starlette elige el de la clase
    # más específica.
    for clase_error in (*ERRORES_BASE_NO_DISPONIBLE, ErrorResultadoIncierto):
        app.add_exception_handler(clase_error, _base_no_disponible)

    sondeo_salud = SondeoCacheado()

    @app.get("/health", response_model=SaludOut, responses={503: {"model": SaludOut}})
    async def health():
        """200 solo si el servicio responde y Postgres contesta; 503 sin detalles internos en cualquier otro caso."""
        try:
            await sondeo_salud.ejecutar(
                lambda: asyncio.wait_for(_ping(contenedor.obtener()), timeout=TIMEOUT_HEALTH_SEG)
            )
        except Exception as error:
            # WARNING conciso: sin traceback (con el pool caído serían un ERROR/Sentry por cada sondeo del balanceador).
            _log.warning("health_fallido: %s", type(error).__name__)
            return JSONResponse(status_code=503, content=cuerpo_salud("no_disponible"))
        return cuerpo_salud("ok")

    app.include_router(router_auth_compartido)
    app.include_router(router_auth)
    app.include_router(router_recuperacion)
    app.include_router(router_catalogo)
    app.include_router(router_disponibilidad)
    app.include_router(router_agenda)
    app.include_router(router_hoy)
    app.include_router(router_lista_espera)
    app.include_router(router_reasignacion)
    app.include_router(router_mensajes)
    app.include_router(router_settings)
    app.include_router(router_avisos)
    app.include_router(router_marca)
    app.include_router(router_staff)
    app.include_router(router_calendar)
    app.include_router(router_clientes)
    app.include_router(router_cuenta)

    app.include_router(router_turnos)

    # El último en agregarse es el más externo:
    # logs > headers > cabecera de origen > CORS > límite de body > origen/cookie > rutas.
    app.add_middleware(
        MiddlewareSesionCookie,
        origen_permitido=config.dashboard_origin,
        cookie_acceso=config.cookies_sesion.acceso,
        cookies=config.cookies_sesion,
        al_vencer=cerrar_al_vencer(cliente, verificador),
        config_ip=config.config_ip,
    )
    app.add_middleware(MiddlewareLimiteBody)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[config.dashboard_origin],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Idempotency-Key", "X-Negocio-Id", "X-Pedido-Automatico"],
        # El panel está en otro origen: sin esto no puede leer cuánto esperar ante un 429.
        expose_headers=["Retry-After"],
    )
    # Más externo que CORS y que todo lo demás, salvo headers de seguridad y logs: el 403 también lleva los headers.
    app.add_middleware(MiddlewareOrigenVerificado, config=config.origen, config_ip=config.config_ip)
    app.add_middleware(MiddlewareHeadersSeguridad)
    app.add_middleware(_LogDePeticiones)
    return app
