"""El enviador contra Postgres real, conectado como el rol `enviador`, con Telegram y el email simulados.

Lo que acá se prueba y no se puede probar con una base falsa: el reclamo con SKIP LOCKED y arriendo (dos instancias,
no reciben la misma fila), lo que devuelve `resolve_outbox_delivery`, el registro por canal en
`entregas` y su CHECK de tamaño, el aislamiento entre tenants y que el rol `enviador` alcanza con sus grants exactos.
"""

import asyncio
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

import httpx
import pytest
from platform_calendar import ConfigGoogle
from platform_notifications import BACKOFF_POR_DEFECTO
from platform_secrets import crear_almacen

from enviador_app.bucle import Enviador
from enviador_app.procesador import MAX_DESTINATARIOS_POR_FILA, ProcesadorOutbox
from enviador_app.tests.soporte import CorreoSimulado, GoogleSimulado, Reportes, error_email, sin_espera

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

UTC = timezone.utc  # noqa: UP017
INICIO = datetime.fromisoformat("2031-03-01T10:00:00+00:00")


class PoolDeUnaConexion:
    """Pool de tamaño 1 sobre la conexión del rol `enviador`: las filas corren en paralelo y se turnan."""

    def __init__(self, conn):
        self._conn = conn
        self._turno = asyncio.Lock()

    @asynccontextmanager
    async def acquire(self):
        async with self._turno:
            yield self._conn


class BotApi:
    """Bot API simulada: cada pedido guarda el token (va en la URL) y el chat; los `rechazar` dan un 5xx."""

    def __init__(self, fallar_con=None):
        self.pedidos = []
        self.fallar_con = fallar_con  # estado HTTP para todos los pedidos, o None
        self.cliente = httpx.AsyncClient(transport=httpx.MockTransport(self._responder))

    def _responder(self, req):
        cuerpo = json.loads(req.content)
        token = str(req.url).split("/bot", 1)[1].split("/", 1)[0]
        self.pedidos.append((token, cuerpo["chat_id"]))
        if self.fallar_con is not None:
            return httpx.Response(self.fallar_con, json={"ok": False, "error_code": self.fallar_con})
        return httpx.Response(200, json={"ok": True})


def _enviador(conn, bot, correo, *, lote=50, max_intentos=5, http=None, google=None):
    pool = PoolDeUnaConexion(conn)
    proc = ProcesadorOutbox(
        pool,
        cliente_http=http or bot.cliente,
        google=google,
        cliente_email=correo,
        base_url_telegram="https://api.telegram.org",
        backoff=BACKOFF_POR_DEFECTO,
        esperar=sin_espera,
        max_intentos=max_intentos,
        reintento_seg=300,
        reportar=Reportes(),
    )
    return Enviador(
        pool,
        proc,
        lote=lote,
        concurrencia=5,
        arriendo_seg=300,
        max_intentos=max_intentos,
        plazo_fila_seg=30.0,
        plazo_apagado_seg=2.0,
        intervalo_seg=1.0,
        espera_maxima_seg=2.0,
        reportar=Reportes(),
    )


@pytest.fixture
async def negocios(db_superuser, conectar_como):
    """Fábrica de negocios con un turno, un cliente con Telegram y email verificados y el bot del negocio."""
    tenants: list[uuid.UUID] = []

    async def crear(*, bot=True, estado="active") -> dict:
        d: dict[str, Any] = {k: uuid.uuid4() for k in ("tenant", "prof", "servicio", "cliente", "booking")}
        sufijo = uuid.uuid4().hex[:10]
        d.update(
            chat=f"chat-{sufijo}", correo=f"cliente-{sufijo}@ejemplo.test", token=f"{_numero_al_azar()}:tok-{sufijo}"
        )
        tenants.append(d["tenant"])
        await db_superuser.execute(
            "insert into public.tenants (id, name, slug) values ($1, 'E', $2)", d["tenant"], f"it-env-{sufijo}"
        )
        await db_superuser.execute(
            "insert into public.professionals (id, tenant_id, name) values ($1, $2, 'P')", d["prof"], d["tenant"]
        )
        await db_superuser.execute(
            "insert into public.services (id, tenant_id, name, duration_minutes, price) values ($1, $2, 'S', 30, 10)",
            d["servicio"],
            d["tenant"],
        )
        await db_superuser.execute(
            "insert into public.end_customers (id, tenant_id) values ($1, $2)",
            d["cliente"],
            d["tenant"],
        )
        for canal, identificador in (("telegram", d["chat"]), ("email", d["correo"])):
            await db_superuser.execute(
                "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
                "values ($1, $2, $3, $4, now()) on conflict do nothing",
                d["tenant"],
                d["cliente"],
                canal,
                identificador,
            )
        await db_superuser.execute(
            "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
            "status) values ($1, $2, $3, $4, $5, tstzrange($6::timestamptz, $6::timestamptz + interval '30 minutes'), "
            "'confirmed')",
            d["booking"],
            d["tenant"],
            d["cliente"],
            d["servicio"],
            d["prof"],
            INICIO,
        )
        if bot:
            admin = await conectar_como("platform_admin")
            await crear_almacen(admin).guardar(
                d["tenant"],
                "telegram_bot",
                {"webhook_key": f"it-{uuid.uuid4()}"},
                json.dumps({"bot_token": d["token"]}),
            )
        if estado != "active":
            await db_superuser.execute("update public.tenants set status = $2 where id = $1", d["tenant"], estado)
        return d

    try:
        yield crear
    finally:
        if tenants:
            async with db_superuser.transaction():
                await db_superuser.execute("set local session_replication_role = replica")
                await db_superuser.execute("delete from public.audit_log where tenant_id = any($1::uuid[])", tenants)
                secretos = await db_superuser.fetch(
                    "select secret_id from public.tenant_integrations where tenant_id = any($1::uuid[]) "
                    "and secret_id is not null",
                    tenants,
                )
                await db_superuser.execute(
                    "delete from public.tenant_integrations where tenant_id = any($1::uuid[])", tenants
                )
                await db_superuser.execute(
                    "delete from vault.secrets where id = any($1::uuid[])", [f["secret_id"] for f in secretos]
                )
                for tabla in (
                    "avisos_negocio_config",
                    "tenant_users",
                    "notification_outbox",
                    "notifications_log",
                    "bookings",
                    "canales_cliente",
                    "end_customers",
                    "services",
                    "professionals",
                ):
                    await db_superuser.execute(f"delete from public.{tabla} where tenant_id = any($1::uuid[])", tenants)
                await db_superuser.execute("delete from public.tenants where id = any($1::uuid[])", tenants)


def _numero_al_azar() -> int:
    return uuid.uuid4().int % 10**9


async def _encolar(db, d, template="turno_confirmado", *, demora=timedelta(minutes=1)):
    """Una fila `pending` ya vencida para el cliente del negocio `d`."""
    return await db.fetchval(
        "insert into public.notification_outbox "
        "(tenant_id, end_customer_id, channel, template, params, next_attempt_at) "
        "values ($1, $2, 'telegram', $3, jsonb_build_object('booking_id', $4::text, 'inicio', $5::text), "
        "now() - $6::interval) returning id",
        d["tenant"],
        d["cliente"],
        template,
        str(d["booking"]),
        INICIO.isoformat(),
        demora,
    )


async def _fila(db, id_):
    return await db.fetchrow(
        "select status, attempts, last_error, entregas::text as entregas, next_attempt_at > now() as en_el_futuro "
        "from public.notification_outbox where id = $1",
        id_,
    )


