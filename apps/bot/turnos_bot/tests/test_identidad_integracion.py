"""Identidad del cliente contra Postgres real: webhook completo con el pool conectado como `bot_service`.

Telegram y Google Calendar están simulados. Dos tenants para comprobar que nada cruza de uno a otro. Los
teléfonos y nombres son inventados.
"""

import asyncio
import itertools
import json
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from platform_calendar import EventoNoLimpiado
from platform_tenancy import tenant_tx
from turnos_negocio.calendario import id_evento_de_turno

from turnos_bot import crear_app
from turnos_bot.identidad import flujo, repositorio
from turnos_bot.tests import test_webhook_integracion as base

pytestmark = pytest.mark.integracion

# Fixtures del webhook (pool conectado como `bot_service`, alta de tenants con bot), reutilizadas tal cual.
pool_bot = base.pool_bot
escenarios = base.escenarios
Telegram = base.Telegram
CABECERA = base.CABECERA

asyncpg = pytest.importorskip("asyncpg")

CLAVE_HMAC = "channel_user_hmac_key"
TEL_CRUDO = "5491100000000"
TEL = "+5491100000000"
TEL_B = "+5491100000011"
_contador = itertools.count(1)


@pytest.fixture
async def clave_hmac(db_superuser):
    """Siembra la clave HMAC de Vault si no estaba (el script de setup real la pone una vez por proyecto)."""
    existente = await db_superuser.fetchval("select id from vault.secrets where name = $1", CLAVE_HMAC)
    creada = None
    if existente is None:
        creada = await db_superuser.fetchval(
            "select vault.create_secret($1, $2)", f"prueba-{uuid.uuid4().hex}", CLAVE_HMAC
        )
    try:
        yield
    finally:
        if creada is not None:
            await db_superuser.execute("delete from vault.secrets where id = $1", creada)


@pytest.fixture
async def tenants(escenarios, db_superuser, clave_hmac):
    """Dos tenants activos con bot; al terminar borra lo que creó el flujo (antes que `escenarios`)."""
    a, b = await escenarios(), await escenarios()
    try:
        yield a, b
    finally:
        ids = [a.tenant_id, b.tenant_id]
        for tabla in ("notifications_log", "bookings", "end_customers"):
            await db_superuser.execute(f"delete from public.{tabla} where tenant_id = any($1::uuid[])", ids)
        # la integración de Calendar referencia al profesional: va antes que él
        await db_superuser.execute(
            "delete from public.tenant_integrations where tenant_id = any($1::uuid[]) "
            "and integration_type = 'google_calendar'",
            ids,
        )
        for tabla in ("professional_services", "professionals", "services"):
            await db_superuser.execute(f"delete from public.{tabla} where tenant_id = any($1::uuid[])", ids)


class Bot:
    """App real del bot + cliente HTTP contra ella, con Telegram y Calendar simulados."""

    def __init__(self, pool, calendario=None) -> None:
        self.telegram = Telegram()
        self.calendario = calendario
        app = crear_app(
            pool=pool,
            cliente_http=httpx.AsyncClient(transport=httpx.MockTransport(self.telegram.handler)),
            fabrica_calendario=(lambda conn, http: calendario) if calendario else None,
        )
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bot")

    async def enviar(self, e, cuerpo: dict) -> list[dict]:
        antes = len(self.telegram.llamadas)
        r = await self.http.post(
            e.ruta, json={"update_id": next(_contador), **cuerpo}, headers={CABECERA: e.webhook_secret}
        )
        assert r.status_code == 200
        return self.telegram.llamadas[antes:]

    async def texto(self, e, usuario: str, texto: str):
        return await self.enviar(
            e, {"message": {"message_id": 1, "from": {"id": int(usuario)}, "chat": {"id": int(usuario)}, "text": texto}}
        )

    async def contacto(self, e, usuario: str, telefono: str):
        contacto = {"phone_number": telefono, "first_name": "X", "user_id": int(usuario)}
        return await self.enviar(
            e,
            {
                "message": {
                    "message_id": 1,
                    "from": {"id": int(usuario)},
                    "chat": {"id": int(usuario)},
                    "contact": contacto,
                }
            },
        )

    async def boton(self, e, usuario: str, dato: str):
        return await self.enviar(
            e,
            {
                "callback_query": {
                    "id": "cb",
                    "from": {"id": int(usuario)},
                    "data": dato,
                    "message": {"message_id": 1, "chat": {"id": int(usuario)}},
                }
            },
        )


def _textos(llamadas: list[dict]) -> list[str]:
    return [ll["cuerpo"]["text"] for ll in llamadas if ll["url"].endswith("/sendMessage")]


