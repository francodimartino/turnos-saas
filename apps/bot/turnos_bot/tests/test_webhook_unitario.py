"""Pipeline del webhook de Telegram (§2.6) con pool y Telegram simulados: orden, códigos y efectos."""

import asyncio
import contextlib
import hmac
import io
import json
import uuid
from datetime import datetime, timezone

import httpx
import pytest

from turnos_bot import ContextoMensaje, Despachador, crear_app
from turnos_bot.despachador import TurnoDelAviso
from turnos_bot.modelo_sesion import VERSION_IDENTIDAD, VERSION_SESION, SesionIdentidad
from turnos_bot.tests.conftest import PoolFalso, TelegramFalso, update

RESERVA = uuid.UUID("bbbbbbbb-bbbb-4ccc-8ddd-eeeeeeeeeeee")
INICIO_AVISO = datetime(2030, 3, 4, 13, 0, tzinfo=timezone.utc)  # noqa: UP017
CABECERA = "X-Telegram-Bot-Api-Secret-Token"
RUTA = "/api/bot/telegram/clave-no-secreta"


def montar(pool, handlers=()):
    telegram = TelegramFalso(pool)
    app = crear_app(pool=pool, despachador=Despachador(handlers), cliente_http=telegram.cliente())
    transporte = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transporte, base_url="http://bot"), telegram


async def enviar(cliente, datos_bot, payload, secret=None):
    _, webhook_secret = datos_bot
    return await cliente.post(RUTA, json=payload, headers={CABECERA: secret or webhook_secret})


async def test_orden_exacto_de_cada_request(pool, datos_bot):
    async def handler(ctx: ContextoMensaje) -> bool:
        ctx.responder("hola")
        return True

    cliente, _ = montar(pool, [handler])
    r = await enviar(cliente, datos_bot, update())
    assert r.status_code == 200
    esperado = [
        "resolver_tenant", "begin", "contexto_tenant", "leer_secret_webhook", "estado_tenant", "leer_secret", "dedup",
        "sesion_descartar_o_borrar", "sesion_leer", "commit", "http",
    ]  # fmt: skip
    assert pool.eventos == esperado
    assert pool.contexto == str(pool.tenant_id)


async def test_tenant_desconocido_o_no_activo_responde_401_sin_procesar(datos_bot):
    pool = PoolFalso(None, None)
    llamados = []

    async def handler(ctx):
        llamados.append(1)
        return True

    cliente, telegram = montar(pool, [handler])
    r = await enviar(cliente, datos_bot, update())
    assert r.status_code == 401
    assert pool.eventos == ["resolver_tenant"]  # ni transacción ni contexto ni escritura
    assert llamados == [] and telegram.llamadas == []


@pytest.mark.parametrize("secret", ["i" * 64, "A" * 200])
async def test_secret_erroneo_da_401_con_rollback_y_sin_marca(pool, datos_bot, secret):
    llamados = []

    async def handler(ctx):
        llamados.append(1)
        return True

    cliente, telegram = montar(pool, [handler])
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: secret})
    assert r.status_code == 401
    assert pool.eventos == ["resolver_tenant", "begin", "contexto_tenant", "leer_secret_webhook", "rollback"]
    assert pool.marcas == set() and llamados == [] and telegram.llamadas == []


async def test_sin_cabecera_da_401(pool, datos_bot):
    cliente, _ = montar(pool)
    r = await cliente.post(RUTA, json=update())
    assert r.status_code == 401
    assert "dedup" not in pool.eventos


async def test_integracion_sin_webhook_secret_da_401(pool, datos_bot):
    pool.webhook_secret = None
    cliente, _ = montar(pool)
    r = await enviar(cliente, datos_bot, update())
    assert r.status_code == 401
    assert "dedup" not in pool.eventos


async def test_el_secreto_del_webhook_no_se_lee_del_json_del_token(pool, datos_bot):
    """Un `webhook_secret` dentro del JSON del token (forma vieja) no vale: solo cuenta el guardado aparte."""
    token, webhook = datos_bot
    pool.webhook_secret = None
    pool.secret = json.dumps({"bot_token": token, "webhook_secret": webhook})
    cliente, _ = montar(pool)
    r = await enviar(cliente, datos_bot, update())
    assert r.status_code == 401
    assert "dedup" not in pool.eventos