async def test_envia_a_los_dos_negocios_con_su_propio_token_y_registra_cada_uno_en_lo_suyo(
    conectar_como, db_superuser, negocios
):
    a, b = await negocios(), await negocios()
    ids = {d["tenant"]: await _encolar(db_superuser, d) for d in (a, b)}
    bot, correo = BotApi(), CorreoSimulado()
    env = _enviador(await conectar_como("enviador"), bot, correo)
    await env.ciclo(asyncio.Event())

    assert sorted(bot.pedidos) == sorted([(a["token"], a["chat"]), (b["token"], b["chat"])])  # cada uno, con su token
    assert sorted(d for d, _, _ in correo.enviados) == sorted([a["correo"], b["correo"]])
    for d in (a, b):
        fila = await _fila(db_superuser, ids[d["tenant"]])
        assert fila["status"] == "sent" and fila["attempts"] == 1
        assert fila["entregas"].count('"sent"') == 2
        assert d["chat"] not in fila["entregas"] and d["correo"] not in fila["entregas"]  # claves, nunca el destino
    # `notifications_log`: dos registros por negocio (telegram y email), cada uno en su tenant y de su cliente
    registros = await db_superuser.fetch(
        "select tenant_id, end_customer_id, channel, status from public.notifications_log "
        "where tenant_id = any($1::uuid[])",
        [a["tenant"], b["tenant"]],
    )
    assert sorted((r["tenant_id"], r["channel"], r["status"]) for r in registros) == sorted(
        (d["tenant"], canal, "sent") for d in (a, b) for canal in ("telegram", "email")
    )
    assert {(r["tenant_id"], r["end_customer_id"]) for r in registros} == {
        (a["tenant"], a["cliente"]),
        (b["tenant"], b["cliente"]),
    }
    assert env.contadores.por_canal == {"telegram": {"sent": 2, "failed": 0}, "email": {"sent": 2, "failed": 0}}


async def test_la_instancia_que_perdio_el_arriendo_no_cierra_ni_registra_sobre_la_fila_que_otra_reclamo(
    conectar_como, db_superuser, negocios
):
    d = await negocios()
    id_ = await _encolar(db_superuser, d)
    clave = "cc:" + str(
        await db_superuser.fetchval(
            "select id from public.canales_cliente where tenant_id = $1 and canal = 'telegram'", d["tenant"]
        )
    )
    lenta, activa = await conectar_como("enviador"), await conectar_como("enviador")

    async def en_tenant(conn, sql, *args):
        async with conn.transaction():
            await conn.execute("select set_config('app.current_tenant_id', $1, true)", str(d["tenant"]))
            return await conn.fetchval(sql, *args)

    reclamo_lento = [
        f for f in await lenta.fetch("select * from public.claim_notification_outbox(50, 30, 5)") if f["id"] == id_
    ]
    assert [f["attempts"] for f in reclamo_lento] == [1]
    await db_superuser.execute(
        "update public.notification_outbox set next_attempt_at = now() - interval '1 second' where id = $1", id_
    )
    reclamo_activo = [
        f for f in await activa.fetch("select * from public.claim_notification_outbox(50, 30, 5)") if f["id"] == id_
    ]
    assert [f["attempts"] for f in reclamo_activo] == [2]

    # la instancia lenta despierta: ni registra el canal ni cierra la fila, y no cambia nada
    antes = await _fila(db_superuser, id_)
    registrar = "select public.registrar_entrega_reclamada($1, $2, $3, $4, null)"
    cerrar = "select public.cerrar_outbox_reclamado($1, $2, $3, null, null)"
    assert await en_tenant(lenta, registrar, id_, 1, clave, "failed") is False
    assert await en_tenant(lenta, cerrar, id_, 1, "sent") is False
    assert await en_tenant(lenta, cerrar, id_, 1, "failed") is False
    despues = await _fila(db_superuser, id_)
    assert despues["status"] == "pending" and despues["entregas"] == antes["entregas"] == "{}"
    assert despues["attempts"] == 2

    # un `sent` tardio si queda registrado (solo evita que la instancia vigente lo reenvie) y no cambia la fila
    assert await en_tenant(lenta, registrar, id_, 1, clave, "sent") is True
    tardia = await _fila(db_superuser, id_)
    assert tardia["status"] == "pending" and tardia["attempts"] == 2 and tardia["entregas"].count('"sent"') == 1

    # quien tiene el reclamo vigente sí escribe; un token inventado (futuro) tampoco
    assert await en_tenant(activa, cerrar, id_, 3, "sent") is False
    assert await en_tenant(activa, registrar, id_, 2, clave, "sent") is False  # ya figura entregado: no se pisa
    assert await en_tenant(activa, cerrar, id_, 2, "sent") is True
    assert (await _fila(db_superuser, id_))["status"] == "sent"


async def test_dos_instancias_no_envian_la_misma_fila(conectar_como, db_superuser, negocios):
    d = await negocios()
    ids = {await _encolar(db_superuser, d) for _ in range(6)}
    bot, correo = BotApi(), CorreoSimulado()
    uno = _enviador(await conectar_como("enviador"), bot, correo, lote=3)
    otro = _enviador(await conectar_como("enviador"), bot, correo, lote=3)
    await asyncio.gather(uno.ciclo(asyncio.Event()), otro.ciclo(asyncio.Event()))

    assert uno.contadores.reclamadas + otro.contadores.reclamadas == 6  # lo reclamado por una no lo recibe la otra
    assert len(bot.pedidos) == 6 and len(correo.enviados) == 6  # una vez por fila y por canal
    estados = await db_superuser.fetch(
        "select status, attempts from public.notification_outbox where id = any($1)", list(ids)
    )
    assert {(f["status"], f["attempts"]) for f in estados} == {("sent", 1)}


async def test_dos_instancias_del_enviador_no_se_reparten_la_misma_fila(conectar_como, db_superuser, negocios):
    """El arriendo decide quién envía: la instancia que reclama primero se queda con la fila."""
    d = await negocios()
    primera = await _encolar(db_superuser, d)
    otra_instancia = await conectar_como("enviador")
    bot, correo = BotApi(), CorreoSimulado()
    env = _enviador(await conectar_como("enviador"), bot, correo)

    reclamadas = await otra_instancia.fetch("select id from public.claim_notification_outbox(50, 300, 5)")
    assert primera in {f["id"] for f in reclamadas}
    await env.ciclo(asyncio.Event())
    assert bot.pedidos == [] and correo.enviados == []  # arrendada por la otra instancia: no la toca

    segunda = await _encolar(db_superuser, d)
    await env.ciclo(asyncio.Event())  # la reclama el enviador
    assert [t for t, _ in bot.pedidos] == [d["token"]] and (await _fila(db_superuser, segunda))["status"] == "sent"
    assert segunda not in {
        f["id"] for f in await otra_instancia.fetch("select id from public.claim_notification_outbox(50, 300, 5)")
    }


async def test_el_telegram_ya_registrado_no_se_repite_y_solo_sale_el_email(conectar_como, db_superuser, negocios):
    d = await negocios()
    id_ = await _encolar(db_superuser, d)
    clave = "cc:" + str(
        await db_superuser.fetchval(
            "select id from public.canales_cliente where tenant_id = $1 and canal = 'telegram'", d["tenant"]
        )
    )
    previo = await conectar_como("enviador")
    async with previo.transaction():
        await previo.execute("select set_config('app.current_tenant_id', $1, true)", str(d["tenant"]))
        assert await previo.fetchval("select public.registrar_entrega_reclamada($1, 0, $2, 'sent', null)", id_, clave)
    bot, correo = BotApi(), CorreoSimulado()
    await _enviador(await conectar_como("enviador"), bot, correo).ciclo(asyncio.Event())
    assert bot.pedidos == [] and [x for x, _, _ in correo.enviados] == [d["correo"]]
    assert (await _fila(db_superuser, id_))["status"] == "sent"


async def test_un_fallo_transitorio_reprograma_y_el_reintento_solo_repite_lo_que_no_salio(
    conectar_como, db_superuser, negocios
):
    d = await negocios()
    id_ = await _encolar(db_superuser, d)
    bot = BotApi(fallar_con=503)
    correo = CorreoSimulado()
    env = _enviador(await conectar_como("enviador"), bot, correo)
    await env.ciclo(asyncio.Event())
    fila = await _fila(db_superuser, id_)
    assert fila["status"] == "pending" and fila["attempts"] == 1 and fila["en_el_futuro"]
    assert fila["last_error"].startswith("telegram: ") and len(correo.enviados) == 1
    assert len(bot.pedidos) == 1 + len(BACKOFF_POR_DEFECTO)

    await db_superuser.execute("update public.notification_outbox set next_attempt_at = now() where id = $1", id_)
    bot.fallar_con = None
    await env.ciclo(asyncio.Event())
    fila = await _fila(db_superuser, id_)
    assert fila["status"] == "sent" and fila["attempts"] == 2
    assert len(correo.enviados) == 1  # el email que ya salió no se repite
    assert len(bot.pedidos) == 2 + len(BACKOFF_POR_DEFECTO)
    assert fila["entregas"].count('"sent"') == 2


