"""Fábrica de la app FastAPI del admin-backend (ARCHITECTURE.md §2.11, §3.1.5, §3.6, §5.3, §6).

`crear_app` recibe todo lo externo (config, verificador de JWT, pool, cliente de Supabase Auth y cliente de la Auth
Admin API) para poder probarla con piezas simuladas; `admin_backend.main:crear_app_desde_entorno` es la fábrica de
producción (`uvicorn admin_backend.main:crear_app_desde_entorno --factory`).

Deploy y credenciales separados del dashboard-backend: el pool es del rol `platform_admin` y la `service_role`
solo existe dentro del cliente de la Auth Admin API (invitaciones). Un segundo pool, del rol
`platform_admin_readonly` (solo SELECT), existe únicamente para la impersonación de solo lectura.
"""

import asyncio
import logging
import time
from collections.abc import Sequence
from contextlib import asynccontextmanager
from typing import Any

import asyncpg
import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from platform_admin import ClienteAuthAdmin, ErrorDominioAdmin, FactoresNoDisponibles, SesionesNoCerradas
from platform_auth import ErrorAuth, NoEsPlatformAdmin, VerificadorJWT, exigir_mfa, extraer_bearer
from platform_secrets import ErrorSecretosTransitorio
from platform_tenancy import ERRORES_SERVICIO_OCUPADO, crear_pool, cuerpo_servicio_ocupado
from starlette.exceptions import HTTPException as StarletteHTTPException
from turnos_email import ClienteEmail
from turnos_http import (
    SaludOut,
    SondeoCacheado,
    crear_guardia,
    cuerpo_error,
    cuerpo_salud,
    es_cuerpo_ilegible,
    http_desde_error_auth,
    instalar_validacion,
    respuesta_error,
    respuesta_parametros_invalidos,
)
from turnos_http.tope_pedidos import TopePorSesion
from turnos_observabilidad import (
    alertas_seguridad,
    configurar_clave_eventos,
    configurar_logging,
    fijar_id_de_pedido,
    iniciar_sentry,
    nuevo_id_de_pedido,
)
from turnos_proteccion_login import LimitadorIntentos, VerificadorTurnstile
from turnos_seguridad_http import MiddlewareHeadersSeguridad, MiddlewareLimiteBody, MiddlewareOrigenVerificado
from turnos_sesion import MiddlewareSesionCookie, cerrar_al_vencer
from turnos_sesion import eventos as eventos_sesion
from turnos_sesion.rutas_auth import router as router_auth
from turnos_supabase_proxy import AuthNoDisponible, ClienteSupabaseAuth, ErrorSupabaseAuth

from admin_backend import eventos
from admin_backend.config import Config
from admin_backend.dependencias import DependenciasAdmin
from admin_backend.errores import http_desde_error_dominio
from admin_backend.rutas_auth import servicios_auth
from admin_backend.rutas_cuenta import router as router_cuenta
from admin_backend.rutas_impersonacion import router as router_impersonacion
from admin_backend.rutas_panel import router as router_panel
from admin_backend.rutas_visores import router as router_visores

SERVICIO = "admin-backend"

# Denegar por defecto (ARCHITECTURE.md §5.4.3.2): toda ruta exige un JWT de administrador de la plataforma salvo estas,
# que son una lista explícita y cerrada. El estado vivo (aal2, `platform_admins`) lo comprueba cada router.
RUTAS_PUBLICAS = frozenset({("GET", "/health"), ("POST", "/auth/login"), ("POST", "/auth/logout")})
# Se autentican por su cuenta: el refresh token y el access token `aal1` de quien está enrolando el segundo factor.
RUTAS_CON_AUTENTICACION_PROPIA = frozenset(
    {("POST", "/auth/refrescar"), ("POST", "/auth/mfa/enrolar"), ("POST", "/auth/mfa/verificar")}
)
# Las únicas rutas con credencial que no cuentan para el tope de pedidos (`tope_pedidos`); las públicas tampoco.
# `/auth/refrescar` presenta el refresh token, no una sesión, y ya tiene su propio tope por IP.
RUTAS_SIN_TOPE_DE_PEDIDOS = frozenset({("POST", "/auth/refrescar")})
TIMEOUT_HEALTH_SEG = 3.0
_log = logging.getLogger("admin_backend")
_log_tope = logging.getLogger("admin_backend.tope_pedidos")