async def _fila(db, tenant, usuario: str):
    return await db.fetchrow(
        "select ec.* from public.canales_cliente cc "
        "join public.end_customers ec on ec.tenant_id = cc.tenant_id and ec.id = cc.end_customer_id "
        "where cc.tenant_id = $1 and cc.canal = 'telegram' and cc.identificador = $2",
        tenant,
        usuario,
    )


async def _canales(db, ficha) -> list[tuple[str, str, bool]]:
    """`(canal, identificador, verificado)` de la ficha, ordenados."""
    filas = await db.fetch(
        "select canal, identificador, verificado_at is not null as verificado from public.canales_cliente "
        "where end_customer_id = $1 order by canal, identificador",
        ficha,
    )
    return [(f["canal"], f["identificador"], f["verificado"]) for f in filas]


async def _auditorias(db, tenant, accion: str) -> list:
    return await db.fetch(
        "select actor_type, actor_id, entity_id, metadata from public.audit_log "
        "where tenant_id = $1 and action = $2 order by created_at",
        tenant,
        accion,
    )


async def _alta_completa(bot, e, usuario: str, telefono: str = TEL_CRUDO, nombre: str = "Ana Prueba") -> None:
    await bot.texto(e, usuario, "hola")
    await bot.contacto(e, usuario, telefono)
    await bot.texto(e, usuario, nombre)


async def test_primer_contacto_crea_el_end_customer_con_telefono_e164_y_nombre(pool_bot, db_superuser, tenants):
    a, _ = tenants
    bot = Bot(pool_bot)
    llamadas = await bot.texto(a, "1001", "hola")
    teclado = llamadas[0]["cuerpo"]["reply_markup"]["keyboard"]
    assert teclado[0][0]["request_contact"] is True
    assert await _fila(db_superuser, a.tenant_id, "1001") is None  # sin teléfono verificado no hay fila

    await bot.contacto(a, "1001", TEL_CRUDO)
    await bot.texto(a, "1001", "Ana Prueba")
    fila = await _fila(db_superuser, a.tenant_id, "1001")
    assert (fila["phone"], fila["name"], fila["deleted_at"]) == (TEL, "Ana Prueba", None)
    # el canal nace verificado y la ficha no guarda pseudónimo (solo lo tiene una ficha anonimizada)
    assert await _canales(db_superuser, fila["id"]) == [("telegram", "1001", True)]
    assert fila["channel_user_hash"] is None
    # cada escritura dejó su constancia con la propia persona como actor, sin el teléfono ni el nombre
    (alta,) = await _auditorias(db_superuser, a.tenant_id, "create_end_customer")
    assert (alta["actor_type"], alta["actor_id"], alta["entity_id"]) == ("bot", fila["id"], fila["id"])
    assert json.loads(alta["metadata"]) == {"canal": "telegram"}
    datos = await _auditorias(db_superuser, a.tenant_id, "update_end_customer_data")
    assert sorted(json.loads(d["metadata"])["campo"] for d in datos) == ["name"]
    # ya identificado: el mensaje siguiente pasa al próximo flujo (acá no hay ninguno: "no entendido")
    textos = _textos(await bot.texto(a, "1001", "quiero un turno"))
    assert flujo.TEXTO_PEDIR_TELEFONO not in textos


async def test_un_contacto_ajeno_no_se_acepta(pool_bot, db_superuser, tenants):
    a, _ = tenants
    bot = Bot(pool_bot)
    await bot.texto(a, "1002", "hola")
    contacto = {"phone_number": TEL_CRUDO, "first_name": "X", "user_id": 9999}  # de otra persona
    await bot.enviar(a, {"message": {"message_id": 1, "from": {"id": 1002}, "chat": {"id": 1002}, "contact": contacto}})
    assert await _fila(db_superuser, a.tenant_id, "1002") is None


async def test_si_el_telefono_matchea_una_alta_manual_la_vincula_sin_duplicar(pool_bot, db_superuser, tenants):
    a, b = tenants
    manual_a = await db_superuser.fetchval(
        "insert into public.end_customers (tenant_id, phone, name, telefono_confiable) "
        "values ($1, $2, 'Carga Manual', true) returning id",
        a.tenant_id,
        TEL,
    )
    manual_b = await db_superuser.fetchval(
        "insert into public.end_customers (tenant_id, phone, name, telefono_confiable) "
        "values ($1, $2, 'Otro Tenant', true) returning id",
        b.tenant_id,
        TEL,
    )
    bot = Bot(pool_bot)
    await bot.texto(a, "1003", "hola")
    await bot.contacto(a, "1003", "+54 9 11 0000-0000")
    filas = await db_superuser.fetch("select id from public.end_customers where tenant_id = $1", a.tenant_id)
    assert [f["id"] for f in filas] == [manual_a]
    assert await _canales(db_superuser, manual_a) == [("telegram", "1003", True)]
    (vinculo,) = await _auditorias(db_superuser, a.tenant_id, "link_customer_channel")
    assert (vinculo["actor_id"], vinculo["entity_id"]) == (manual_a, manual_a)
    # tenía nombre: el alta termina ahí
    assert (
        await db_superuser.fetchval("select name from public.end_customers where id = $1", manual_a)
    ) == "Carga Manual"
    # la fila del otro tenant con el mismo teléfono no se tocó
    assert await _canales(db_superuser, manual_b) == []