async def test_un_fallo_que_no_cede_se_reintenta_hasta_agotar_los_intentos_y_la_fila_queda_failed_sin_frenar_a_otras(
    conectar_como, db_superuser, negocios
):
    """De punta a punta: reprograma mientras quedan intentos, cierra `failed` al agotarlos y no la vuelve a reclamar."""
    d, otro = await negocios(), await negocios()
    caida = await _encolar(db_superuser, d)
    bot, correo = BotApi(fallar_con=503), CorreoSimulado(error_siempre=error_email(503))
    env = _enviador(await conectar_como("enviador"), bot, correo, max_intentos=3)

    estados = []
    for _ in range(3):
        await env.ciclo(asyncio.Event())
        fila = await _fila(db_superuser, caida)
        estados.append((fila["status"], fila["attempts"]))
        await db_superuser.execute("update public.notification_outbox set next_attempt_at = now() where id = $1", caida)
    assert estados == [("pending", 1), ("pending", 2), ("failed", 3)]
    cerrada = await _fila(db_superuser, caida)
    assert cerrada["last_error"] and "telegram: " in cerrada["last_error"]

    pedidos_antes, correos_antes = len(bot.pedidos), len(correo.enviados)
    await env.ciclo(asyncio.Event())  # una fila `failed` no vuelve a la cola
    assert (len(bot.pedidos), len(correo.enviados)) == (pedidos_antes, correos_antes)
    assert (await _fila(db_superuser, caida))["status"] == "failed"

    nueva = await _encolar(db_superuser, otro)  # el problema de una fila no frena a las demás
    bot.fallar_con, correo.error_siempre = None, None
    await env.ciclo(asyncio.Event())
    assert (await _fila(db_superuser, nueva))["status"] == "sent"


async def test_un_canal_permanente_no_se_reintenta_y_el_otro_se_recupera(conectar_como, db_superuser, negocios):
    d = await negocios()
    id_ = await _encolar(db_superuser, d)
    bot = BotApi(fallar_con=403)
    correo = CorreoSimulado(error_siempre=error_email(503))
    env = _enviador(await conectar_como("enviador"), bot, correo)
    await env.ciclo(asyncio.Event())
    fila = await _fila(db_superuser, id_)
    assert fila["status"] == "pending" and '"error": "http_403"' in fila["entregas"]
    assert len(bot.pedidos) == 1  # el 403 es permanente: un solo pedido

    await db_superuser.execute("update public.notification_outbox set next_attempt_at = now() where id = $1", id_)
    correo.error_siempre = None
    await env.ciclo(asyncio.Event())
    fila = await _fila(db_superuser, id_)
    assert fila["status"] == "sent" and fila["attempts"] == 2
    assert len(bot.pedidos) == 1 and len(correo.enviados) == 1 + len(BACKOFF_POR_DEFECTO) + 1
    fallos_en_el_log = await db_superuser.fetchval(
        "select count(*) from public.notifications_log where tenant_id = $1 and channel = 'telegram' "
        "and status = 'failed'",
        d["tenant"],
    )
    assert fallos_en_el_log == 1


async def test_una_fila_que_agota_los_reclamos_con_un_canal_entregado_se_cierra_sent(
    conectar_como, db_superuser, negocios
):
    """El proceso murió en el último reclamo antes de cerrar la fila: la base no la deja `failed` si algo salió."""
    d = await negocios()
    con_entrega, sin_entrega = await _encolar(db_superuser, d), await _encolar(db_superuser, d)
    clave = "cc:" + str(
        await db_superuser.fetchval(
            "select id from public.canales_cliente where tenant_id = $1 and canal = 'telegram'", d["tenant"]
        )
    )
    await db_superuser.execute(
        "update public.notification_outbox set attempts = 5, entregas = jsonb_build_object($2::text, "
        "jsonb_build_object('estado', 'sent', 'error', null, 'at', now())) where id = $1",
        con_entrega,
        clave,
    )
    await db_superuser.execute("update public.notification_outbox set attempts = 5 where id = $1", sin_entrega)
    bot, correo = BotApi(), CorreoSimulado()
    await _enviador(await conectar_como("enviador"), bot, correo).ciclo(asyncio.Event())
    assert bot.pedidos == [] and correo.enviados == []
    ok, mal = await _fila(db_superuser, con_entrega), await _fila(db_superuser, sin_entrega)
    assert (ok["status"], ok["last_error"]) == ("sent", "intentos agotados con entrega parcial")
    assert (mal["status"], mal["last_error"]) == ("failed", "intentos agotados sin confirmacion de envio")


async def test_sin_destinatarios_o_con_el_negocio_inactivo_la_fila_se_cierra_failed_sin_enviar(
    conectar_como, db_superuser, negocios
):
    suspendido = await negocios(estado="suspended")
    anonimizado = await negocios()
    await db_superuser.execute(
        "update public.end_customers set deleted_at = now() where id = $1", anonimizado["cliente"]
    )
    ids = {
        "suspendido": await _encolar(db_superuser, suspendido),
        "anonimizado": await _encolar(db_superuser, anonimizado),
    }
    bot, correo = BotApi(), CorreoSimulado()
    env = _enviador(await conectar_como("enviador"), bot, correo)
    await env.ciclo(asyncio.Event())
    assert bot.pedidos == [] and correo.enviados == []
    assert (await _fila(db_superuser, ids["suspendido"]))["last_error"] == "tenant_inactivo"
    assert (await _fila(db_superuser, ids["anonimizado"]))["last_error"] == "cliente_sin_destinatario"
    assert env.contadores.descartadas == 2 and env.contadores.fallos == 0


async def _encolar_con_params(db, d, params_json: str, template="turno_confirmado"):
    """Una fila `pending` ya vencida con los `params` tal cual (para probar payloads que el sistema no escribiría)."""
    return await db.fetchval(
        "insert into public.notification_outbox "
        "(tenant_id, end_customer_id, channel, template, params, next_attempt_at) "
        "values ($1, $2, 'telegram', $3, $4::jsonb, now() - interval '1 minute') returning id",
        d["tenant"],
        d["cliente"],
        template,
        params_json,
    )


async def test_un_payload_invalido_va_a_failed_sin_gastar_reintentos_y_no_frena_al_resto_de_la_cola(
    conectar_como, db_superuser, negocios
):
    a, b = await negocios(), await negocios()
    validos = {"booking_id": str(a["booking"]), "inicio": INICIO.isoformat()}
    invalidos = {
        "vacio": "{}",
        "booking_id_numerico": json.dumps({"booking_id": 5, "inicio": INICIO.isoformat()}),
        "inicio_de_otro_tipo": json.dumps({"booking_id": str(a["booking"]), "inicio": ["x"]}),
        "inicio_sin_zona": json.dumps({"booking_id": str(a["booking"]), "inicio": "2031-03-01T10:00:00"}),
        "enorme": json.dumps({"booking_id": "x" * 3900}),  # entra en el CHECK de 4000 caracteres de la tabla
    }
    ids_invalidos = {k: await _encolar_con_params(db_superuser, a, v) for k, v in invalidos.items()}
    id_bueno = await _encolar_con_params(db_superuser, b, json.dumps(validos | {"booking_id": str(b["booking"])}))
    id_con_extras = await _encolar_con_params(
        db_superuser, a, json.dumps(validos | {"campo_nuevo": {"x": [1]}, "relleno": "y" * 3000})
    )

    bot, correo = BotApi(), CorreoSimulado()
    env = _enviador(await conectar_como("enviador"), bot, correo)
    await env.ciclo(asyncio.Event())

    for nombre, id_ in ids_invalidos.items():
        fila = await _fila(db_superuser, id_)
        # `failed` en la primera pasada: un solo reclamo y un motivo fijo, sin ningún dato del payload
        assert (fila["status"], fila["attempts"], fila["last_error"]) == ("failed", 1, "payload_invalido"), nombre
    for id_ in (id_bueno, id_con_extras):
        assert (await _fila(db_superuser, id_))["status"] == "sent"
    # a la cola le llegaron exactamente los avisos de las filas válidas
    assert sorted(bot.pedidos) == sorted([(b["token"], b["chat"]), (a["token"], a["chat"])])
    assert env.contadores.descartadas == len(invalidos) and env.contadores.fallos == 0

    # una segunda pasada no vuelve a tocar las filas cerradas
    bot.pedidos.clear()
    await env.ciclo(asyncio.Event())
    assert bot.pedidos == []
    for id_ in ids_invalidos.values():
        assert (await _fila(db_superuser, id_))["attempts"] == 1


