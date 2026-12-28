"""Webhook de Telegram: `POST /api/bot/telegram/{webhook_key}` (ARCHITECTURE.md §2.6, §3.7).

Orden de cada request (no se altera: cada paso depende del anterior):

1. `resolve_inbound_tenant('telegram', webhook_key)`: solo devuelve tenants `active`. Si no devuelve nada,
   200 y se descarta (para que Telegram no reintente). Es previo al contexto de tenant, por eso va por el pool
   sin transacción: la función es `SECURITY DEFINER` y no toca datos de tenant.
2. `tenant_tx`: abre la transacción y fija `app.current_tenant_id` con `set local`.
3. `get_integration_webhook_secret(integration_id)` y comparación en tiempo constante del header
   `X-Telegram-Bot-Api-Secret-Token`: si no coincide, 401 y rollback (no queda ninguna marca). Solo después se lee
   el token del bot con `get_integration_secret(integration_id)`: el secreto del webhook se guarda aparte del token
   y solo el bot puede leerlo.
4. El update se valida contra un esquema (`platform_notifications.esquema_telegram`): vacío, ilegible, con tipos
   erróneos o sin campos requeridos se descarta con 200, sin marca y registrado (`motivo=payload_invalido`), nunca con
   500; los campos de más se ignoran.
5. Deduplicación: `insert into inbound_messages ... on conflict do nothing`; si no insertó, ya se procesó: 200.
6. Se procesa en la MISMA transacción que la marca: si algo falla, el rollback borra la marca, se responde 500
   y la reentrega del canal se reprocesa.
7. Las respuestas se envían después del commit (como `BackgroundTasks`, con reintentos y registro). Los avisos de
   turno (`Respuesta.outbox_turno`) se encolan antes del commit en `notification_outbox`. Si la ficha tiene como
   único canal verificado un Telegram, el envío cierra la fila (`sent`/`failed`); si el proceso muere antes de
   cerrarla, queda `pending` y la envía el servicio enviador. Con cualquier otro canal verificado (email, WhatsApp
   o un segundo Telegram) la respuesta igual se envía por el chat, pero la fila no se cierra: queda `pending` con
   primer intento inmediato y la envía el servicio enviador por todos los canales verificados, también por el Telegram
   de la ficha (la respuesta de la conversación no queda registrada en `entregas`). Sin canal verificado o con la
   ficha anonimizada no se encola.

Secreto del webhook: debe tener de 64 a 256 caracteres (`A-Za-z0-9_-`). La carga del panel rechaza uno más corto y, si
aparece uno más corto guardado, el paso 3 lo trata como credencial inválida y responde 401.

Base caída o saturada: el pool agotado o una consulta colgada dan 503 `servicio_ocupado`; una base caída o una
conexión rota, 503 `base_no_disponible`. Los dos llevan `Retry-After: 5`, no dejan marca de deduplicación (la
transacción se revirtió) y el canal reentrega el update; nunca un 500 por eso. Si falla la lectura de la anticipación
máxima del negocio la respuesta es igual un 503 con el código `anticipacion_maxima_no_disponible`.
"""

import dataclasses
import hmac
import json
import logging
import uuid
from typing import Any

import asyncpg
import sentry_sdk
from fastapi import APIRouter, BackgroundTasks, Request, Response
from fastapi.responses import JSONResponse
from platform_notifications import (
    BASE_URL_OFICIAL,
    CompletadorOutboxFuncion,
    EnvioPedido,
    MensajeEntrante,
    RegistradorFuncion,
    RegistradorIntentos,
    TelegramAdapter,
    UpdateInvalido,
    programar_envio,
)
from platform_secrets import AccesoSecretoDenegado, Secreto, crear_almacen
from platform_tenancy import ERRORES_SERVICIO_OCUPADO, cuerpo_servicio_ocupado, tenant_tx
from turnos_dominio import encolar_aviso_segun_canales
from turnos_dominio import limites as lim
from turnos_http import cuerpo_error
from turnos_observabilidad import contexto_log

from turnos_bot import eventos
from turnos_bot.compartido import falla_de_la_base
from turnos_bot.despachador import ContextoMensaje, Despachador, Recursos, Respuesta
from turnos_bot.modelo_sesion import SesionBot
from turnos_bot.sesiones import borrar_sesion, guardar_sesion, leer_sesion

logger = logging.getLogger("bot.webhook")

CANAL = "telegram"
CABECERA_SECRET = "X-Telegram-Bot-Api-Secret-Token"  # noqa: S105 - nombre de una cabecera HTTP, no un secreto