async def _como(conectar_como, rol: str, tenant, sql: str, *args):
    """Una sentencia con el rol de una app y el contexto de su negocio, como la corre ese servicio."""
    conn = await conectar_como(rol)
    async with conn.transaction():
        await conn.execute("select set_config('app.current_tenant_id', $1, true)", str(tenant))
        return await conn.fetchval(sql, *args)


INSERTAR_FICHA = "insert into public.end_customers (tenant_id, phone, name) values ($1, $2, $3) returning id"
CAMBIAR_TELEFONO = "update public.end_customers set phone = $2 where id = $1 returning id"


async def test_un_telefono_escrito_en_la_web_no_une_ni_muestra_la_ficha_ajena(
    pool_bot, db_superuser, tenants, conectar_como
):
    a, _ = tenants
    # alguien reservó en la web escribiendo el número de otra persona
    ajena = await _como(conectar_como, "web_reservas", a.tenant_id, INSERTAR_FICHA, a.tenant_id, TEL, "Pedro Ajeno")
    servicio = await db_superuser.fetchval(
        "insert into public.services (tenant_id, name, duration_minutes, price) "
        "values ($1, 'Servicio De Pedro', 30, 100) returning id",
        a.tenant_id,
    )
    profesional = await db_superuser.fetchval(
        "insert into public.professionals (tenant_id, name) values ($1, 'Lucia') returning id", a.tenant_id
    )
    inicio = datetime.now(timezone.utc) + timedelta(days=2)  # noqa: UP017
    await db_superuser.execute(
        "insert into public.bookings (tenant_id, end_customer_id, service_id, professional_id, time_range, status) "
        "values ($1, $2, $3, $4, tstzrange($5, $6), 'confirmed')",
        a.tenant_id,
        ajena,
        servicio,
        profesional,
        inicio,
        inicio + timedelta(minutes=30),
    )

    bot = Bot(pool_bot)
    llamadas = await bot.texto(a, "1070", "hola")
    llamadas += await bot.contacto(a, "1070", TEL_CRUDO)
    llamadas += await bot.texto(a, "1070", "Ana Prueba")
    llamadas += await bot.texto(a, "1070", "mis turnos")
    llamadas += await bot.texto(a, "1070", "mis datos")

    propia = await _fila(db_superuser, a.tenant_id, "1070")
    assert propia["id"] != ajena
    assert (propia["phone"], propia["name"], propia["telefono_confiable"]) == (TEL, "Ana Prueba", True)
    assert await _canales(db_superuser, ajena) == []
    assert await _auditorias(db_superuser, a.tenant_id, "link_customer_channel") == []
    dicho = " ".join(_textos(llamadas))
    assert "Pedro" not in dicho and "Servicio De Pedro" not in dicho


@pytest.mark.parametrize(
    ("usuario", "rol_que_carga", "rol_que_cambia", "une"),
    [
        ("1071", "dashboard_service", None, True),  # lo cargó el negocio
        ("1072", "web_reservas", "dashboard_service", True),  # el negocio lo corrigió
        ("1073", "dashboard_service", "web_reservas", False),  # el cliente lo cambió desde la web
    ],
)
async def test_une_solo_por_un_numero_que_cargo_el_negocio(
    pool_bot, db_superuser, tenants, conectar_como, usuario, rol_que_carga, rol_que_cambia, une
):
    a, _ = tenants
    inicial = TEL if rol_que_cambia is None else TEL_B
    ficha = await _como(conectar_como, rol_que_carga, a.tenant_id, INSERTAR_FICHA, a.tenant_id, inicial, "Ficha")
    if rol_que_cambia is not None:
        await _como(conectar_como, rol_que_cambia, a.tenant_id, CAMBIAR_TELEFONO, ficha, TEL)

    bot = Bot(pool_bot)
    await bot.texto(a, usuario, "hola")
    await bot.contacto(a, usuario, TEL_CRUDO)

    if not une:
        await bot.texto(a, usuario, "Persona Nueva")
    propia = await _fila(db_superuser, a.tenant_id, usuario)
    assert (propia["id"] == ficha) is une
    assert await _canales(db_superuser, ficha) == ([("telegram", usuario, True)] if une else [])


