"""Fábrica de la app FastAPI del web-backend, el servicio público de la web de reservas (ARCHITECTURE.md §2.12, §3).

`crear_app` recibe todo lo externo (config, pool, reloj) para poder probarla con piezas
simuladas; `web_backend.main:crear_app_desde_entorno` es la fábrica de producción
(`uvicorn web_backend.main:crear_app_desde_entorno --factory`).

Es lo más expuesto del sistema, así que: ningún endpoint devuelve un 500 con detalle (todo error tiene código y
estado), `/docs`, `/redoc` y `/openapi.json` están apagados, CORS admite un único origen (con credenciales, por la
cookie de sesión), todo método que escribe exige ese mismo `Origin` (`MiddlewareOrigen`), y el servicio entra a la base
con el rol `web_reservas`, de mínimo privilegio.

Cada pedido lleva un `request_id` propio y el servicio emite eventos de seguridad (`web_backend.eventos`) con la clave
de `WEB_CLAVE_HMAC`; los rechazos que son un acceso denegado se emiten en el manejador de errores, una vez por pedido.

Los clientes de las llamadas externas (Turnstile y Resend) se crean una vez, con sus plazos explícitos, al armar la app
y se cierran con ella.
"""

import asyncio
import logging
import time
import uuid
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from platform_tenancy import crear_pool, cuerpo_servicio_ocupado
from starlette.exceptions import HTTPException as StarletteHTTPException
from turnos_email import ClienteEmail
from turnos_http import SaludOut, SondeoCacheado, crear_guardia, cuerpo_error, cuerpo_salud
from turnos_observabilidad import (
    apagar_registro_de_accesos,
    configurar_clave_eventos,
    configurar_logging,
    contexto_log,
    fijar_id_de_pedido,
    iniciar_sentry,
    nuevo_id_de_pedido,
)
from turnos_proteccion_login import LimitadorIntentos, PedidosSimultaneos, VerificadorTurnstile
from turnos_seguridad_http import MiddlewareHeadersSeguridad, MiddlewareLimiteBody, MiddlewareOrigenVerificado
from turnos_sesion import MiddlewareOrigen

from web_backend import eventos
from web_backend.config import Config
from web_backend.contrato import declarar_cuerpos
from web_backend.datos_propios import MAX_CAMBIOS_DE_DATOS_HORA
from web_backend.dependencias import (
    CLAVE_TENANT_EN_SCOPE,
    ESPERA_POR_LUGAR_SEG,
    MAX_PEDIDOS_EN_FILA_IP,
    MAX_PEDIDOS_SIMULTANEOS_IP,
    MiddlewarePedidoEnCurso,
)
from web_backend.entrada import MiddlewareLargoUrl, MiddlewarePlazoDelCuerpo, MiddlewareSinCuerpoEnLecturas
from web_backend.errores_db import ERRORES_BASE_NO_DISPONIBLE, ERRORES_SERVICIO_OCUPADO
from web_backend.rutas_acceso import router as router_acceso
from web_backend.rutas_cambios import router as router_cambios
from web_backend.rutas_datos import router as router_datos
from web_backend.rutas_enlace import router as router_enlace
from web_backend.rutas_espera import router as router_espera
from web_backend.rutas_negocio import router as router_negocio
from web_backend.rutas_reportes import router as router_reportes
from web_backend.rutas_reservas import router as router_reservas

SERVICIO = "web-backend"