CODIGO_BASE_NO_DISPONIBLE = "base_no_disponible"
MENSAJE_BASE_NO_DISPONIBLE = "El servicio no está disponible. Reintentá en unos segundos."
# Base caída, conexión cortada, recursos agotados o servidor interviniendo (por clase de SQLSTATE, como el admin): el
# canal reintenta igual que con un 500, pero la respuesta lleva un código estable y nunca el detalle de la falla.
# Cualquier otro error es un defecto y sigue siendo un 500.
ERRORES_BASE_NO_DISPONIBLE: tuple[type[Exception], ...] = (
    asyncpg.InterfaceError,
    asyncpg.PostgresConnectionError,
    asyncpg.InsufficientResourcesError,
    asyncpg.OperatorInterventionError,
    OSError,
)

# Largo mínimo del secreto del webhook: uno más corto se trata como credencial inválida (401), no se acepta.
LARGO_MINIMO_SECRETO_WEBHOOK = 64

_RESOLVER = "select tenant_id, integration_id from public.resolve_inbound_tenant('telegram', $1)"
# `on conflict do nothing` no necesita SELECT sobre la tabla (bot_service solo tiene INSERT): el resultado
# del comando dice si insertó ("INSERT 0 1") o ya estaba ("INSERT 0 0").
_MARCAR = (
    "insert into public.inbound_messages (tenant_id, channel, external_message_id) "
    "values ($1, 'telegram', $2) on conflict do nothing"
)

router = APIRouter()


class _NoAutorizado(Exception):
    """El secret del header no coincide (o la integración no tiene uno): 401 y rollback. `motivo` es el del evento."""

    def __init__(self, motivo: str):
        super().__init__(motivo)
        self.motivo = motivo


class _RegistradorNulo(RegistradorIntentos):
    """Envío sin fila en `notifications_log`: la respuesta aún no está ligada a un end_customer."""

    async def registrar(self, **_: Any) -> uuid.UUID:
        return uuid.uuid4()


def _token_del_bot(valor: str | None) -> Secreto | None:
    """El `bot_token` del JSON de la integración, o `None` si no tiene la forma esperada."""
    if valor is None:
        return None
    try:
        datos = json.loads(valor)
    except ValueError:
        return None
    if not isinstance(datos, dict):
        return None
    token = datos.get("bot_token")
    if not (isinstance(token, str) and token):
        return None
    return Secreto(token)


def _secreto_del_webhook(valor: Secreto | None) -> Secreto | None:
    """El secreto del webhook guardado aparte, o `None` si falta o es más corto que el mínimo."""
    if valor is None or len(valor.revelar()) < LARGO_MINIMO_SECRETO_WEBHOOK:
        return None
    return valor


def _coincide(recibido: str | None, esperado: Secreto) -> bool:
    # compare_digest sobre bytes: tiempo constante e indiferente a caracteres no ASCII del header.
    return hmac.compare_digest((recibido or "").encode("utf-8"), esperado.revelar().encode("utf-8"))


async def _encolar_aviso(conn: Any, ctx: ContextoMensaje, respuesta: Respuesta) -> Respuesta:
    """Encola en el outbox el aviso de un turno, en la MISMA transacción que el cambio (rollback = sin aviso).

    Solo las respuestas que piden `outbox_turno` (confirmación, cancelación o movimiento de un turno); las
    conversacionales no se encolan.
    Con un único canal verificado, un Telegram, la respuesta lleva el id de la fila y su envío la cierra. Con
    cualquier otro canal verificado la respuesta igual se envía por el chat (es la contestación de la conversación),
    pero sin id de fila: la fila queda `pending` y no se cierra. Ficha anonimizada o sin canal verificado: no se
    encola y la respuesta se envía igual.
    """
    if respuesta.outbox_turno is None or respuesta.end_customer_id is None or respuesta.template is None:
        return respuesta
    aviso = await encolar_aviso_segun_canales(
        conn,
        end_customer_id=respuesta.end_customer_id,
        plantilla=respuesta.template,
        booking_id=respuesta.outbox_turno.booking_id,
        inicio=respuesta.outbox_turno.inicio,
        canal_origen=ctx.mensaje.canal,
        origen="bot",
    )
    return dataclasses.replace(respuesta, outbox_id=aviso.outbox_id if aviso.envio_inmediato else None)