async def test_la_web_no_marca_su_numero_imitando_la_constancia_de_una_union(db_superuser, tenants, conectar_como):
    a, _ = tenants
    ficha = await _como(conectar_como, "web_reservas", a.tenant_id, INSERTAR_FICHA, a.tenant_id, TEL, "Web")
    otra = uuid.uuid4()
    conn = await conectar_como("web_reservas")
    async with conn.transaction():
        await conn.execute("select set_config('app.current_tenant_id', $1, true)", str(a.tenant_id))
        await conn.execute("select set_config('app.telefono_confiable_borrado', $1, true)", f"{otra} {TEL}")
        await conn.execute(
            "select public.write_audit_log('customers_merged', 'end_customers', $1, $2::jsonb, $3)",
            ficha,
            json.dumps({"absorbida_id": str(otra)}),
            a.tenant_id,
        )
    assert await db_superuser.fetchval("select telefono_confiable from public.end_customers where id = $1", ficha) is (
        False
    )


async def test_una_alta_manual_ya_vinculada_a_otra_cuenta_no_se_pisa(pool_bot, db_superuser, tenants):
    a, _ = tenants
    ocupada = await db_superuser.fetchval(
        "insert into public.end_customers (tenant_id, phone, name, telefono_confiable) "
        "values ($1, $2, 'Titular', true) returning id",
        a.tenant_id,
        TEL,
    )
    await db_superuser.execute(
        "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
        "values ($1, $2, 'telegram', '2000', now())",
        a.tenant_id,
        ocupada,
    )
    bot = Bot(pool_bot)
    await _alta_completa(bot, a, "1004")
    assert await _canales(db_superuser, ocupada) == [("telegram", "2000", True)]
    assert (await _fila(db_superuser, a.tenant_id, "1004"))["id"] != ocupada


async def test_mis_datos_devuelve_solo_los_propios_y_nada_de_otro_cliente_ni_tenant(pool_bot, db_superuser, tenants):
    a, b = tenants
    bot = Bot(pool_bot)
    await _alta_completa(bot, a, "1005", TEL_CRUDO, "Ana Prueba")
    await _alta_completa(bot, b, "1005", "5491100000011", "Beto Otro")  # mismo usuario de canal, otro tenant
    await _alta_completa(bot, a, "1006", "5491100000022", "Carla Tercera")
    await db_superuser.execute(
        'update public.end_customers set extra_data = \'{"preferencia": "tarde"}\'::jsonb where id = $1',
        (await _fila(db_superuser, a.tenant_id, "1005"))["id"],
    )

    (texto,) = _textos(await bot.texto(a, "1005", "mis datos"))
    assert TEL in texto and "Ana Prueba" in texto and "preferencia" in texto
    for ajeno in (TEL_B, "Beto Otro", "Carla Tercera", "00022"):
        assert ajeno not in texto
    (texto_b,) = _textos(await bot.texto(b, "1005", "mis datos"))
    assert TEL_B in texto_b and "Beto Otro" in texto_b and "Ana Prueba" not in texto_b


async def _escenario_calendar(db_superuser, tenant, cliente):
    """Profesional con integración de Calendar, un turno confirmado con evento y uno pending futuro."""
    prof, serv = uuid.uuid4(), uuid.uuid4()
    inicio = datetime.now(timezone.utc) + timedelta(days=30)  # noqa: UP017
    await db_superuser.execute(
        "insert into public.professionals (id, tenant_id, name) values ($1, $2, 'Prof')", prof, tenant
    )
    await db_superuser.execute(
        "insert into public.services (id, tenant_id, name, duration_minutes, price) values ($1, $2, 'Corte', 30, 10)",
        serv,
        tenant,
    )
    integracion = await db_superuser.fetchval(
        "insert into public.tenant_integrations (tenant_id, integration_type, professional_id) "
        "values ($1, 'google_calendar', $2) returning id",
        tenant,
        prof,
    )
    evento = f"evt-{uuid.uuid4().hex[:10]}"
    confirmado, pendiente = uuid.uuid4(), uuid.uuid4()
    await db_superuser.execute(
        "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
        "status, google_calendar_event_id) values ($1, $2, $3, $4, $5, tstzrange($6, $7), 'confirmed', $8)",
        confirmado, tenant, cliente, serv, prof, inicio, inicio + timedelta(minutes=30), evento,
    )  # fmt: skip
    await db_superuser.execute(
        "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
        "status, pending_expires_at) values ($1, $2, $3, $4, $5, tstzrange($6, $7), 'pending', $8)",
        pendiente, tenant, cliente, serv, prof, inicio + timedelta(days=1),
        inicio + timedelta(days=1, minutes=30), inicio - timedelta(days=1),
    )  # fmt: skip
    return {"integracion": integracion, "evento": evento, "pendiente": pendiente, "confirmado": confirmado}