# Denegar por defecto (ARCHITECTURE.md §5.4.3.2): toda ruta responde 401 salvo estas, que son una lista explícita y
# cerrada de lo que una persona anónima puede hacer, y las que verifican la sesión por su cuenta (más abajo).
RUTAS_PUBLICAS = frozenset(
    {
        ("GET", "/health"),
        ("GET", "/negocios/{slug}"),
        ("GET", "/negocios/{slug}/huecos"),
        ("POST", "/negocios/{slug}/codigos"),
        ("POST", "/negocios/{slug}/sesion"),
        ("POST", "/negocios/{slug}/reportes"),
        # Con el enlace de un aviso de hueco solo se lee: tomarlo exige sesión.
        ("POST", "/negocios/{slug}/aviso-hueco"),
        # El enlace privado de un turno: la credencial es el token del cuerpo, con tope por IP (`rutas_enlace`).
        ("POST", "/negocios/{slug}/enlace-turno"),
        ("POST", "/negocios/{slug}/enlace-turno/confirmar"),
        ("POST", "/negocios/{slug}/enlace-turno/cancelar"),
        ("POST", "/negocios/{slug}/enlace-turno/horarios"),
        ("POST", "/negocios/{slug}/enlace-turno/mover"),
    }
)
# Las rutas de la persona con sesión comprueban la cookie ellas mismas, contra la base y el negocio de la ruta, y
# responden con más detalle que el guardia (404 del negocio, borrado de la cookie, evento de acceso denegado).
RUTAS_CON_AUTENTICACION_PROPIA = frozenset(
    {
        ("GET", "/negocios/{slug}/sesion"),
        ("POST", "/negocios/{slug}/sesion/cerrar"),
        ("POST", "/negocios/{slug}/sesion/reautenticar"),
        ("POST", "/negocios/{slug}/reservas"),
        ("GET", "/negocios/{slug}/mis-turnos"),
        ("POST", "/negocios/{slug}/reservas/{reserva_id}/cancelar"),
        ("POST", "/negocios/{slug}/reservas/{reserva_id}/mover"),
        ("GET", "/negocios/{slug}/reservas/{reserva_id}/huecos"),
        ("GET", "/negocios/{slug}/mis-datos"),
        ("DELETE", "/negocios/{slug}/mis-datos"),
        ("POST", "/negocios/{slug}/lista-espera"),
        ("GET", "/negocios/{slug}/lista-espera"),
        ("DELETE", "/negocios/{slug}/lista-espera/{pedido_id}"),
        ("POST", "/negocios/{slug}/aviso-hueco/confirmar"),
        ("PATCH", "/negocios/{slug}/mis-datos"),
        ("POST", "/negocios/{slug}/mis-datos/email/codigos"),
        ("POST", "/negocios/{slug}/mis-datos/email"),
    }
)


# Sin `autenticar`: una ruta que no está en las dos listas responde siempre 401. Una cookie con el prefijo de sesión no
# prueba nada (cualquiera puede mandar `web_sesion_x=1`): la sesión solo se comprueba contra la base y el negocio.
_guardia = crear_guardia(
    publicas=RUTAS_PUBLICAS,
    con_autenticacion_propia=RUTAS_CON_AUTENTICACION_PROPIA,
)
TIMEOUT_HEALTH_SEG = 3.0
CODIGO_BASE_NO_DISPONIBLE = "base_no_disponible"
MENSAJE_BASE_NO_DISPONIBLE = "El servicio no está disponible. Reintentá en unos segundos."
_log = logging.getLogger("web_backend")

# Mensaje genérico por estado para los errores de enrutamiento que FastAPI levanta sin código propio.
_ERRORES_GENERICOS = {
    404: ("no_encontrado", "El recurso no existe."),
    405: ("metodo_no_permitido", "Este recurso no admite ese método."),
}


def _ahora() -> datetime:
    return datetime.now(timezone.utc)  # noqa: UP017 - datetime.UTC no existe en Python 3.10


# Los rechazos que son un acceso denegado: (estado, código) -> (recurso, motivo). El 404 `no_encontrado` cuenta solo en
# las rutas de un turno propio: ahí es el turno de otra persona (o uno que no existe, que se responde igual).
_ACCESOS_DENEGADOS = {
    (401, "sesion_invalida"): (eventos.RECURSO_SESION, "sesion_invalida"),
    (403, "requiere_codigo_reciente"): (eventos.RECURSO_DATOS_PROPIOS, "requiere_codigo_reciente"),
    (404, "no_encontrado"): (eventos.RECURSO_RESERVA, "turno_ajeno_o_inexistente"),
}


def _evento_de_acceso_denegado(request: Request, estado: int, codigo: str) -> None:
    """Emite `acceso_denegado` (una vez: un pedido termina en una sola excepción) si el rechazo lo es."""
    regla = _ACCESOS_DENEGADOS.get((estado, codigo))
    if regla is None or request.scope.get(eventos.CLAVE_SIN_EVENTO_DE_DENEGACION):
        return
    recurso, motivo = regla
    reserva_id = request.path_params.get("reserva_id")
    if estado == 404 and reserva_id is None:
        return
    # El id sale del camino del pedido, o sea de quien lo manda: `emitir_evento_seguridad` descarta el evento entero si
    # no es un uuid, así que acá solo se pasa cuando lo es.
    try:
        recurso_id = None if reserva_id is None else uuid.UUID(str(reserva_id))
    except ValueError:
        recurso_id = None
    eventos.acceso_denegado(
        request.scope.get(CLAVE_TENANT_EN_SCOPE),
        recurso=recurso,
        motivo=motivo,
        ficha_id=request.scope.get(eventos.CLAVE_ACTOR_EN_SCOPE),
        recurso_id=recurso_id,
    )