async def _procesar(
    conn: Any, tenant_id: uuid.UUID, mensaje: MensajeEntrante, despachador: Despachador
) -> ContextoMensaje:
    sesion = await leer_sesion(conn, tenant_id, mensaje.canal, mensaje.usuario_id)
    ctx = ContextoMensaje(conn, tenant_id, mensaje, SesionBot() if sesion is None else sesion.copia())
    await despachador.despachar(ctx)
    ctx.respuestas = [await _encolar_aviso(conn, ctx, r) for r in ctx.respuestas]
    if ctx.descartar_sesion or (not ctx.sesion and sesion is not None):
        await borrar_sesion(conn, tenant_id, mensaje.canal, mensaje.usuario_id)
    elif ctx.sesion or sesion is not None:
        # También se guarda si no cambió: cada mensaje renueva la actividad (vence a la hora sin mensajes).
        await guardar_sesion(conn, tenant_id, mensaje.canal, mensaje.usuario_id, ctx.sesion)
    return ctx


async def _confirmar_callback(adapter: TelegramAdapter, callback_id: str) -> None:
    """Quita el 'cargando' del botón. Es cosmético: si falla no se reintenta ni afecta lo ya procesado."""
    try:
        await adapter.responder_callback(callback_id)
    except Exception:  # noqa: BLE001
        logger.warning("callback_sin_confirmar")


async def _correr_posteriores(recursos: Recursos, acciones: list) -> None:
    """Acciones pedidas por los handlers para después del commit. Una falla no afecta a las demás ni al 200."""
    for accion in acciones:
        try:
            await accion(recursos)
        except Exception as error:  # noqa: BLE001 - ya hay commit: no se puede revertir ni reintentar el webhook
            logger.exception("error_en_accion_posterior")
            sentry_sdk.capture_exception(error)


async def _leer_json(request: Request) -> Any:
    """El cuerpo decodificado, o `None` si no es JSON legible (vacío, bytes inválidos o anidado que desborda el
    parser: `RecursionError` no es un `ValueError`)."""
    try:
        return json.loads(await request.body())
    except (ValueError, RecursionError):
        return None


def _enviar_respuestas(
    tareas: BackgroundTasks, pool: Any, tenant_id: uuid.UUID, adapter: TelegramAdapter, respuestas: list[Respuesta]
) -> None:
    directo = RegistradorFuncion(lambda: tenant_tx(pool, tenant_id))
    outbox = CompletadorOutboxFuncion(lambda: tenant_tx(pool, tenant_id))
    for r in respuestas:
        registrador = directo if r.end_customer_id is not None else _RegistradorNulo()
        pedido = EnvioPedido(
            end_customer_id=r.end_customer_id or uuid.UUID(int=0),
            destinatario=r.destinatario,
            texto=r.texto,
            template=r.template,
            botones=r.botones,
            outbox_id=r.outbox_id,
        )
        programar_envio(tareas.add_task, adapter, registrador, pedido, outbox=outbox)


def _base_url_telegram(estado) -> str:
    """Base de la Bot API decidida al arrancar (`app.state.base_url_telegram`); sin ella, la oficial."""
    return getattr(estado, "base_url_telegram", None) or BASE_URL_OFICIAL