class CalendarioEspia:
    """Calendar simulado: anota qué le pidieron y si el borrado ya estaba confirmado en la base al pedírselo."""

    def __init__(self, db, tenant, cliente, fallidos=()) -> None:
        self.db, self.tenant, self.cliente, self._fallidos = db, tenant, cliente, list(fallidos)
        self.pares: list = []
        self.telefono_al_limpiar = "sin llamar"

    async def anonimizar_eventos(self, pares, texto):
        self.pares += pares
        # el superusuario solo ve datos confirmados: si ya es null, la anonimización estaba commiteada
        self.telefono_al_limpiar = await self.db.fetchval(
            "select phone from public.end_customers where id = $1", self.cliente
        )
        return self._fallidos


async def test_borrar_mis_datos_confirma_anonimiza_y_limpia_calendar_despues_del_commit(
    pool_bot, db_superuser, tenants
):
    a, b = tenants
    setup = Bot(pool_bot)
    await _alta_completa(setup, a, "1007")
    await _alta_completa(setup, b, "1007", "5491100000011", "Beto Otro")
    cliente = (await _fila(db_superuser, a.tenant_id, "1007"))["id"]
    datos = await _escenario_calendar(db_superuser, a.tenant_id, cliente)
    espia = CalendarioEspia(
        db_superuser, a.tenant_id, cliente, [EventoNoLimpiado(datos["integracion"], datos["evento"], "token_vencido")]
    )
    bot = Bot(pool_bot, espia)

    llamadas = await bot.texto(a, "1007", "borrar mis datos")
    assert len(llamadas[0]["cuerpo"]["reply_markup"]["inline_keyboard"]) == 2
    assert (
        await db_superuser.fetchval("select phone from public.end_customers where id = $1", cliente)
    ) == TEL  # aún no

    textos = _textos(await bot.boton(a, "1007", flujo.CB_BORRAR_SI))
    assert textos == [flujo.TEXTO_BORRADO]
    fila = await db_superuser.fetchrow("select * from public.end_customers where id = $1", cliente)
    assert (fila["phone"], fila["name"]) == (None, None)
    assert fila["deleted_at"] is not None and fila["channel_user_hash"]
    assert await _canales(db_superuser, cliente) == []  # los canales se borran con la ficha
    # el turno pending futuro se canceló (lo hace la función SQL) y el confirmado quedó
    estados = {
        r["id"]: r["status"]
        for r in await db_superuser.fetch("select id, status from public.bookings where end_customer_id = $1", cliente)
    }
    assert estados == {datos["pendiente"]: "cancelled", datos["confirmado"]: "confirmed"}
    # Calendar: se limpió el evento del cliente, con el borrado ya commiteado
    # (el pending cancelado nunca guardó id: se prueba con su id determinístico)
    assert sorted(espia.pares, key=lambda par: par[1]) == sorted(
        [(datos["integracion"], datos["evento"]), (datos["integracion"], id_evento_de_turno(datos["pendiente"]))],
        key=lambda par: par[1],
    )
    assert espia.telefono_al_limpiar is None
    # el fallo de limpieza quedó auditado con event_id y motivo, sin PII
    auditoria = await db_superuser.fetch(
        "select metadata from public.audit_log where tenant_id = $1 and action = 'calendar_scrub_failed'", a.tenant_id
    )
    assert [json.loads(f["metadata"]) for f in auditoria] == [
        {"event_id": datos["evento"], "motivo": "token_vencido", "integration_id": str(datos["integracion"])}
    ]
    # el cliente del otro tenant (mismo usuario de canal) no se tocó
    assert (await _fila(db_superuser, b.tenant_id, "1007"))["phone"] == TEL_B
    # "mis datos" ya no encuentra nada del cliente borrado
    assert _textos(await bot.texto(a, "1007", "mis datos")) == [flujo.TEXTO_SIN_DATOS]


async def test_cancelar_el_borrado_no_toca_nada(pool_bot, db_superuser, tenants):
    a, _ = tenants
    bot = Bot(pool_bot)
    await _alta_completa(bot, a, "1008")
    await bot.texto(a, "1008", "borrar mis datos")
    assert _textos(await bot.boton(a, "1008", flujo.CB_BORRAR_NO)) == [flujo.TEXTO_BORRADO_CANCELADO]
    assert (await _fila(db_superuser, a.tenant_id, "1008"))["phone"] == TEL


async def _borrar(bot, e, usuario: str) -> None:
    await bot.texto(e, usuario, "borrar mis datos")
    await bot.boton(e, usuario, flujo.CB_BORRAR_SI)


