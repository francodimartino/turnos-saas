"""Aplicación FastAPI del bot: rutas, `/health`, logs JSON y Sentry sin PII (§6.1, §6.2, §6.3)."""

import asyncio
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from platform_tenancy import crear_pool
from turnos_http import SondeoCacheado, crear_guardia, cuerpo_salud
from turnos_observabilidad import (
    configurar_clave_eventos,
    configurar_logging,
    fijar_id_de_pedido,
    iniciar_sentry,
    nuevo_id_de_pedido,
)
from turnos_seguridad_http import (
    ConfigOrigen,
    MiddlewareHeadersSeguridad,
    MiddlewareLimiteBody,
    MiddlewareOrigenVerificado,
)

from turnos_bot.compartido import crear_cliente_http
from turnos_bot.config import (
    SERVICIO,
    base_url_telegram_desde_entorno,
    clave_eventos_desde_entorno,
    dsn_desde_entorno,
    dsn_sentry_desde_entorno,
    origen_desde_entorno,
    verificar_rol,
)
from turnos_bot.consultas import mostrar_menu_principal
from turnos_bot.despachador import Despachador
from turnos_bot.flujos import handlers_por_defecto
from turnos_bot.identidad.calendario import fabrica_calendario_desde_entorno
from turnos_bot.limite_chat import LimitePorChat
from turnos_bot.preautenticacion import Preautenticacion
from turnos_bot.webhook import CABECERA_SECRET, router

TIMEOUT_HEALTH_SEG = 3.0

# Denegar por defecto (ARCHITECTURE.md §5.4.3.2): el bot no tiene sesiones; toda ruta que no esté en estas listas
# responde 401. El webhook se autentica con el secreto de la integración (cabecera de Telegram), que verifica el
# propio endpoint.
RUTAS_PUBLICAS = frozenset({("GET", "/health")})
RUTAS_CON_AUTENTICACION_PROPIA = frozenset({("POST", "/api/bot/telegram/{webhook_key}")})
_guardia = crear_guardia(publicas=RUTAS_PUBLICAS, con_autenticacion_propia=RUTAS_CON_AUTENTICACION_PROPIA)
_log = logging.getLogger("turnos_bot")


class _IdDePedido:
    """ASGI puro: todo evento de seguridad de un pedido lleva el mismo `request_id` (un uuid del servicio)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        with fijar_id_de_pedido(nuevo_id_de_pedido()):
            await self.app(scope, receive, send)


def iniciar_sentry_del_bot(origen: ConfigOrigen | None = None) -> bool:
    """Sentry del bot: sin el cuerpo del update (es el mensaje del cliente), sin la cabecera del secreto del webhook,
    cuyo valor es distinto en cada tenant y por eso se quita por nombre, y sin la cabecera de origen de Cloudflare."""
    return iniciar_sentry(
        dsn_sentry_desde_entorno(),
        SERVICIO,
        cuerpos_de_pedidos=False,
        cabecera_secreta=None if origen is None else origen.para_sentry,
        cabeceras_ocultas=(CABECERA_SECRET,),
    )


def crear_app(
    *,
    pool: Any = None,
    despachador: Despachador | None = None,
    cliente_http: httpx.AsyncClient | None = None,
    fabrica_calendario: Callable[[Any, Any], Any] | None = None,
    base_url_telegram: str | None = None,
    config_origen: ConfigOrigen | None = None,
) -> FastAPI:
    """Sin `pool`, lo crea al arrancar desde `BOT_DATABASE_URL` (que tiene que ser del rol `bot_service`).

    Sin `config_origen`, la cabecera de origen de Cloudflare se lee del entorno (`ORIGEN_CABECERA_NOMBRE` y
    `ORIGEN_CABECERA_SECRETO`); sin ellas el servicio no arranca."""
    origen = origen_desde_entorno() if config_origen is None else config_origen

    @asynccontextmanager
    async def ciclo_de_vida(app: FastAPI):
        configurar_logging()
        iniciar_sentry_del_bot(origen)
        if http_propio and app.state.cliente_http.is_closed:  # la app arranca de nuevo tras un apagado
            app.state.cliente_http = crear_cliente_http(app.state.base_url_telegram)
        propio = app.state.pool is None
        if propio:
            # statement_cache_size=0: compatible con el pooler de Supabase en modo transacción (§4.3).
            app.state.pool = await crear_pool(dsn_desde_entorno(), statement_cache_size=0, servicio="bot")
        try:
            await verificar_rol(app.state.pool)
            yield
        finally:
            if propio:
                await app.state.pool.close()
                app.state.pool = None
            if http_propio:
                await app.state.cliente_http.aclose()

    configurar_clave_eventos(clave_eventos_desde_entorno())
    app = FastAPI(
        title="turnos-bot",
        lifespan=ciclo_de_vida,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        dependencies=[Depends(_guardia)],
    )
    app.state.pool = pool
    app.state.preautenticacion = Preautenticacion()
    app.state.limite_chat = LimitePorChat()
    app.state.despachador = despachador or Despachador(handlers_por_defecto(), por_defecto=mostrar_menu_principal)
    # La configuración de Google se lee y valida acá, una sola vez; las operaciones de Calendar la reutilizan.
    # Sin las variables queda la fábrica deshabilitada (Calendar apagado). En tests se inyecta una simulada.
    app.state.fabrica_calendario = fabrica_calendario or fabrica_calendario_desde_entorno()
    # Igual con la base de la Bot API: se valida acá y el webhook la entrega al adapter y a las acciones posteriores.
    app.state.base_url_telegram = base_url_telegram or base_url_telegram_desde_entorno()
    # El cliente HTTP de producción se arma acá, una sola vez y por `TransporteSeguro`: una base de Telegram de
    # loopback en producción hace fallar el arranque (`ConfigInvalida`) y no cada envío. Lo cierra el lifespan.
    http_propio = cliente_http is None
    app.state.cliente_http = crear_cliente_http(app.state.base_url_telegram) if http_propio else cliente_http
    app.include_router(router)
    # Más externo = último agregado: headers de seguridad > límite de body (un update de Telegram pesa pocos KB).
    app.add_middleware(MiddlewareLimiteBody)
    # Sin la cabecera secreta que agrega Cloudflare, 403 antes de leer el cuerpo y de tocar la base (`/health` exento).
    app.add_middleware(MiddlewareOrigenVerificado, config=origen)
    app.add_middleware(MiddlewareHeadersSeguridad)
    app.add_middleware(_IdDePedido)

    sondeo_salud = SondeoCacheado()

    @app.get("/health")
    async def health(request: Request) -> JSONResponse:
        """200 solo si hay conexión a la base y es del rol `bot_service`; si no, 503 (UptimeRobot, §6.2)."""
        try:
            await sondeo_salud.ejecutar(
                lambda: asyncio.wait_for(verificar_rol(request.app.state.pool), timeout=TIMEOUT_HEALTH_SEG)
            )
        except Exception as error:  # noqa: BLE001 - cualquier falla (base caída o congelada, rol equivocado) es "no sano"
            _log.warning("health_fallido: %s", type(error).__name__)
            return JSONResponse(cuerpo_salud("no_disponible"), status_code=503)
        return JSONResponse(cuerpo_salud("ok"))

    return app