async def test_una_sincronizacion_de_calendar_sin_booking_id_va_a_failed_sin_tocar_google(
    conectar_como, db_superuser, negocios
):
    d = await negocios()
    id_ = await db_superuser.fetchval(
        "insert into public.notification_outbox (tenant_id, destino, template, params, next_attempt_at) "
        "values ($1, 'negocio', 'sincronizacion_calendar', '{\"booking_id\": \"no-es-un-uuid\"}'::jsonb, "
        "now() - interval '1 minute') returning id",
        d["tenant"],
    )
    bot, correo = BotApi(), CorreoSimulado()
    env = _enviador(await conectar_como("enviador"), bot, correo)
    await env.ciclo(asyncio.Event())
    fila = await _fila(db_superuser, id_)
    assert (fila["status"], fila["attempts"], fila["last_error"]) == ("failed", 1, "payload_invalido")
    assert bot.pedidos == [] and correo.enviados == []


async def _negocio_con_personal(db, d, cuantos):
    await db.execute(
        "insert into public.tenant_users (id, tenant_id, pending_invite_email, aceptada_at) "
        "select gen_random_uuid(), $1, 'personal-' || g || '-' || $2 || '@negocio.test', now() "
        "from generate_series(1, $3) g",
        d["tenant"],
        d["tenant"].hex[:8],
        cuantos,
    )
    # Un aviso al negocio lleva datos del turno: solo llega a quien puede verlos y aprobarlos.
    await db.execute(
        "insert into public.tenant_user_permissions (tenant_id, tenant_user_id, permission_key) "
        "select u.tenant_id, u.id, p from public.tenant_users u "
        "cross join unnest(array['view_bookings', 'approve_bookings']) p "
        "where u.tenant_id = $1 and not u.is_owner on conflict do nothing",
        d["tenant"],
    )
    await db.execute(
        "insert into public.avisos_negocio_config (tenant_id, tenant_user_id) "
        "select tenant_id, id from public.tenant_users where tenant_id = $1",
        d["tenant"],
    )


async def _encolar_negocio(db, d, template="aviso_negocio_reserva"):
    return await db.fetchval(
        "insert into public.notification_outbox (tenant_id, destino, template, params, next_attempt_at) "
        "values ($1, 'negocio', $2, jsonb_build_object('booking_id', $3::text, 'inicio', $4::text), "
        "now() - interval '1 minute') returning id",
        d["tenant"],
        template,
        str(d["booking"]),
        INICIO.isoformat(),
    )


async def test_un_aviso_al_negocio_sale_por_email_al_personal_configurado_sin_tocar_notifications_log(
    conectar_como, db_superuser, negocios
):
    d = await negocios()
    await _negocio_con_personal(db_superuser, d, 2)
    id_ = await _encolar_negocio(db_superuser, d)
    nombre = await db_superuser.fetchval("select name from public.tenants where id = $1", d["tenant"])
    bot, correo = BotApi(), CorreoSimulado()
    await _enviador(await conectar_como("enviador"), bot, correo).ciclo(asyncio.Event())
    assert bot.pedidos == [] and len(correo.enviados) == 2
    assert {a for _, a, _ in correo.enviados} == {f"Nueva reserva · {nombre}"}
    assert (await _fila(db_superuser, id_))["status"] == "sent"
    assert (
        await db_superuser.fetchval("select count(*) from public.notifications_log where tenant_id = $1", d["tenant"])
        == 0
    )


async def test_el_asunto_del_email_lleva_el_nombre_de_su_negocio_saneado_y_nunca_el_del_otro(
    conectar_como, db_superuser, negocios
):
    d, otro = await negocios(), await negocios()
    await db_superuser.execute(
        "update public.tenants set name = $2 where id = $1", d["tenant"], 'Sol & "Luna" <b>\r\nBcc: x@y.test 💅'
    )
    await db_superuser.execute("update public.tenants set name = 'Otro Negocio' where id = $1", otro["tenant"])
    await _negocio_con_personal(db_superuser, d, 1)
    await _negocio_con_personal(db_superuser, otro, 1)
    await _encolar_negocio(db_superuser, d)
    await _encolar_negocio(db_superuser, otro)
    bot, correo = BotApi(), CorreoSimulado()
    await _enviador(await conectar_como("enviador"), bot, correo).ciclo(asyncio.Event())
    de_d = [a for dest, a, _ in correo.enviados if d["tenant"].hex[:8] in dest]
    de_otro = [a for dest, a, _ in correo.enviados if otro["tenant"].hex[:8] in dest]
    assert de_d == ['Nueva reserva · Sol & "Luna" <b> Bcc: x@y.test 💅']
    assert de_otro == ["Nueva reserva · Otro Negocio"]


async def _turno_con_cambio_vencido_y_original_pasado(db, d) -> uuid.UUID:
    """Un turno confirmado cuyo horario original ya pasó y con un cambio de horario pendiente ya vencido."""
    turno, original = uuid.uuid4(), datetime.now(UTC) - timedelta(hours=3)
    await db.execute(
        "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
        "status) values ($1, $2, $3, $4, $5, tstzrange($6::timestamptz, $6::timestamptz + interval '30 minutes'), "
        "'confirmed')",
        turno,
        d["tenant"],
        d["cliente"],
        d["servicio"],
        d["prof"],
        original,
    )
    await db.execute(
        "update public.bookings set starts_at_propuesto = now() + interval '2 days', "
        "ends_at_propuesto = now() + interval '2 days 30 minutes', "
        "cambio_pendiente_expira_at = now() - interval '1 minute' where id = $1",
        turno,
    )
    return turno


async def test_el_job_cancela_el_cambio_vencido_y_el_enviador_entrega_cada_aviso_una_sola_vez(
    conectar_como, db_superuser, negocios
):
    d = await negocios()
    await db_superuser.execute("update public.tenants set name = 'Peluquería Sol' where id = $1", d["tenant"])
    await _negocio_con_personal(db_superuser, d, 2)
    turno = await _turno_con_cambio_vencido_y_original_pasado(db_superuser, d)
    # otro negocio con su propio turno vencido: sus avisos no se mezclan con los de `d`
    otro = await negocios()
    await _negocio_con_personal(db_superuser, otro, 1)
    turno_otro = await _turno_con_cambio_vencido_y_original_pasado(db_superuser, otro)

    job = await conectar_como("scheduler_job")
    for negocio in (d, otro):
        async with job.transaction():
            filas = await job.fetch("select * from public.revert_expired_booking_changes($1)", negocio["tenant"])
        assert len(filas) == 1
    assert await db_superuser.fetchval("select status from public.bookings where id = $1", turno) == "cancelled"

    bot, correo = BotApi(), CorreoSimulado()
    enviador = _enviador(await conectar_como("enviador"), bot, correo)
    await enviador.ciclo(asyncio.Event())
    await enviador.ciclo(asyncio.Event())  # un segundo ciclo no repite nada

    avisos = {
        a["template"]: a
        for a in await db_superuser.fetch(
            "select template, status, attempts, entregas::text as entregas from public.notification_outbox "
            "where tenant_id = $1 and params ->> 'booking_id' = $2",
            d["tenant"],
            str(turno),
        )
    }
    assert set(avisos) == {
        "cambio_horario_vencido_cancelado",
        "aviso_negocio_cambio_vencido_cancelado",
        "sincronizacion_calendar",
    }
    persona = avisos["cambio_horario_vencido_cancelado"]
    negocio_ = avisos["aviso_negocio_cambio_vencido_cancelado"]
    assert (persona["status"], persona["attempts"]) == ("sent", 1) and negocio_["status"] == "sent"
    # a la persona le llegó por Telegram y por email, una vez cada uno; al personal del negocio, por email
    assert [chat for _, chat in bot.pedidos if chat == d["chat"]] == [d["chat"]]
    a_la_persona = [c for c in correo.enviados if c[0] == d["correo"]]
    assert len(a_la_persona) == 1 and "cancelado" in a_la_persona[0][2]
    assert "Peluquería Sol" in a_la_persona[0][2]
    al_personal = [c for c in correo.enviados if c[0].startswith("personal-") and d["tenant"].hex[:8] in c[0]]
    assert len(al_personal) == 2 and all("Se canceló un turno" in c[2] for c in al_personal)
    # nada del otro negocio llegó a las direcciones de este ni al revés
    assert not [c for c in correo.enviados if c[0] == d["correo"] and "Peluquería Sol" not in c[2]]
    estado_otro = await db_superuser.fetchval(
        "select status from public.notification_outbox where tenant_id = $1 and params ->> 'booking_id' = $2 "
        "and template = 'cambio_horario_vencido_cancelado'",
        otro["tenant"],
        str(turno_otro),
    )
    assert estado_otro == "sent"
    assert [c for c in correo.enviados if c[0] == otro["correo"]] and "Peluquería Sol" not in [
        c for c in correo.enviados if c[0] == otro["correo"]
    ][0][2]