async def test_el_token_no_se_lee_si_el_secreto_del_webhook_no_coincide(pool, datos_bot):
    cliente, _ = montar(pool)
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: "incorrecto"})
    assert r.status_code == 401
    assert "leer_secret" not in pool.eventos


async def test_la_comparacion_del_header_es_en_tiempo_constante(pool, datos_bot, monkeypatch):
    usadas = []
    original = hmac.compare_digest
    monkeypatch.setattr(hmac, "compare_digest", lambda a, b: usadas.append(1) or original(a, b))
    cliente, _ = montar(pool)
    await enviar(cliente, datos_bot, update())
    assert usadas


async def test_update_duplicado_se_procesa_una_sola_vez(pool, datos_bot):
    llamados = []

    async def handler(ctx):
        llamados.append(ctx.mensaje.update_id)
        ctx.responder("hola")
        return True

    cliente, telegram = montar(pool, [handler])
    assert (await enviar(cliente, datos_bot, update(7))).status_code == 200
    assert (await enviar(cliente, datos_bot, update(7))).status_code == 200
    assert llamados == ["7"]
    assert len(telegram.llamadas) == 1


async def test_excepcion_al_procesar_hace_rollback_de_la_marca_y_la_reentrega_se_reprocesa(pool, datos_bot):
    estado = {"falla": True}
    llamados = []

    async def handler(ctx):
        llamados.append(ctx.mensaje.update_id)
        if estado["falla"]:
            raise RuntimeError("falla simulada")
        ctx.responder("ok")
        return True

    cliente, telegram = montar(pool, [handler])
    r1 = await enviar(cliente, datos_bot, update(9))
    assert r1.status_code == 500
    assert pool.marcas == set() and telegram.llamadas == []
    assert pool.eventos[-1] == "rollback"
    estado["falla"] = False
    r2 = await enviar(cliente, datos_bot, update(9))
    assert r2.status_code == 200
    assert llamados == ["9", "9"] and len(telegram.llamadas) == 1


async def test_las_respuestas_salen_despues_del_commit_al_chat_correcto(pool, datos_bot):
    async def handler(ctx):
        ctx.responder("hola")
        return True

    cliente, telegram = montar(pool, [handler])
    await enviar(cliente, datos_bot, update(usuario=555))
    assert pool.eventos.index("commit") < pool.eventos.index("http")
    llamada = telegram.llamadas[0]
    assert llamada["url"].endswith("/sendMessage")
    assert llamada["cuerpo"]["chat_id"] == "555" and llamada["cuerpo"]["text"] == "hola"


async def test_sin_handler_responde_el_mensaje_por_defecto(pool, datos_bot):
    cliente, telegram = montar(pool)
    await enviar(cliente, datos_bot, update())
    assert len(telegram.llamadas) == 1


async def test_el_despachador_prueba_los_handlers_en_orden(pool, datos_bot):
    orden = []

    async def primero(ctx):
        orden.append("a")
        return False

    async def segundo(ctx):
        orden.append("b")
        return True

    async def tercero(ctx):
        orden.append("c")
        return True

    cliente, _ = montar(pool, [primero, segundo, tercero])
    await enviar(cliente, datos_bot, update())
    assert orden == ["a", "b"]


async def test_update_no_soportado_responde_200_sin_marca(pool, datos_bot):
    cliente, _ = montar(pool)
    r = await enviar(cliente, datos_bot, {"update_id": 3, "edited_message": {"text": "x"}})
    assert r.status_code == 200
    assert "dedup" not in pool.eventos and pool.marcas == set()


async def test_cuerpo_que_no_es_json_responde_200_sin_marca(pool, datos_bot):
    cliente, _ = montar(pool)
    r = await cliente.post(RUTA, content=b"no es json", headers={CABECERA: datos_bot[1]})
    assert r.status_code == 200
    assert "dedup" not in pool.eventos


async def test_la_sesion_se_persiste_y_se_reutiliza(pool, datos_bot):
    async def handler(ctx):
        ctx.sesion.identidad = SesionIdentidad("nombre" if ctx.sesion.identidad else "telefono")
        return True

    cliente, _ = montar(pool, [handler])
    await enviar(cliente, datos_bot, update(1, usuario=42))
    await enviar(cliente, datos_bot, update(2, usuario=42))
    assert pool.sesiones == {
        "42": {"version": VERSION_SESION, "identidad": {"version": VERSION_IDENTIDAD, "paso": "nombre"}}
    }