async def test_recontacto_reactivar_restaura_el_canal_borra_el_hash_y_pide_de_nuevo_los_datos(
    pool_bot, db_superuser, tenants
):
    a, _ = tenants
    bot = Bot(pool_bot)
    await _alta_completa(bot, a, "1009")
    id_ = (await _fila(db_superuser, a.tenant_id, "1009"))["id"]
    await _borrar(bot, a, "1009")

    llamadas = await bot.texto(a, "1009", "hola de nuevo")
    botones = llamadas[0]["cuerpo"]["reply_markup"]["inline_keyboard"]
    assert [b[0]["callback_data"] for b in botones] == [flujo.CB_REACTIVAR, flujo.CB_EMPEZAR_DE_CERO]
    # sin respuesta, nada se reactivó
    fila = await db_superuser.fetchrow("select * from public.end_customers where id = $1", id_)
    assert fila["channel_user_hash"] and fila["deleted_at"] is not None
    assert await _canales(db_superuser, id_) == []

    llamadas = await bot.boton(a, "1009", flujo.CB_REACTIVAR)
    fila = await db_superuser.fetchrow("select * from public.end_customers where id = $1", id_)
    assert (fila["channel_user_hash"], fila["deleted_at"]) == (None, None)
    assert await _canales(db_superuser, id_) == [("telegram", "1009", True)]
    (constancia,) = await _auditorias(db_superuser, a.tenant_id, "reactivate_end_customer")
    assert (constancia["actor_type"], constancia["actor_id"], constancia["entity_id"]) == ("bot", id_, id_)
    assert (fila["phone"], fila["name"]) == (None, None)  # se vuelven a pedir
    assert llamadas[-1]["cuerpo"]["reply_markup"]["keyboard"][0][0]["request_contact"] is True
    await bot.contacto(a, "1009", "5491100000033")
    await bot.texto(a, "1009", "Ana Nueva")
    fila = await db_superuser.fetchrow("select * from public.end_customers where id = $1", id_)
    assert (fila["phone"], fila["name"]) == ("+5491100000033", "Ana Nueva")
    assert (
        await db_superuser.fetchval("select count(*) from public.end_customers where tenant_id = $1", a.tenant_id) == 1
    )


async def test_recontacto_empezar_de_cero_crea_fila_nueva_y_la_vieja_queda_dormida(pool_bot, db_superuser, tenants):
    a, _ = tenants
    bot = Bot(pool_bot)
    await _alta_completa(bot, a, "1010")
    vieja = (await _fila(db_superuser, a.tenant_id, "1010"))["id"]
    await _borrar(bot, a, "1010")

    await bot.texto(a, "1010", "hola")
    await bot.boton(a, "1010", flujo.CB_EMPEZAR_DE_CERO)
    await bot.contacto(a, "1010", "5491100000044")
    await bot.texto(a, "1010", "Ana Otra Vez")
    nueva = await _fila(db_superuser, a.tenant_id, "1010")
    assert nueva["id"] != vieja and nueva["phone"] == "+5491100000044"
    dormida = await db_superuser.fetchrow("select * from public.end_customers where id = $1", vieja)
    assert dormida["channel_user_hash"] and dormida["deleted_at"] is not None and dormida["phone"] is None
    assert await _canales(db_superuser, vieja) == []
    assert await _canales(db_superuser, nueva["id"]) == [("telegram", "1010", True)]


async def test_el_recontacto_no_cruza_tenants(pool_bot, db_superuser, tenants):
    a, b = tenants
    bot = Bot(pool_bot)
    await _alta_completa(bot, a, "1011")
    await _borrar(bot, a, "1011")
    # en el otro tenant es una persona nueva: no hay perfil dormido que ofrecer
    llamadas = await bot.texto(b, "1011", "hola")
    assert llamadas[0]["cuerpo"]["reply_markup"]["keyboard"][0][0]["request_contact"] is True


async def test_una_persona_de_la_web_con_el_mismo_email_no_se_une_en_el_bot_salvo_por_un_telefono_del_negocio(
    pool_bot, db_superuser, tenants
):
    a, _ = tenants
    web = await db_superuser.fetchval(
        "insert into public.end_customers (tenant_id, phone, name, email, telefono_confiable) "
        "values ($1, $2, 'Ana Web', 'ana@ejemplo.com', true) returning id",
        a.tenant_id,
        TEL_B,
    )
    await db_superuser.execute(
        "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
        "values ($1, $2, 'email', 'ana@ejemplo.com', now())",
        a.tenant_id,
        web,
    )
    bot = Bot(pool_bot)
    # otro teléfono: es otra ficha, aunque el nombre sea el mismo
    await _alta_completa(bot, a, "1020", TEL_CRUDO, "Ana Web")
    otra = await _fila(db_superuser, a.tenant_id, "1020")
    assert otra["id"] != web and otra["email"] is None
    assert await _canales(db_superuser, web) == [("email", "ana@ejemplo.com", True)]
    # mismo teléfono que el negocio le cargó a la ficha de la web: se une (§2.8) y conserva su canal de email
    await bot.texto(a, "1021", "hola")
    await bot.contacto(a, "1021", TEL_B.removeprefix("+"))
    assert await _canales(db_superuser, web) == [("email", "ana@ejemplo.com", True), ("telegram", "1021", True)]
    assert (await _fila(db_superuser, a.tenant_id, "1021"))["id"] == web