async def test_el_registro_de_entregas_de_la_cantidad_maxima_de_destinatarios_cabe_en_el_check_de_la_tabla(
    conectar_como, db_superuser, negocios
):
    """Peor caso: todos fallan de forma permanente, que es cuando cada entrada lleva su código de error."""
    d = await negocios()
    await _negocio_con_personal(db_superuser, d, MAX_DESTINATARIOS_POR_FILA)
    id_ = await _encolar_negocio(db_superuser, d)
    correo = CorreoSimulado(error_siempre=error_email(422))
    env = _enviador(await conectar_como("enviador"), BotApi(), correo)
    await env.ciclo(asyncio.Event())
    fila = await _fila(db_superuser, id_)
    assert fila["status"] == "failed"
    assert len(json.loads(fila["entregas"])) == MAX_DESTINATARIOS_POR_FILA
    assert len(fila["entregas"]) <= 16000 - 1000
    assert env.contadores.por_canal == {"email": {"sent": 0, "failed": MAX_DESTINATARIOS_POR_FILA}}


GOOGLE = ConfigGoogle(
    client_id="id-de-prueba.apps.example.test",
    client_secret="valor-de-prueba-del-cliente",
    redirect_uri="https://app.example.test/calendar/callback",
)


async def _con_calendar(conectar_como, d, refresh="refresh-de-prueba"):
    """El profesional del negocio conectó Google Calendar: integración y refresh token en Vault, como el dashboard."""
    dashboard = await conectar_como("dashboard_service")
    async with dashboard.transaction():
        await dashboard.execute("select set_config('app.current_tenant_id', $1, true)", str(d["tenant"]))
        await dashboard.fetchval(
            "select public.store_professional_integration('google_calendar', $1, '{}'::jsonb, $2)",
            d["prof"],
            json.dumps({"refresh_token": refresh}),
        )


async def _encolar_sincronizacion(db, d, *, intentos=0, turno=None):
    return await db.fetchval(
        "insert into public.notification_outbox (tenant_id, destino, template, params, attempts, next_attempt_at) "
        "values ($1, 'negocio', 'sincronizacion_calendar', jsonb_build_object('booking_id', $2::text), $3, "
        "now() - interval '1 minute') returning id",
        d["tenant"],
        str(turno or d["booking"]),
        intentos,
    )


async def _evento_de(db, d):
    return await db.fetchval("select google_calendar_event_id from public.bookings where id = $1", d["booking"])


def _enviador_con_google(conn, google, **opciones):
    return _enviador(conn, BotApi(), CorreoSimulado(), http=google.cliente, google=GOOGLE, **opciones)


async def test_la_sincronizacion_con_calendar_crea_el_evento_guarda_su_id_y_cierra_la_fila(
    conectar_como, db_superuser, negocios
):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    id_ = await _encolar_sincronizacion(db_superuser, d)
    google, bot, correo = GoogleSimulado(), BotApi(), CorreoSimulado()
    env = _enviador(await conectar_como("enviador"), bot, correo, http=google.cliente, google=GOOGLE)
    await env.ciclo(asyncio.Event())
    fila = await _fila(db_superuser, id_)
    assert fila["status"] == "sent" and fila["attempts"] == 1 and fila["last_error"] is None
    assert json.loads(fila["entregas"])["calendar"]["estado"] == "sent"
    assert list(google.eventos) == [str(d["booking"]).replace("-", "")]  # el id del evento sale del turno
    assert await _evento_de(db_superuser, d) == str(d["booking"]).replace("-", "")
    assert bot.pedidos == [] and correo.enviados == []  # no se trata como un aviso de turno
    assert env.contadores.enviadas == 1 and env.contadores.fallos == 0


async def test_reprocesar_la_sincronizacion_sin_el_id_guardado_no_duplica_el_evento(
    conectar_como, db_superuser, negocios
):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    google = GoogleSimulado()
    env = _enviador_con_google(await conectar_como("enviador"), google)
    await _encolar_sincronizacion(db_superuser, d)
    await env.ciclo(asyncio.Event())
    # el proceso murió antes de guardar el id: la base no lo sabe, Google sí
    await db_superuser.execute("update public.bookings set google_calendar_event_id = null where id = $1", d["booking"])
    id2 = await _encolar_sincronizacion(db_superuser, d)
    await env.ciclo(asyncio.Event())
    assert (await _fila(db_superuser, id2))["status"] == "sent"
    assert google.creados == 1 and len(google.eventos) == 1
    assert await _evento_de(db_superuser, d) == str(d["booking"]).replace("-", "")


async def test_un_turno_cancelado_borra_el_evento_y_deja_el_turno_sin_id(conectar_como, db_superuser, negocios):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    google = GoogleSimulado()
    env = _enviador_con_google(await conectar_como("enviador"), google)
    await _encolar_sincronizacion(db_superuser, d)
    await env.ciclo(asyncio.Event())
    assert len(google.eventos) == 1
    await db_superuser.execute("update public.bookings set status = 'cancelled' where id = $1", d["booking"])
    id2 = await _encolar_sincronizacion(db_superuser, d)
    await env.ciclo(asyncio.Event())
    assert (await _fila(db_superuser, id2))["status"] == "sent"
    assert google.eventos == {} and await _evento_de(db_superuser, d) is None


async def test_un_turno_pendiente_nunca_va_al_calendario(conectar_como, db_superuser, negocios):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    pendiente = uuid.uuid4()
    await db_superuser.execute(
        "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
        "status, pending_expires_at) values ($1, $2, $3, $4, $5, "
        "tstzrange($6::timestamptz, $6::timestamptz + interval '30 minutes'), 'pending', now() + interval '1 day')",
        pendiente,
        d["tenant"],
        d["cliente"],
        d["servicio"],
        d["prof"],
        INICIO + timedelta(hours=5),
    )
    id_ = await _encolar_sincronizacion(db_superuser, d, turno=pendiente)
    google = GoogleSimulado()
    await _enviador_con_google(await conectar_como("enviador"), google).ciclo(asyncio.Event())
    assert (await _fila(db_superuser, id_))["status"] == "sent"
    assert google.pedidos == [] and google.pedidos_de_token == 0


async def test_un_cambio_de_horario_pendiente_deja_el_evento_en_el_horario_original(
    conectar_como, db_superuser, negocios
):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    await db_superuser.execute(
        "update public.bookings set starts_at_propuesto = $2::timestamptz, "
        "ends_at_propuesto = $2::timestamptz + interval '30 minutes', "
        "cambio_pendiente_expira_at = now() + interval '1 day' where id = $1",
        d["booking"],
        INICIO + timedelta(hours=3),
    )
    await _encolar_sincronizacion(db_superuser, d)
    google = GoogleSimulado()
    await _enviador_con_google(await conectar_como("enviador"), google).ciclo(asyncio.Event())
    (evento,) = google.eventos.values()
    assert evento["start"]["dateTime"] == INICIO.isoformat()  # el horario propuesto espera la aprobación


async def test_un_negocio_sin_calendar_conectado_completa_la_fila_sin_error(conectar_como, db_superuser, negocios):
    d = await negocios(bot=False)
    id_ = await _encolar_sincronizacion(db_superuser, d)
    google = GoogleSimulado()
    await _enviador_con_google(await conectar_como("enviador"), google).ciclo(asyncio.Event())
    fila = await _fila(db_superuser, id_)
    assert fila["status"] == "sent" and fila["last_error"] is None and google.pedidos == []