@router.post("/api/bot/telegram/{webhook_key}")
async def webhook_telegram(webhook_key: str, request: Request, tareas: BackgroundTasks) -> Response:
    estado = request.app.state
    pool, despachador = estado.pool, estado.despachador
    try:
        resuelto = await pool.fetchrow(_RESOLVER, webhook_key)
        if resuelto is None:
            logger.info("update_descartado", extra={"motivo": "tenant_no_activo_o_desconocido"})
            eventos.acceso_denegado(None, eventos.MOTIVO_CLAVE_DESCONOCIDA)
            return Response(status_code=200)
        tenant_id, integration_id = resuelto["tenant_id"], resuelto["integration_id"]
        with contexto_log(tenant_id=str(tenant_id), actor_type="bot"):
            respuestas: list[Respuesta] = []
            posteriores: list = []
            adapter = None
            try:
                async with tenant_tx(pool, tenant_id) as conn:
                    almacen = crear_almacen(conn)
                    try:
                        esperado = _secreto_del_webhook(await almacen.obtener_secreto_webhook(integration_id))
                    except AccesoSecretoDenegado:
                        raise _NoAutorizado(eventos.MOTIVO_CREDENCIAL_INVALIDA) from None
                    if esperado is None:
                        logger.error("credencial_de_integracion_invalida")
                        raise _NoAutorizado(eventos.MOTIVO_CREDENCIAL_INVALIDA)
                    if not _coincide(request.headers.get(CABECERA_SECRET), esperado):
                        raise _NoAutorizado(eventos.MOTIVO_SECRET_INVALIDO)
                    # El token solo se lee con el secreto del webhook ya verificado.
                    try:
                        valor = await almacen.obtener(integration_id)
                    except AccesoSecretoDenegado:
                        raise _NoAutorizado(eventos.MOTIVO_CREDENCIAL_INVALIDA) from None
                    token = _token_del_bot(None if valor is None else valor.revelar())
                    if token is None:
                        logger.error("credencial_de_integracion_invalida")
                        raise _NoAutorizado(eventos.MOTIVO_CREDENCIAL_INVALIDA)
                    try:
                        mensaje = TelegramAdapter.parsear_update(await _leer_json(request))
                    except UpdateInvalido as invalido:
                        # Telegram reintentaría para siempre un cuerpo que no va a cambiar: 200, sin marca y sin
                        # contenido en el registro (solo el camino de los campos con problema).
                        logger.warning(
                            "update_descartado",
                            extra={"motivo": "payload_invalido", "campos_invalidos": invalido.campos},
                        )
                        return Response(status_code=200)
                    if mensaje is None or not mensaje.update_id:
                        logger.info("update_descartado", extra={"motivo": "no_soportado"})
                        return Response(status_code=200)
                    insertado = await conn.execute(_MARCAR, tenant_id, mensaje.update_id)
                    if insertado != "INSERT 0 1":
                        logger.info("update_duplicado", extra={"update_id": mensaje.update_id})
                        return Response(status_code=200)
                    ctx = await _procesar(conn, tenant_id, mensaje, despachador)
                    respuestas, posteriores = ctx.respuestas, ctx.posteriores
                    adapter = TelegramAdapter(token, estado.cliente_http, base_url=_base_url_telegram(estado))
            except _NoAutorizado as no_autorizado:
                logger.warning("secret_invalido")
                eventos.acceso_denegado(tenant_id, no_autorizado.motivo)
                return Response(status_code=401)
            logger.info("update_procesado", extra={"update_id": mensaje.update_id, "respuestas": len(respuestas)})
            # Ya hay commit: recién ahora se responde al cliente final.
            if adapter is not None and mensaje.callback_id:
                tareas.add_task(_confirmar_callback, adapter, mensaje.callback_id)
            if adapter is not None and respuestas:
                _enviar_respuestas(tareas, pool, tenant_id, adapter, respuestas)
            if posteriores:
                recursos = Recursos(
                    pool,
                    estado.cliente_http,
                    getattr(estado, "fabrica_calendario", None),
                    _base_url_telegram(estado),
                )
                tareas.add_task(_correr_posteriores, recursos, posteriores)
            return Response(status_code=200)
    except ERRORES_SERVICIO_OCUPADO as error:
        # Pool agotado o query colgada: 503 con código estable y Retry-After (como dashboard y admin). La
        # transacción ya se revirtió, así que el canal puede reintentar sin que quede marca de deduplicación.
        logger.warning("servicio_ocupado: %s", type(error).__name__)
        eventos.fallo_integracion(None, "base_de_datos", "servicio_ocupado")
        return JSONResponse(cuerpo_servicio_ocupado(), status_code=503, headers={"Retry-After": "5"})
    except lim.AnticipacionMaximaNoDisponible as error:
        if not falla_de_la_base(error):
            raise  # no se espera: el flujo responde "negocio inexistente" sin salir de la transacción
        # Falló la lectura del límite (la transacción quedó abortada, no se contesta por chat): 503 reintentable.
        logger.warning("anticipacion_maxima_no_disponible", extra={"error_tipo": type(error.__cause__).__name__})
        eventos.fallo_integracion(None, "base_de_datos", "no_disponible")
        return JSONResponse(
            cuerpo_error(lim.CODIGO_ANTICIPACION_NO_DISPONIBLE, MENSAJE_BASE_NO_DISPONIBLE),
            status_code=503,
            headers={"Retry-After": "5"},
        )
    except ERRORES_BASE_NO_DISPONIBLE as error:
        logger.warning(
            "base_no_disponible",
            extra={"error_tipo": type(error).__name__, "sqlstate": getattr(error, "sqlstate", None)},
        )
        eventos.fallo_integracion(None, "base_de_datos", "no_disponible")
        return JSONResponse(
            cuerpo_error(CODIGO_BASE_NO_DISPONIBLE, MENSAJE_BASE_NO_DISPONIBLE),
            status_code=503,
            headers={"Retry-After": "5"},
        )
    except Exception as error:  # noqa: BLE001 - 500 para que el canal reintente; la marca ya se revirtió
        logger.exception("error_procesando_update")
        sentry_sdk.capture_exception(error)
        return JSONResponse({"detail": "error interno"}, status_code=500)