async def test_terminar_sesion_la_borra(pool, datos_bot):
    async def handler(ctx):
        if ctx.sesion:
            ctx.terminar_sesion()
        else:
            ctx.sesion.identidad = SesionIdentidad("telefono")
        return True

    cliente, _ = montar(pool, [handler])
    await enviar(cliente, datos_bot, update(1, usuario=42))
    assert "42" in pool.sesiones
    await enviar(cliente, datos_bot, update(2, usuario=42))
    assert pool.sesiones == {}


async def test_health_ok_y_falla(pool, datos_bot):
    cliente, _ = montar(pool)
    r = await cliente.get("/health")
    assert r.status_code == 200 and r.json() == {"estado": "ok", "commit": "desconocido"}
    pool.falla_health = True
    r = await cliente.get("/health")
    assert r.status_code == 503 and r.json() == {"estado": "no_disponible", "commit": "desconocido"}
    pool.falla_health = False
    pool.rol = "postgres"
    r = await cliente.get("/health")
    assert r.status_code == 503 and r.json() == {"estado": "no_disponible", "commit": "desconocido"}


@pytest.mark.parametrize("ruta", ["/openapi.json", "/docs", "/redoc"])
async def test_documentacion_apagada(pool, datos_bot, ruta):
    cliente, _ = montar(pool)
    assert (await cliente.get(ruta)).status_code == 404


# Datos fijos y sin colisiones posibles con los dígitos buscados (un uuid4 o un token aleatorio pueden contener
# cualquier secuencia, y el filtro de teléfonos puede tapar un uuid con grupos de solo dígitos).
TENANT_FIJO = uuid.UUID("aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee")
DATOS_BOT_FIJOS = ("111:token-de-prueba-abcdef", "secreto-de-webhook-abcdef-" + "abcdef" * 7)


# Repetido 200 veces: antes fallaba de forma intermitente según el uuid aleatorio del tenant.
@pytest.mark.parametrize("repeticion", range(200))
async def test_logs_json_con_tenant_y_sin_datos_del_cliente(repeticion):
    from turnos_observabilidad import configurar_logging

    token, webhook_secret = DATOS_BOT_FIJOS
    pool = PoolFalso(TENANT_FIJO, json.dumps({"bot_token": token, "webhook_secret": webhook_secret}))
    salida = io.StringIO()
    configurar_logging(stream=salida)
    cliente, _ = montar(pool)
    await enviar(cliente, DATOS_BOT_FIJOS, update(texto="mi dni es 30111222", usuario=987654321))
    lineas = [json.loads(linea) for linea in salida.getvalue().splitlines() if linea.strip()]
    assert any(linea.get("tenant_id") == str(TENANT_FIJO) for linea in lineas)
    # PII: se revisa todo campo del log salvo el timestamp (no puede contener datos del cliente).
    for linea in lineas:
        contenido = json.dumps({k: v for k, v in linea.items() if k != "timestamp"})
        assert "30111222" not in contenido and "987654321" not in contenido
        assert webhook_secret not in contenido


async def test_update_de_un_grupo_responde_200_sin_handler_ni_escritura(pool, datos_bot):
    llamados = []

    async def handler(ctx):
        llamados.append(1)
        return True

    cliente, telegram = montar(pool, [handler])
    grupo = update()
    grupo["message"]["chat"] = {"id": -100, "type": "supergroup"}
    r = await enviar(cliente, datos_bot, grupo)
    assert r.status_code == 200
    assert llamados == [] and telegram.llamadas == []
    assert "dedup" not in pool.eventos and pool.marcas == set()


class PoolVencido:
    """Pool cuyo acquire/consulta vence (timeout del pool): lanza TimeoutError como asyncpg."""

    async def fetchrow(self, sql, *args):
        raise TimeoutError


async def test_pool_vencido_da_503_servicio_ocupado_con_retry_after(datos_bot):
    app = crear_app(pool=PoolVencido(), despachador=Despachador([]))
    transporte = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    cliente = httpx.AsyncClient(transport=transporte, base_url="http://bot")

    r = await enviar(cliente, datos_bot, update())

    assert r.status_code == 503
    assert r.json()["detail"]["codigo"] == "servicio_ocupado"
    assert r.headers["Retry-After"] == "5"