async def test_google_caido_reprograma_la_fila_y_en_el_ultimo_reclamo_deja_el_fallo_visible(
    conectar_como, db_superuser, negocios
):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    google = GoogleSimulado()
    google.errores = [503, 503]
    env = _enviador_con_google(await conectar_como("enviador"), google)
    primera = await _encolar_sincronizacion(db_superuser, d)
    await env.ciclo(asyncio.Event())
    fila = await _fila(db_superuser, primera)
    assert (fila["status"], fila["last_error"], fila["en_el_futuro"]) == ("pending", "http_503", True)
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.audit_log where action = 'calendar_sync_failed' and tenant_id = $1",
            d["tenant"],
        )
        == 0
    )  # todavía quedan reclamos: no es un fallo
    ultima = await _encolar_sincronizacion(db_superuser, d, intentos=4)  # este reclamo es el quinto
    await env.ciclo(asyncio.Event())
    fila = await _fila(db_superuser, ultima)
    assert (fila["status"], fila["last_error"]) == ("failed", "http_503")
    auditoria = await db_superuser.fetch(
        "select actor_type, entity_id, metadata from public.audit_log "
        "where tenant_id = $1 and action = 'calendar_sync_failed'",
        d["tenant"],
    )
    assert [(a["actor_type"], a["entity_id"], json.loads(a["metadata"])) for a in auditoria] == [
        ("system", d["booking"], {"estado": "confirmed", "motivo": "http_503"})
    ]
    assert env.contadores.fallos == 1 and await _evento_de(db_superuser, d) is None


async def test_si_no_se_pudo_borrar_el_evento_la_limpieza_fallida_queda_visible_con_su_id(
    conectar_como, db_superuser, negocios
):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    await db_superuser.execute(
        "update public.bookings set status = 'cancelled', google_calendar_event_id = 'evento-viejo' where id = $1",
        d["booking"],
    )
    google = GoogleSimulado()
    google.eventos["evento-viejo"] = {}
    google.errores = [500]
    await _encolar_sincronizacion(db_superuser, d, intentos=4)
    await _enviador_con_google(await conectar_como("enviador"), google).ciclo(asyncio.Event())
    limpiezas = await db_superuser.fetch(
        "select actor_type, metadata from public.audit_log where tenant_id = $1 and action = 'calendar_scrub_failed'",
        d["tenant"],
    )
    integracion = await db_superuser.fetchval(
        "select id from public.tenant_integrations where tenant_id = $1 and integration_type = 'google_calendar'",
        d["tenant"],
    )
    assert [(a["actor_type"], json.loads(a["metadata"])) for a in limpiezas] == [
        (
            "system",
            {
                "event_id": "evento-viejo",
                "motivo": "http_500",
                "integration_id": str(integracion),
                "booking_id": str(d["booking"]),
            },
        )
    ]
    assert await _evento_de(db_superuser, d) == "evento-viejo"  # el id sigue: el reintento de limpiezas lo encuentra


async def test_si_el_bot_guarda_su_evento_mientras_el_enviador_crea_el_propio_queda_uno_solo(
    conectar_como, db_superuser, negocios
):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    google = GoogleSimulado()

    async def el_bot_mueve_el_turno_y_guarda_su_evento():
        google.eventos["evento-del-bot"] = {}
        await db_superuser.execute(
            "update public.bookings set google_calendar_event_id = 'evento-del-bot' where id = $1", d["booking"]
        )

    google.tras_crear = el_bot_mueve_el_turno_y_guarda_su_evento
    id_ = await _encolar_sincronizacion(db_superuser, d)
    await _enviador_con_google(await conectar_como("enviador"), google).ciclo(asyncio.Event())
    assert (await _fila(db_superuser, id_))["status"] == "sent"
    assert list(google.eventos) == ["evento-del-bot"]  # el evento creado de más se retiró
    assert await _evento_de(db_superuser, d) == "evento-del-bot"  # y no se pisó el id que guardó el bot


async def test_una_creacion_dudosa_que_no_se_logra_deja_el_evento_posible_visible_con_su_integracion(
    conectar_como, db_superuser, negocios
):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    google = GoogleSimulado()
    google.error_de_red = httpx.ReadTimeout("tardó")
    await _encolar_sincronizacion(db_superuser, d, intentos=4)
    await _enviador_con_google(await conectar_como("enviador"), google).ciclo(asyncio.Event())
    integracion = await db_superuser.fetchval(
        "select id from public.tenant_integrations where tenant_id = $1 and integration_type = 'google_calendar'",
        d["tenant"],
    )
    (limpieza,) = await db_superuser.fetch(
        "select metadata from public.audit_log where tenant_id = $1 and action = 'calendar_scrub_failed'",
        d["tenant"],
    )
    assert json.loads(limpieza["metadata"]) == {
        "event_id": str(d["booking"]).replace("-", ""),
        "motivo": "error_red",
        "integration_id": str(integracion),
        "booking_id": str(d["booking"]),
    }  # con la integración, el reintento de limpiezas puede anonimizar el evento aunque ningún turno lo tenga


async def test_una_fila_de_calendar_que_agota_los_reclamos_sin_cerrarse_deja_su_registro_al_darse_de_baja(
    conectar_como, db_superuser, negocios
):
    """El proceso murió (o lo apagaron) en el último intento: el reclamo la da de baja y no puede dejarla muda."""
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    await db_superuser.execute("update public.bookings set status = 'cancelled' where id = $1", d["booking"])
    id_ = await _encolar_sincronizacion(db_superuser, d, intentos=5)
    env = _enviador_con_google(await conectar_como("enviador"), GoogleSimulado())
    await env.ciclo(asyncio.Event())
    fila = await _fila(db_superuser, id_)
    assert (fila["status"], fila["attempts"]) == ("failed", 5)  # no se volvió a procesar: la dio de baja el reclamo
    integracion = await db_superuser.fetchval(
        "select id from public.tenant_integrations where tenant_id = $1 and integration_type = 'google_calendar'",
        d["tenant"],
    )
    auditoria = await db_superuser.fetch(
        "select action, entity_id, metadata from public.audit_log "
        "where tenant_id = $1 and action in ('calendar_sync_failed', 'calendar_scrub_failed') order by action",
        d["tenant"],
    )
    assert [(a["action"], a["entity_id"], json.loads(a["metadata"])) for a in auditoria] == [
        (
            "calendar_scrub_failed",
            None,
            {
                "event_id": str(d["booking"]).replace("-", ""),
                "motivo": "reclamos_agotados",
                "integration_id": str(integracion),
                "booking_id": str(d["booking"]),
            },
        ),
        ("calendar_sync_failed", d["booking"], {"estado": "cancelled", "motivo": "reclamos_agotados"}),
    ]


async def test_si_el_apagado_libera_la_fila_en_el_ultimo_intento_el_reclamo_siguiente_la_da_de_baja_con_su_registro(
    conectar_como, db_superuser, negocios
):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    await db_superuser.execute("update public.bookings set status = 'cancelled' where id = $1", d["booking"])
    id_ = await _encolar_sincronizacion(db_superuser, d, intentos=4)
    enviador = await conectar_como("enviador")
    reclamadas = await enviador.fetch("select * from public.claim_notification_outbox(10, 300, 5)")
    assert [r["id"] for r in reclamadas] == [id_] and reclamadas[0]["attempts"] == 5  # es el último reclamo
    async with enviador.transaction():  # el apagado la devuelve a `pending`, disponible ya
        await enviador.execute("select set_config('app.current_tenant_id', $1, true)", str(d["tenant"]))
        assert await enviador.fetchval(
            "select public.cerrar_outbox_reclamado($1, $2, 'pending', 'enviador_detenido', 0)",
            id_,
            reclamadas[0]["attempts"],
        )
    await enviador.fetch("select * from public.claim_notification_outbox(10, 300, 5)")
    assert (await _fila(db_superuser, id_))["status"] == "failed"
    acciones = await db_superuser.fetch(
        "select action from public.audit_log where tenant_id = $1 order by action", d["tenant"]
    )
    assert [a["action"] for a in acciones if a["action"].startswith("calendar_")] == [
        "calendar_scrub_failed",
        "calendar_sync_failed",
    ]


async def test_dos_reclamos_a_la_vez_no_duplican_el_registro_de_una_fila_de_calendar_bloqueada(
    conectar_como, db_superuser, negocios
):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    await db_superuser.execute("update public.bookings set status = 'cancelled' where id = $1", d["booking"])
    id_ = await _encolar_sincronizacion(db_superuser, d, intentos=5)
    otro = await conectar_como("enviador")
    tx = db_superuser.transaction()
    await tx.start()
    await db_superuser.fetchval("select id from public.notification_outbox where id = $1 for update", id_)
    try:  # otra sesión tiene la fila: el reclamo la salta, no la cierra ni la registra
        await otro.fetch("select * from public.claim_notification_outbox(10, 300, 5)")
        assert (
            await db_superuser.fetchval("select status from public.notification_outbox where id = $1", id_)
        ) == "pending"
    finally:
        await tx.rollback()
    await otro.fetch("select * from public.claim_notification_outbox(10, 300, 5)")
    await otro.fetch("select * from public.claim_notification_outbox(10, 300, 5)")
    assert (await _fila(db_superuser, id_))["status"] == "failed"
    cantidad = await db_superuser.fetchval(
        "select count(*) from public.audit_log where tenant_id = $1 and action = 'calendar_sync_failed'", d["tenant"]
    )
    assert cantidad == 1  # una sola vez, aunque el reclamo se haya repetido