async def test_una_ficha_con_dos_canales_ve_los_mismos_datos_desde_cualquiera(pool_bot, db_superuser, tenants):
    a, _ = tenants
    bot = Bot(pool_bot)
    await _alta_completa(bot, a, "1022", TEL_CRUDO, "Ana Dos Canales")
    ficha = (await _fila(db_superuser, a.tenant_id, "1022"))["id"]
    await db_superuser.execute(
        "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
        "values ($1, $2, 'telegram', '1023', now())",
        a.tenant_id,
        ficha,
    )
    (desde_uno,) = _textos(await bot.texto(a, "1022", "mis datos"))
    (desde_otro,) = _textos(await bot.texto(a, "1023", "mis datos"))
    assert desde_uno == desde_otro and "Ana Dos Canales" in desde_uno


async def test_un_canal_de_otro_tenant_nunca_identifica_a_la_persona(pool_bot, db_superuser, tenants):
    a, b = tenants
    bot = Bot(pool_bot)
    await _alta_completa(bot, a, "1024", TEL_CRUDO, "Ana Del Negocio A")
    # en el negocio B ese mismo usuario es nadie: no ve datos de A y su alta es una ficha aparte
    assert _textos(await bot.texto(b, "1024", "mis datos")) == [flujo.TEXTO_SIN_DATOS]
    await _alta_completa(bot, b, "1024", TEL_CRUDO, "Ana Del Negocio B")
    ficha_a, ficha_b = await _fila(db_superuser, a.tenant_id, "1024"), await _fila(db_superuser, b.tenant_id, "1024")
    assert ficha_a["id"] != ficha_b["id"] and ficha_a["name"] == "Ana Del Negocio A"
    # las constancias de cada alta quedaron en el tenant que corresponde
    for tenant, ficha in ((a.tenant_id, ficha_a), (b.tenant_id, ficha_b)):
        (alta,) = await _auditorias(db_superuser, tenant, "create_end_customer")
        assert alta["entity_id"] == ficha["id"]


async def test_la_base_no_admite_un_canal_de_telegram_declarado_sin_verificar(pool_bot, db_superuser, tenants):
    a, _ = tenants
    ficha = await db_superuser.fetchval(
        "insert into public.end_customers (tenant_id, phone, name) values ($1, $2, 'Declarada') returning id",
        a.tenant_id,
        TEL,
    )
    with pytest.raises(asyncpg.CheckViolationError):
        await db_superuser.execute(
            "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador) "
            "values ($1, $2, 'telegram', '1025')",
            a.tenant_id,
            ficha,
        )
    assert await _canales(db_superuser, ficha) == []


async def test_el_bot_no_adopta_un_canal_declarado_y_crea_uno_verificado_desde_quien_escribe(
    pool_bot, db_superuser, tenants
):
    """Un email declarado de la ficha del negocio no se toca: el bot crea una persona nueva con su Telegram."""
    a, _ = tenants
    ficha = await db_superuser.fetchval(
        "insert into public.end_customers (tenant_id, phone, name) values ($1, $2, 'Declarada') returning id",
        a.tenant_id,
        TEL,
    )
    await db_superuser.execute(
        "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador) "
        "values ($1, $2, 'email', 'declarada@ejemplo.com')",
        a.tenant_id,
        ficha,
    )
    bot = Bot(pool_bot)
    await _alta_completa(bot, a, "1025", telefono="+5491100009999", nombre="Otra Persona")
    # la ficha declarada conserva su email sin verificar: el bot no lo toca ni lo audita
    assert await _canales(db_superuser, ficha) == [("email", "declarada@ejemplo.com", False)]
    assert await _auditorias(db_superuser, a.tenant_id, "verify_customer_channel") == []
    nueva = (await _fila(db_superuser, a.tenant_id, "1025"))["id"]
    assert nueva != ficha
    assert await _canales(db_superuser, nueva) == [("telegram", "1025", True)]


async def test_borrar_con_canales_de_web_y_telegram_los_borra_todos_y_el_recontacto_sigue_andando(
    pool_bot, db_superuser, tenants
):
    a, _ = tenants
    bot = Bot(pool_bot)
    await _alta_completa(bot, a, "1026")
    ficha = (await _fila(db_superuser, a.tenant_id, "1026"))["id"]
    await db_superuser.execute(
        "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
        "values ($1, $2, 'email', 'borrar@ejemplo.com', now())",
        a.tenant_id,
        ficha,
    )
    await _borrar(bot, a, "1026")
    assert await _canales(db_superuser, ficha) == []
    # el recontacto reconoce a la persona por su usuario de Telegram
    llamadas = await bot.texto(a, "1026", "hola de nuevo")
    botones = llamadas[0]["cuerpo"]["reply_markup"]["inline_keyboard"]
    assert [b[0]["callback_data"] for b in botones] == [flujo.CB_REACTIVAR, flujo.CB_EMPEZAR_DE_CERO]