class _ContenedorPool:
    """Referencia al pool de `web_reservas`; se llena al arrancar (o al construir, si se inyecta)."""

    def __init__(self, pool: Any = None):
        self.pool = pool


class _LogDePeticiones:
    """ASGI puro: un log JSON por request (método, ruta, estado, duración). Sin query, cookies, headers ni cuerpos."""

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
            # Todo evento de seguridad de este pedido lleva el mismo `request_id`.
            with fijar_id_de_pedido(nuevo_id_de_pedido()):
                await self.app(scope, receive, _send)
        finally:
            # La ruta deja en el scope el negocio ya resuelto; sin negocio, el log no lleva `tenant_id`.
            with contexto_log(tenant_id=scope.get(CLAVE_TENANT_EN_SCOPE)):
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
    pool: Any = None,
    reloj: Callable[[], datetime] = _ahora,
    configurar_observabilidad: bool = True,
    turnstile: Any = None,
    cliente_email: Any = None,
) -> FastAPI:
    apagar_registro_de_accesos()
    configurar_clave_eventos(config.clave_hmac)
    if configurar_observabilidad:
        configurar_logging()
        # Los cuerpos de los pedidos llevan email, código y token de captcha: no viajan a Sentry.
        iniciar_sentry(
            config.sentry_dsn, SERVICIO, cuerpos_de_pedidos=False, cabecera_secreta=config.origen.para_sentry
        )

    contenedor = _ContenedorPool(pool)
    pool_inyectado = pool is not None
    # Los clientes de las llamadas externas viven lo que la app: uno solo para todos los pedidos.
    turnstile_propio = turnstile is None
    correo_propio = cliente_email is None
    if turnstile is None:
        turnstile = VerificadorTurnstile(
            config.turnstile_secret,
            reutilizar_cliente=True,
            hostname_esperado=config.turnstile_hostname,
            validar_action=bool(config.turnstile_hostname),
        )
    if cliente_email is None:
        cliente_email = ClienteEmail(config.email)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if not pool_inyectado:
            contenedor.pool = await crear_pool(
                config.database_url, servicio="web", statement_cache_size=config.statement_cache_size
            )
        try:
            yield
        finally:
            if turnstile_propio:
                await turnstile.cerrar()
            if correo_propio:
                await cliente_email.cerrar()
            if not pool_inyectado and contenedor.pool is not None:
                await contenedor.pool.close()
                contenedor.pool = None

    # Sin `redirect_slashes`: la barra final sería un 307 fuera de la forma única; es un 404 como cualquier otro.
    app = FastAPI(
        title="turnos-saas web-backend",
        dependencies=[Depends(_guardia)],
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        redirect_slashes=False,
    )
    app.state.config = config
    app.state.pool = contenedor
    app.state.reloj = reloj
    app.state.turnstile = turnstile
    app.state.cliente_email = cliente_email
    app.state.pedidos_simultaneos = PedidosSimultaneos(
        MAX_PEDIDOS_SIMULTANEOS_IP, espera_seg=ESPERA_POR_LUGAR_SEG, max_en_fila=MAX_PEDIDOS_EN_FILA_IP
    )
    app.state.tope_cambios_de_datos = LimitadorIntentos(MAX_CAMBIOS_DE_DATOS_HORA, 3600)

    def _parametros_invalidos(campos: list[str]) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=cuerpo_error("parametros_invalidos", "Los parámetros del pedido no son válidos.", campos=campos),
        )

    @app.exception_handler(RequestValidationError)
    async def _validacion(_request: Request, error: RequestValidationError):
        # Solo los nombres de los parámetros con problema: el error de pydantic suele citar el valor recibido.
        campos: list[str] = []
        for e in error.errors():
            nombre = str(e["loc"][-1]) if e["loc"] else "pedido"
            if nombre not in campos:
                campos.append(nombre)
        return _parametros_invalidos(campos)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, error: StarletteHTTPException):
        detalle = error.detail
        if isinstance(detalle, dict) and "codigo" in detalle:
            _evento_de_acceso_denegado(request, error.status_code, str(detalle["codigo"]))
            return JSONResponse(status_code=error.status_code, content={"detail": detalle}, headers=error.headers)
        if error.status_code == 400:
            # FastAPI responde 400 cuando el cuerpo no se puede leer (por ejemplo, bytes que no son UTF-8): es un cuerpo
            # inválido como cualquier otro. El 400 de este servicio es solo `turnstile_invalido`, que lleva código.
            return _parametros_invalidos(["pedido"])
        codigo, mensaje = _ERRORES_GENERICOS.get(
            error.status_code, ("solicitud_invalida", "La solicitud no es válida.")
        )
        return JSONResponse(status_code=error.status_code, content=cuerpo_error(codigo, mensaje), headers=error.headers)

    async def _servicio_ocupado(_request: Request, error: BaseException):
        # Pool agotado o query colgada: 503 con código estable y sin traceback por cada request.
        _log.warning("servicio_ocupado", extra={"error_tipo": type(error).__name__})
        eventos.fallo_integracion(_request.scope.get(CLAVE_TENANT_EN_SCOPE), "base_de_datos", "servicio_ocupado")
        return JSONResponse(status_code=503, content=cuerpo_servicio_ocupado(), headers={"Retry-After": "5"})

    async def _base_no_disponible(_request: Request, error: BaseException):
        # Base caída, conexión cortada o rol sin permiso: el cliente recibe un código estable, nunca el detalle.
        _log.warning(
            "base_no_disponible",
            extra={"error_tipo": type(error).__name__, "sqlstate": getattr(error, "sqlstate", None)},
        )
        eventos.fallo_integracion(_request.scope.get(CLAVE_TENANT_EN_SCOPE), "base_de_datos", "no_disponible")
        return JSONResponse(
            status_code=503,
            content=cuerpo_error(CODIGO_BASE_NO_DISPONIBLE, MENSAJE_BASE_NO_DISPONIBLE),
            headers={"Retry-After": "5"},
        )

    for clase_error in ERRORES_BASE_NO_DISPONIBLE:
        app.add_exception_handler(clase_error, _base_no_disponible)
    # Los vencimientos del pool son más específicos que `OSError` (el `TimeoutError` lo es): Starlette elige el
    # manejador de la clase exacta antes que el de sus bases.
    for clase_error in ERRORES_SERVICIO_OCUPADO:
        app.add_exception_handler(clase_error, _servicio_ocupado)

    sondeo_salud = SondeoCacheado()

    @app.get("/health", response_model=SaludOut, responses={503: {"model": SaludOut}})
    async def health():
        """200 solo si el servicio responde y Postgres contesta; 503 sin detalles internos en cualquier otro caso."""
        try:
            if contenedor.pool is None:
                raise RuntimeError("pool sin inicializar")
            await sondeo_salud.ejecutar(lambda: asyncio.wait_for(_ping(contenedor.pool), timeout=TIMEOUT_HEALTH_SEG))
        except Exception as error:
            # WARNING conciso y sin traceback: con la base caída sería un error por cada sondeo del balanceador.
            _log.warning("health_fallido", extra={"error_tipo": type(error).__name__})
            return JSONResponse(status_code=503, content=cuerpo_salud("no_disponible"))
        return cuerpo_salud("ok")

    declarar_cuerpos(app)
    app.include_router(router_negocio)
    app.include_router(router_acceso)
    app.include_router(router_reservas)
    app.include_router(router_cambios)
    app.include_router(router_datos)
    app.include_router(router_enlace)
    app.include_router(router_espera)
    app.include_router(router_reportes)

    # El último en agregarse es el más externo:
    # logs > headers > cabecera de origen > CORS > límite de body > origen > cuerpo en lecturas > URL > plazo del cuerpo
    # > pedido en curso > rutas.
    app.add_middleware(MiddlewarePedidoEnCurso)
    app.add_middleware(MiddlewarePlazoDelCuerpo)
    app.add_middleware(MiddlewareLargoUrl)
    app.add_middleware(MiddlewareSinCuerpoEnLecturas)
    app.add_middleware(MiddlewareOrigen, origen_permitido=config.web_origin, config_ip=config.ip)
    app.add_middleware(MiddlewareLimiteBody, limite_bytes=config.max_body_bytes)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[config.web_origin],
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Idempotency-Key"],  # la reserva manda Idempotency-Key
        expose_headers=["Retry-After", "Date"],  # 429: cuánto esperar; Date: la web corrige el reloj del navegador
        allow_credentials=True,  # la sesión viaja en una cookie
    )
    # Más externo que CORS y que todo lo demás, salvo headers de seguridad y logs: el 403 también lleva los headers.
    app.add_middleware(MiddlewareOrigenVerificado, config=config.origen, config_ip=config.ip)
    app.add_middleware(MiddlewareHeadersSeguridad)
    app.add_middleware(_LogDePeticiones)
    return app