async def test_una_baja_por_reclamos_agotados_de_un_negocio_sin_calendar_no_deja_una_limpieza_imposible(
    conectar_como, db_superuser, negocios
):
    d = await negocios(bot=False)
    await db_superuser.execute("update public.bookings set status = 'cancelled' where id = $1", d["booking"])
    await _encolar_sincronizacion(db_superuser, d, intentos=5)
    await _enviador_con_google(await conectar_como("enviador"), GoogleSimulado()).ciclo(asyncio.Event())
    acciones = await db_superuser.fetch("select action from public.audit_log where tenant_id = $1", d["tenant"])
    assert [a["action"] for a in acciones] == ["calendar_sync_failed"]


async def test_la_baja_por_reclamos_agotados_no_cambia_nada_para_las_filas_que_no_son_de_calendar(
    conectar_como, db_superuser, negocios
):
    d = await negocios()
    id_ = await _encolar_negocio(db_superuser, d)
    await db_superuser.execute("update public.notification_outbox set attempts = 5 where id = $1", id_)
    await _enviador(await conectar_como("enviador"), BotApi(), CorreoSimulado()).ciclo(asyncio.Event())
    fila = await _fila(db_superuser, id_)
    assert (fila["status"], fila["last_error"]) == ("failed", "intentos agotados sin confirmacion de envio")
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.audit_log where tenant_id = $1 and action like 'calendar_%'", d["tenant"]
        )
        == 0
    )


async def test_un_cierre_fallido_registra_y_cierra_en_una_sola_transaccion(conectar_como, db_superuser, negocios):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    id_ = await _encolar_sincronizacion(db_superuser, d, intentos=4)
    google = GoogleSimulado()
    google.errores = [503]
    await _enviador_con_google(await conectar_como("enviador"), google).ciclo(asyncio.Event())
    fila = await _fila(db_superuser, id_)
    assert (fila["status"], fila["last_error"]) == ("failed", "http_503")
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.audit_log where tenant_id = $1 and action = 'calendar_sync_failed'",
            d["tenant"],
        )
        == 1
    )


async def test_dos_negocios_sincronizan_cada_uno_su_turno_con_su_integracion(conectar_como, db_superuser, negocios):
    a, b = await negocios(bot=False), await negocios(bot=False)
    await _con_calendar(conectar_como, a, refresh="refresh-de-a")
    await _con_calendar(conectar_como, b, refresh="refresh-de-b")
    ids = [await _encolar_sincronizacion(db_superuser, d) for d in (a, b)]
    google = GoogleSimulado()
    await _enviador_con_google(await conectar_como("enviador"), google).ciclo(asyncio.Event())
    assert [(await _fila(db_superuser, i))["status"] for i in ids] == ["sent", "sent"]
    assert sorted(google.eventos) == sorted(str(d["booking"]).replace("-", "") for d in (a, b))
    for d in (a, b):
        assert await _evento_de(db_superuser, d) == str(d["booking"]).replace("-", "")


async def test_dos_instancias_no_sincronizan_dos_veces_la_misma_fila(conectar_como, db_superuser, negocios):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    id_ = await _encolar_sincronizacion(db_superuser, d)
    google = GoogleSimulado()
    uno = _enviador_con_google(await conectar_como("enviador"), google, lote=3)
    otro = _enviador_con_google(await conectar_como("enviador"), google, lote=3)
    await asyncio.gather(uno.ciclo(asyncio.Event()), otro.ciclo(asyncio.Event()))
    assert uno.contadores.reclamadas + otro.contadores.reclamadas == 1
    assert (await _fila(db_superuser, id_))["attempts"] == 1 and google.creados == 1


async def test_el_enviador_no_puede_tocar_un_turno_que_ninguna_fila_de_sincronizacion_nombre(
    conectar_como, db_superuser, negocios
):
    a, b = await negocios(bot=False), await negocios(bot=False)
    id_b = await _encolar_sincronizacion(db_superuser, b)
    enviador = await conectar_como("enviador")
    async with enviador.transaction():
        await enviador.execute("select set_config('app.current_tenant_id', $1, true)", str(a["tenant"]))
        # con el contexto de A, la fila de B no devuelve el turno ni deja guardar un id en él
        assert await enviador.fetch("select * from public.leer_turno_calendar($1)", id_b) == []
        assert await enviador.fetchval("select public.guardar_evento_calendar($1, 0, 'robado', null)", id_b) is False
    assert await _evento_de(db_superuser, b) is None


async def test_la_instancia_que_perdio_el_arriendo_no_guarda_el_evento_ni_cierra_la_sincronizacion_de_otra(
    conectar_como, db_superuser, negocios
):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    id_ = await _encolar_sincronizacion(db_superuser, d)
    lenta, activa = await conectar_como("enviador"), await conectar_como("enviador")

    async def en_tenant(conn, sql, *args):
        async with conn.transaction():
            await conn.execute("select set_config('app.current_tenant_id', $1, true)", str(d["tenant"]))
            return await conn.fetchval(sql, *args)

    reclamo_lento = [
        f for f in await lenta.fetch("select * from public.claim_notification_outbox(50, 30, 5)") if f["id"] == id_
    ]
    assert [f["attempts"] for f in reclamo_lento] == [1]
    await db_superuser.execute(
        "update public.notification_outbox set next_attempt_at = now() - interval '1 second' where id = $1", id_
    )
    reclamo_activo = [
        f for f in await activa.fetch("select * from public.claim_notification_outbox(50, 30, 5)") if f["id"] == id_
    ]
    assert [f["attempts"] for f in reclamo_activo] == [2]

    guardar = "select public.guardar_evento_calendar($1, $2, 'evento-de-la-lenta', null)"
    fallar = "select public.registrar_fallo_calendar($1, $2, 'error_red', 'evento-de-la-lenta')"
    antes = await _fila(db_superuser, id_)
    assert await en_tenant(lenta, guardar, id_, 1) is False
    assert await en_tenant(lenta, fallar, id_, 1) is False
    despues = await _fila(db_superuser, id_)
    assert despues["status"] == "pending" and despues["attempts"] == 2 and despues["last_error"] == antes["last_error"]
    assert await _evento_de(db_superuser, d) is None  # el turno no cambió
    assert await db_superuser.fetchval("select count(*) from public.audit_log where tenant_id = $1", d["tenant"]) == (
        await db_superuser.fetchval(
            "select count(*) from public.audit_log where tenant_id = $1 and action not like 'calendar_%'", d["tenant"]
        )
    )  # y no quedó ningún registro de fallo de Calendar

    # un token del futuro tampoco escribe; quien tiene el reclamo vigente, sí
    assert await en_tenant(activa, guardar, id_, 3) is False
    assert await en_tenant(activa, guardar, id_, 2) is True
    assert await _evento_de(db_superuser, d) == "evento-de-la-lenta"
    assert await en_tenant(activa, fallar, id_, 2) is True
    assert (await _fila(db_superuser, id_))["status"] == "failed"


def _dsn_del_rol(url_base, rol, password):
    partes = urlsplit(url_base)
    netloc = f"{quote(rol, safe='')}:{quote(password, safe='')}@{partes.hostname}"
    if partes.port:
        netloc += f":{partes.port}"
    return urlunsplit((partes.scheme, netloc, partes.path, partes.query, ""))


@pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM real: solo en POSIX")
def test_el_servicio_arranca_con_el_rol_enviador_responde_health_y_se_apaga_limpio_con_sigterm(
    database_url, roles_password, unused_tcp_port_para_enviador
):
    entorno = {
        **os.environ,
        "ENVIADOR_DATABASE_URL": _dsn_del_rol(database_url, "enviador", roles_password),
        "RESEND_API_KEY": "re_clave_de_prueba",
        "EMAIL_REMITENTE": "avisos@agendemos.ar",
        "ENVIADOR_INTERVALO_SEG": "0.2",
        "ENVIADOR_ESPERA_MAXIMA_SEG": "0.5",
        "PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO": "1",  # la base de la prueba es local y sin TLS
        "ENVIADOR_PLAZO_APAGADO_SEG": "2",
        "PYTHONPATH": os.pathsep.join(p for p in sys.path if p),
    }
    entorno.pop("SENTRY_DSN", None)
    proceso = subprocess.Popen(  # noqa: S603 - argumentos fijos, sin shell
        [
            sys.executable,
            "-m",
            "uvicorn",
            "enviador_app.main:crear_app_desde_entorno",
            "--factory",
            "--port",
            str(unused_tcp_port_para_enviador),
        ],
        env=entorno,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        url = f"http://127.0.0.1:{unused_tcp_port_para_enviador}/health"
        limite = time.monotonic() + 40
        respuesta = None
        while time.monotonic() < limite and proceso.poll() is None:
            try:
                respuesta = httpx.get(url, timeout=2)
            except httpx.HTTPError:
                time.sleep(0.3)
                continue
            if respuesta.status_code == 200:
                break
            time.sleep(0.3)
        assert (
            respuesta is not None
            and respuesta.status_code == 200
            and respuesta.json() == {"estado": "ok", "commit": "desconocido"}
        )
        proceso.send_signal(signal.SIGTERM)
        salida, _ = proceso.communicate(timeout=30)
    finally:
        if proceso.poll() is None:
            proceso.kill()
    # uvicorn termina el apagado ordenado y después vuelve a levantar la señal: el código de salida es -SIGTERM
    assert proceso.returncode in (0, -signal.SIGTERM), salida
    assert "enviador_detenido" in salida and "Application shutdown complete" in salida


@pytest.fixture
def unused_tcp_port_para_enviador():
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# --- Aislamiento entre negocios con el rol real `enviador` (sin superusuario) -----------------------------------------


async def _segundo_profesional(db, d):
    """Otro profesional del mismo negocio con un turno propio (a otra hora, para no pisar el del primero)."""
    d2 = {"prof": uuid.uuid4(), "booking": uuid.uuid4(), "tenant": d["tenant"]}
    await db.execute(
        "insert into public.professionals (id, tenant_id, name) values ($1, $2, 'P2')", d2["prof"], d["tenant"]
    )
    await db.execute(
        "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
        "status) values ($1, $2, $3, $4, $5, tstzrange($6::timestamptz, $6::timestamptz + interval '30 minutes'), "
        "'confirmed')",
        d2["booking"],
        d["tenant"],
        d["cliente"],
        d["servicio"],
        d2["prof"],
        INICIO + timedelta(hours=3),
    )
    return d2


async def test_un_aviso_del_negocio_a_cuyo_turno_pertenece_a_otro_negocio_no_se_envia_y_queda_cerrado_con_su_motivo(
    conectar_como, db_superuser, negocios
):
    a, b = await negocios(), await negocios()
    ajeno = await _encolar(db_superuser, {**a, "booking": b["booking"]})  # el turno es de B, la fila es de A
    propio = await _encolar(db_superuser, a)
    bot, correo = BotApi(), CorreoSimulado()
    await _enviador(await conectar_como("enviador"), bot, correo).ciclo(asyncio.Event())
    fila_ajena = await _fila(db_superuser, ajeno)
    assert (fila_ajena["status"], fila_ajena["last_error"]) == ("failed", "turno_inexistente")
    assert (await _fila(db_superuser, propio))["status"] == "sent"
    assert [(t, c) for t, c in bot.pedidos] == [(a["token"], a["chat"])]  # nada salió con los datos del turno de B
    assert b["token"] not in {t for t, _ in bot.pedidos} and b["chat"] not in {c for _, c in bot.pedidos}


async def test_una_sincronizacion_de_calendar_cuyo_turno_es_de_otro_negocio_no_toca_google_y_queda_cerrada(
    conectar_como, db_superuser, negocios
):
    a, b = await negocios(bot=False), await negocios(bot=False)
    await _con_calendar(conectar_como, a)
    await _con_calendar(conectar_como, b)
    id_ = await _encolar_sincronizacion(db_superuser, a, turno=b["booking"])
    google = GoogleSimulado()
    await _enviador_con_google(await conectar_como("enviador"), google).ciclo(asyncio.Event())
    fila_ = await _fila(db_superuser, id_)
    assert (fila_["status"], fila_["last_error"]) == ("failed", "turno_inexistente")
    assert google.pedidos == [] and google.pedidos_de_token == 0
    assert await _evento_de(db_superuser, b) is None


async def test_el_token_de_google_es_el_del_profesional_del_turno_y_no_el_de_otro_profesional_ni_de_otro_negocio(
    conectar_como, db_superuser, negocios
):
    a, b = await negocios(bot=False), await negocios(bot=False)
    segundo = await _segundo_profesional(db_superuser, a)
    await _con_calendar(conectar_como, a, refresh="refresh-del-primer-profesional")
    await _con_calendar(conectar_como, {**a, "prof": segundo["prof"]}, refresh="refresh-del-segundo-profesional")
    await _con_calendar(conectar_como, b, refresh="refresh-del-otro-negocio")
    id_ = await _encolar_sincronizacion(db_superuser, a, turno=segundo["booking"])
    google = GoogleSimulado()
    await _enviador_con_google(await conectar_como("enviador"), google).ciclo(asyncio.Event())
    assert (await _fila(db_superuser, id_))["status"] == "sent"
    assert google.refresh_usados == ["refresh-del-segundo-profesional"]
    assert list(google.eventos) == [str(segundo["booking"]).replace("-", "")]


async def test_un_profesional_sin_calendar_conectado_no_usa_el_token_de_otro_profesional_del_negocio(
    conectar_como, db_superuser, negocios
):
    a = await negocios(bot=False)
    segundo = await _segundo_profesional(db_superuser, a)
    await _con_calendar(conectar_como, a, refresh="refresh-del-primer-profesional")  # el segundo no conectó nada
    id_ = await _encolar_sincronizacion(db_superuser, a, turno=segundo["booking"])
    google = GoogleSimulado()
    await _enviador_con_google(await conectar_como("enviador"), google).ciclo(asyncio.Event())
    assert (await _fila(db_superuser, id_))["status"] == "sent"
    assert google.refresh_usados == [] and google.pedidos == []


async def test_con_el_contexto_de_un_negocio_el_rol_enviador_no_ve_ni_modifica_lo_del_otro(
    conectar_como, db_superuser, negocios
):
    a, b = await negocios(bot=False), await negocios(bot=False)
    await _con_calendar(conectar_como, b)
    id_b = await _encolar(db_superuser, b)
    integracion_b = await db_superuser.fetchval(
        "select id from public.tenant_integrations where tenant_id = $1 and professional_id = $2",
        b["tenant"],
        b["prof"],
    )
    enviador = await conectar_como("enviador")
    async with enviador.transaction():
        await enviador.execute("select set_config('app.current_tenant_id', $1, true)", str(a["tenant"]))
        assert await enviador.fetch("select * from public.resolve_outbox_delivery($1)", id_b) == []
        assert await enviador.fetch("select * from public.consultar_entregas_outbox($1)", id_b) == []
        assert (
            await enviador.fetchval("select public.registrar_entrega_reclamada($1, 0, 'cc:tg', 'sent', null)", id_b)
            is False
        )
        assert (
            await enviador.fetchval("select public.cerrar_outbox_reclamado($1, 0, 'sent', null, null)", id_b) is False
        )
        assert await enviador.fetchval("select public.find_integration('google_calendar', $1)", b["prof"]) is None
        with pytest.raises(asyncpg.InsufficientPrivilegeError):  # la integración existe, pero es de otro negocio
            async with enviador.transaction():
                await enviador.fetchval("select public.get_integration_secret($1)", integracion_b)
    async with enviador.transaction():
        await enviador.execute("select set_config('app.current_tenant_id', $1, true)", str(a["tenant"]))
        with pytest.raises(asyncpg.InsufficientPrivilegeError):  # ninguna tabla se lee directo: solo funciones
            await enviador.fetch("select id from public.bookings where tenant_id = $1", b["tenant"])
    fila_ = await _fila(db_superuser, id_b)
    assert (fila_["status"], fila_["attempts"]) == ("pending", 0) and json.loads(fila_["entregas"] or "{}") == {}