async def test_acquire_vencido_dentro_de_la_transaccion_da_503(pool, datos_bot):
    class PoolAcquireVencido(type(pool)):
        def acquire(self):
            raise TimeoutError

    p = PoolAcquireVencido(pool.tenant_id, pool.secret)
    cliente, _ = montar(p)

    r = await enviar(cliente, datos_bot, update())

    assert r.status_code == 503
    assert r.json()["detail"]["codigo"] == "servicio_ocupado"


# --- outbox de avisos ---------------------------------------------------------------------------------------


def _handler_con_aviso(cliente_id):
    async def handler(ctx: ContextoMensaje) -> bool:
        ctx.responder(
            "Turno confirmado",
            end_customer_id=cliente_id,
            template="reserva_confirmada",
            outbox_turno=TurnoDelAviso(RESERVA, INICIO_AVISO),
        )
        return True

    return handler


async def test_el_aviso_se_encola_antes_del_commit_y_la_fila_se_cierra_tras_el_envio(pool, datos_bot):
    cliente_id = uuid.uuid4()
    cliente, telegram = montar(pool, [_handler_con_aviso(cliente_id)])
    r = await enviar(cliente, datos_bot, update())
    assert r.status_code == 200
    eventos = pool.eventos
    assert eventos.index("outbox_encolar") < eventos.index("commit") < eventos.index("http")
    assert eventos.index("http") < eventos.index("outbox_cerrar")
    (args,) = pool.encolados
    assert args[0] == cliente_id and args[1] == "telegram" and args[2] == "reserva_confirmada"
    assert json.loads(args[3]) == {"booking_id": str(RESERVA), "inicio": INICIO_AVISO.isoformat()}
    assert "Turno confirmado" not in args[3]  # el outbox no guarda el texto
    (cierre,) = pool.cierres
    assert cierre[1] == "sent"
    assert telegram.llamadas


def _ficha(canales, anonimizada=False):
    """La fila que da la base para una ficha con esos canales verificados `(canal, identificador)`."""
    telegrams = [i for c, i in canales if c == "telegram"]
    orden = {"telegram": 0, "whatsapp": 1, "email": 2}
    return {
        "anonimizada": anonimizada,
        "verificados": len(canales),
        "telegrams": len(telegrams),
        "canal_origen": min((c for c, _ in canales), key=orden.__getitem__) if canales else None,
        "identificador_telegram": telegrams[0] if telegrams else None,
    }


async def test_el_aviso_que_encola_el_bot_lleva_origen_bot(pool, datos_bot):
    cliente, _ = montar(pool, [_handler_con_aviso(uuid.uuid4())])
    r = await enviar(cliente, datos_bot, update())
    assert r.status_code == 200
    (args,) = pool.encolados
    assert args[5] == "bot"


@pytest.mark.parametrize(
    "canales",
    [
        [("telegram", "111"), ("email", "a@b.ar")],
        [("telegram", "111"), ("telegram", "222")],
        [("telegram", "111"), ("whatsapp", "549")],
        [("email", "a@b.ar")],
        [("whatsapp", "549"), ("email", "a@b.ar")],
    ],
)
async def test_con_otro_canal_verificado_el_aviso_queda_pending_y_la_respuesta_no_cierra_la_fila(
    pool, datos_bot, canales
):
    pool.ficha = _ficha(canales)
    cliente, telegram = montar(pool, [_handler_con_aviso(uuid.uuid4())])
    r = await enviar(cliente, datos_bot, update())
    assert r.status_code == 200
    ((cliente_id, canal, plantilla, params, demora, _),) = pool.encolados
    assert (canal, plantilla, demora) == ("telegram", "reserva_confirmada", 0)  # canal del mensaje, sin espera
    assert json.loads(params) == {"booking_id": str(RESERVA), "inicio": INICIO_AVISO.isoformat()}
    assert telegram.llamadas  # la respuesta de la conversación sí se envía por el chat
    assert pool.cierres == [] and "outbox_cerrar" not in pool.eventos  # la fila queda pending