async def test_reactivar_solo_con_el_usuario_que_corresponde_al_pseudonimo(pool_bot, db_superuser, tenants):
    a, _ = tenants
    bot = Bot(pool_bot)
    await _alta_completa(bot, a, "1027")
    ficha = (await _fila(db_superuser, a.tenant_id, "1027"))["id"]
    await _borrar(bot, a, "1027")
    async with tenant_tx(pool_bot, a.tenant_id) as conn:
        with pytest.raises(LookupError):
            await repositorio.reactivar(conn, a.tenant_id, ficha, "telegram", "9999")  # otro usuario
    assert await _canales(db_superuser, ficha) == []


async def test_dos_cuentas_con_el_mismo_telefono_se_serializan_y_la_segunda_no_toma_la_ficha(
    pool_bot, db_superuser, tenants, esperar_bloqueada
):
    a, _ = tenants
    manual = await db_superuser.fetchval(
        "insert into public.end_customers (tenant_id, phone, name, telefono_confiable) "
        "values ($1, $2, 'Carga Manual', true) returning id",
        a.tenant_id,
        TEL,
    )
    primera_dentro, soltar = asyncio.Event(), asyncio.Event()
    conexion_segunda = []

    async def primera():
        async with tenant_tx(pool_bot, a.tenant_id) as conn:
            try:
                ficha = await repositorio.vincular_alta_manual(conn, a.tenant_id, "telegram", "1030", TEL)
            finally:
                primera_dentro.set()
            await asyncio.wait_for(soltar.wait(), 30)  # sigue sin commitear
            return ficha

    async def segunda():
        await asyncio.wait_for(primera_dentro.wait(), 30)
        async with tenant_tx(pool_bot, a.tenant_id) as conn:
            conexion_segunda.append(conn)
            return await repositorio.vincular_alta_manual(conn, a.tenant_id, "telegram", "1031", TEL)

    t1, t2 = asyncio.create_task(primera()), asyncio.create_task(segunda())
    await asyncio.wait_for(primera_dentro.wait(), 30)

    async def segunda_con_conexion():
        while not conexion_segunda:  # noqa: ASYNC110 - la conexión la toma el pool, no avisa
            assert not t2.done(), "la segunda vinculación terminó sin conexión"
            await asyncio.sleep(0)

    await asyncio.wait_for(segunda_con_conexion(), 30)
    # espera el lock del mismo teléfono en vez de seguir con una instantánea vieja
    await esperar_bloqueada(db_superuser, conexion_segunda[0], t2)
    soltar.set()
    ficha1, ficha2 = await asyncio.gather(t1, t2)
    assert ficha1 is not None and ficha1.id == manual
    assert ficha2 is None  # la ficha ya tiene canal de chat: no se la lleva otra cuenta
    assert await _canales(db_superuser, manual) == [("telegram", "1030", True)]


async def test_borrar_con_dos_cuentas_borra_las_sesiones_de_ambas_y_el_recontacto_vale_para_la_que_lo_pidio(
    pool_bot, db_superuser, tenants
):
    a, _ = tenants
    bot = Bot(pool_bot)
    await _alta_completa(bot, a, "1060")
    ficha = (await _fila(db_superuser, a.tenant_id, "1060"))["id"]
    await db_superuser.execute(
        "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
        "values ($1, $2, 'telegram', '1061', now())",
        a.tenant_id,
        ficha,
    )
    for usuario in ("1060", "1061"):  # una sesión por cuenta, con el identificador en claro
        await db_superuser.execute(
            "insert into public.bot_sessions (tenant_id, channel, channel_user_id) values ($1, 'telegram', $2) "
            "on conflict do nothing",
            a.tenant_id,
            usuario,
        )
    sesiones = "select count(*) from public.bot_sessions where tenant_id = $1 and channel_user_id = any($2::text[])"
    assert await db_superuser.fetchval(sesiones, a.tenant_id, ["1060", "1061"]) == 2

    await _borrar(bot, a, "1061")  # el pedido viene de la segunda cuenta
    assert await db_superuser.fetchval(sesiones, a.tenant_id, ["1060", "1061"]) == 0
    assert await _canales(db_superuser, ficha) == []
    # el pseudónimo es el de la cuenta que lo pidió: desde ella se ofrece el recontacto
    llamadas = await bot.texto(a, "1061", "hola de nuevo")
    botones = llamadas[0]["cuerpo"]["reply_markup"]["inline_keyboard"]
    assert [b[0]["callback_data"] for b in botones] == [flujo.CB_REACTIVAR, flujo.CB_EMPEZAR_DE_CERO]