CODIGO_BASE_NO_DISPONIBLE = "base_no_disponible"
MENSAJE_BASE_NO_DISPONIBLE = "El servicio no está disponible. Reintentá en unos segundos."
# Base caída, conexión cortada, recursos agotados o servidor interviniendo. Se registran por clase de SQLSTATE y no
# `PostgresError` en general: 08 (conexión: PostgresConnectionError), 53 (recursos: demasiadas conexiones, disco o
# memoria) y 57 (intervención del operador: apagado, caída, cancelación 57014, arrancando). Un permiso denegado
# (42) o una escritura rechazada (25) es un defecto y debe seguir siendo un 500 visible. `ErrorSecretosTransitorio` es
# la misma caída vista desde Vault (al guardar la credencial de un bot): conexión cortada, sin conexiones o deadlock.
ERRORES_BASE_NO_DISPONIBLE: tuple[type[Exception], ...] = (
    asyncpg.InterfaceError,
    asyncpg.PostgresConnectionError,
    asyncpg.InsufficientResourcesError,
    asyncpg.OperatorInterventionError,
    ErrorSecretosTransitorio,
    OSError,
)


class _ContenedorPool:
    """Referencia al pool de `platform_admin`; se llena al arrancar (o al construir, si se inyecta)."""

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
    cliente_auth_admin: ClienteAuthAdmin,
    pool: Any = None,
    pool_readonly: Any = None,
    cliente_auth: ClienteSupabaseAuth | None = None,
    verificador_turnstile: VerificadorTurnstile | None = None,
    configurar_observabilidad: bool = True,
    clientes_http: Sequence[httpx.AsyncClient] = (),
    cliente_email: ClienteEmail | None = None,
) -> FastAPI:
    configurar_clave_eventos(config.clave_hmac)
    # Solo este servicio ve ingresos sin negocio: son los de quien administra la plataforma.
    alertas_seguridad.configurar_detector(alertas_seguridad.DetectorDeAlertas(alertar_ingresos_plataforma=True))
    if configurar_observabilidad:
        configurar_logging()
        iniciar_sentry(config.sentry_dsn, SERVICIO, cabecera_secreta=config.origen.para_sentry)

    contenedor = _ContenedorPool(pool)
    pool_inyectado = pool is not None
    contenedor_readonly = _ContenedorPool(pool_readonly)
    pool_readonly_inyectado = pool_readonly is not None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if not pool_inyectado:
            contenedor.pool = await crear_pool(
                config.database_url, servicio="admin", statement_cache_size=config.statement_cache_size
            )
        if not pool_readonly_inyectado:
            contenedor_readonly.pool = await crear_pool(
                config.readonly_database_url,
                servicio="admin_readonly",
                statement_cache_size=config.statement_cache_size,
            )
        await verificador.abrir()  # JWKS precargado y refrescado en segundo plano (no-op con secreto HS256)
        try:
            yield
        finally:
            await verificador.cerrar()
            if cliente_email is not None:
                await cliente_email.cerrar()
            for cliente_http in clientes_http:  # los que armó `main` (Auth Admin): los cierra quien los usa
                await cliente_http.aclose()
            if not pool_readonly_inyectado and contenedor_readonly.pool is not None:
                await contenedor_readonly.pool.close()
                contenedor_readonly.pool = None
            if not pool_inyectado and contenedor.pool is not None:
                await contenedor.pool.close()
                contenedor.pool = None

    def _exigir_jwt_de_admin(request: Request) -> None:
        # Sin tocar la base: el token tiene que ser válido, de un administrador y con `aal2` (segundo factor). Quien
        # solo puso la contraseña (`aal1`) no pasa por una ruta nueva; las de enrolamiento están en la lista propia.
        # Lo que exige la base (que el administrador siga vigente en `platform_admins`) es de cada router.
        try:
            identidad = verificador.verificar(extraer_bearer(request.headers.get("authorization")))
            if not identidad.is_platform_admin:
                raise NoEsPlatformAdmin()
            exigir_mfa(identidad)
        except ErrorAuth as error:
            raise http_desde_error_auth(error) from None
        # Recién con la identidad verificada: un token que no pasa no gasta el cupo de nadie.
        request.app.state.tope_pedidos.contar_sesion(identidad)

    guardia = crear_guardia(
        publicas=RUTAS_PUBLICAS,
        con_autenticacion_propia=RUTAS_CON_AUTENTICACION_PROPIA,
        autenticar=_exigir_jwt_de_admin,
    )
    app = FastAPI(
        title="turnos-saas admin-backend",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        dependencies=[Depends(guardia)],
    )
    cliente = cliente_auth or ClienteSupabaseAuth.desde_config(config)
    deps = DependenciasAdmin(verificador, contenedor.obtener, lambda i: app.state.tope_pedidos.contar_sesion(i))
    app.state.tope_pedidos = TopePorSesion(config.pedidos_limite_sesion, log=_log_tope)
    app.state.dependencias = deps
    app.state.auth = servicios_auth(config, cliente, verificador, verificador_turnstile, contenedor.obtener)
    app.state.config = config
    # Intentos fallidos al confirmar la contraseña actual (cambio de la propia contraseña): por cuenta y por IP.
    app.state.limite_cuenta = LimitadorIntentos(config.login_limite_email, config.login_ventana_seg)
    app.state.limite_cuenta_ip = LimitadorIntentos(config.login_limite_ip, config.login_ventana_seg)
    app.state.obtener_pool = contenedor.obtener
    app.state.obtener_pool_readonly = contenedor_readonly.obtener
    app.state.cliente_auth_admin = cliente_auth_admin
    # Cliente de email (Resend) de los avisos de seguridad: lo crea `main` si hay config. Sin cliente no se avisa.
    app.state.cliente_email = cliente_email

    @app.exception_handler(ErrorSupabaseAuth)
    async def _error_supabase(_request, error: ErrorSupabaseAuth):
        _log.warning("supabase_auth_rechazo", extra={"codigo_error": error.codigo, "estado": error.status_http})
        if isinstance(error, AuthNoDisponible):
            eventos.fallo_integracion("supabase_auth", "no_disponible")
        return respuesta_error(error.status_http, error.codigo, error.mensaje)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, error: StarletteHTTPException):
        # La respuesta es la de siempre (el manejador de FastAPI); además, si es un acceso denegado, queda su evento.
        if es_cuerpo_ilegible(error):
            return respuesta_parametros_invalidos()
        eventos_sesion.acceso_denegado_de_pedido(request, error.status_code, error.detail, incluir_404=False)
        return await http_exception_handler(request, error)

    instalar_validacion(app)

    @app.exception_handler(ErrorDominioAdmin)
    async def _error_dominio(_request, error: ErrorDominioAdmin):
        http = http_desde_error_dominio(error)
        if isinstance(error, FactoresNoDisponibles):
            eventos.fallo_integracion("auth_admin", "factores_no_disponibles")
        elif isinstance(error, SesionesNoCerradas):
            eventos.fallo_integracion("base_de_datos", "sesiones_no_cerradas")
        return JSONResponse(status_code=http.status_code, content={"detail": http.detail})

    async def _servicio_ocupado(_request, error: BaseException):
        # Pool agotado o query colgada: 503 con código estable en vez de 500 (y sin traceback por cada request).
        _log.warning("servicio_ocupado: %s", type(error).__name__)
        eventos.fallo_integracion("base_de_datos", "servicio_ocupado")
        return JSONResponse(status_code=503, content=cuerpo_servicio_ocupado(), headers={"Retry-After": "5"})

    async def _base_no_disponible(_request: Request, error: BaseException):
        # Base caída, conexión cortada o protocolo roto: código estable, nunca el detalle.
        _log.warning(
            "base_no_disponible",
            extra={"error_tipo": type(error).__name__, "sqlstate": getattr(error, "sqlstate", None)},
        )
        eventos.fallo_integracion("base_de_datos", "no_disponible")
        return JSONResponse(
            status_code=503,
            content=cuerpo_error(CODIGO_BASE_NO_DISPONIBLE, MENSAJE_BASE_NO_DISPONIBLE),
            headers={"Retry-After": "5"},
        )

    for clase_error in ERRORES_BASE_NO_DISPONIBLE:
        app.add_exception_handler(clase_error, _base_no_disponible)
    # Los vencimientos del pool son más específicos que `OSError` (`TimeoutError` lo es): Starlette elige el
    # manejador de la clase exacta antes que el de sus bases.
    for clase_error in ERRORES_SERVICIO_OCUPADO:
        app.add_exception_handler(clase_error, _servicio_ocupado)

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

    app.include_router(router_auth)
    app.include_router(router_panel)
    app.include_router(router_visores)
    app.include_router(router_impersonacion)
    app.include_router(router_cuenta)

    # El último en agregarse es el más externo:
    # logs > headers > cabecera de origen > CORS > límite de body > origen/cookie > rutas.
    app.add_middleware(
        MiddlewareSesionCookie,
        origen_permitido=config.admin_origin,
        cookie_acceso=config.cookies_sesion.acceso,
        cookies=config.cookies_sesion,
        al_vencer=cerrar_al_vencer(cliente, verificador),
        config_ip=config.config_ip,
    )
    app.add_middleware(MiddlewareLimiteBody)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[config.admin_origin],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type"],
        expose_headers=["Retry-After"],
    )
    # Más externo que CORS y que todo lo demás, salvo headers de seguridad y logs: el 403 también lleva los headers.
    app.add_middleware(MiddlewareOrigenVerificado, config=config.origen, config_ip=config.config_ip)
    app.add_middleware(MiddlewareHeadersSeguridad)
    app.add_middleware(_LogDePeticiones)
    return app