async def test_con_un_unico_telegram_el_aviso_se_encola_con_300_segundos_y_se_cierra(pool, datos_bot):
    cliente, _ = montar(pool, [_handler_con_aviso(uuid.uuid4())])
    await enviar(cliente, datos_bot, update())
    ((_, _, _, _, demora, _),) = pool.encolados
    assert demora == 300 and [c[1] for c in pool.cierres] == ["sent"]


@pytest.mark.parametrize(
    "ficha", [_ficha([], anonimizada=True), _ficha([]), None], ids=["anonimizada", "sin_canal", "sin_ficha"]
)
async def test_ficha_anonimizada_o_sin_canal_verificado_no_encola_y_la_respuesta_se_envia(pool, datos_bot, ficha):
    pool.ficha = ficha
    cliente, telegram = montar(pool, [_handler_con_aviso(uuid.uuid4())])
    r = await enviar(cliente, datos_bot, update())
    assert r.status_code == 200 and pool.encolados == [] and pool.cierres == []
    assert telegram.llamadas


async def test_si_el_handler_falla_no_queda_aviso_encolado_y_no_se_envia_nada(pool, datos_bot):
    async def handler(ctx):
        ctx.responder(
            "x", end_customer_id=uuid.uuid4(), template="t", outbox_turno=TurnoDelAviso(RESERVA, INICIO_AVISO)
        )
        raise RuntimeError("falla antes de terminar")

    cliente, telegram = montar(pool, [handler])
    r = await enviar(cliente, datos_bot, update())
    assert r.status_code == 500
    assert pool.encolados == [] and "rollback" in pool.eventos and "commit" not in pool.eventos
    assert telegram.llamadas == []


async def test_si_falla_el_encolado_se_revierte_todo_y_el_canal_reintenta(pool, datos_bot, monkeypatch):
    from turnos_bot import webhook

    async def roto(*a, **k):
        raise RuntimeError("base caída")

    monkeypatch.setattr(webhook, "encolar_aviso_segun_canales", roto)
    cliente, telegram = montar(pool, [_handler_con_aviso(uuid.uuid4())])
    r = await enviar(cliente, datos_bot, update())
    assert r.status_code == 500
    assert "commit" not in pool.eventos and telegram.llamadas == [] and pool.marcas == set()


async def test_respuesta_sin_outbox_turno_no_encola(pool, datos_bot):
    async def handler(ctx):
        ctx.responder("hola", end_customer_id=uuid.uuid4(), template="consulta")
        return True

    cliente, _ = montar(pool, [handler])
    await enviar(cliente, datos_bot, update())
    assert pool.encolados == [] and pool.cierres == []


async def test_si_el_proceso_muere_antes_de_enviar_la_fila_queda_pending(pool, datos_bot):
    """El commit ya dejó la fila en el outbox; si la tarea de envío se cancela nadie la cierra."""

    def muere(request):
        raise asyncio.CancelledError

    app = crear_app(
        pool=pool,
        despachador=Despachador([_handler_con_aviso(uuid.uuid4())]),
        cliente_http=httpx.AsyncClient(transport=httpx.MockTransport(muere)),
    )
    cliente = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://bot"
    )
    with contextlib.suppress(asyncio.CancelledError):
        await enviar(cliente, datos_bot, update())
    assert len(pool.encolados) == 1 and "commit" in pool.eventos
    assert pool.cierres == []


async def test_health_devuelve_el_commit_desplegado_y_ningun_otro_dato(pool, datos_bot, monkeypatch):
    monkeypatch.setenv("RENDER_GIT_COMMIT", "0123456789abcdef0123456789abcdef01234567")
    cliente, _ = montar(pool)
    r = await cliente.get("/health")
    assert r.status_code == 200
    assert r.json() == {"estado": "ok", "commit": "0123456789abcdef0123456789abcdef01234567"}
    pool.falla_health = True
    r = await cliente.get("/health")
    assert r.status_code == 503
    assert r.json() == {"estado": "no_disponible", "commit": "0123456789abcdef0123456789abcdef01234567"}


async def test_health_con_una_variable_invalida_dice_desconocido(pool, datos_bot, monkeypatch):
    monkeypatch.setenv("RENDER_GIT_COMMIT", "ver-datos-internos-no-es-un-sha")
    cliente, _ = montar(pool)
    r = await cliente.get("/health")
    assert r.status_code == 200 and r.json() == {"estado": "ok", "commit": "desconocido"}
    assert "datos-internos" not in r.text
