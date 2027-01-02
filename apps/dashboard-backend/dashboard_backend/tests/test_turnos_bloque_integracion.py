"""Cancelación en bloque por email contra Postgres real con el rol `dashboard_service` (sin superusuario).

Cubre lo que una conexión falsa no puede: el estado que queda en la base, el `audit_log` con el actor, los avisos en
el outbox, el aislamiento entre dos negocios con RLS, dos pedidos simultáneos sobre los mismos turnos y el tope.
Datos ficticios; Calendar y Telegram van simulados (sin red).
"""

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone  # noqa: UP017 (el entorno local puede ser 3.10)

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

from dashboard_backend import gestion_turnos as g  # noqa: E402
from dashboard_backend.tests.soporte import ORIGEN, http, token  # noqa: E402
from dashboard_backend.tests.soporte_turnos import app_con_pool  # noqa: E402

RUTA = "/turnos/cancelar-por-email"
BASE = datetime.now(timezone.utc).replace(microsecond=0, second=0, minute=0) + timedelta(days=30)  # noqa: UP017
DURACION = timedelta(minutes=30)
MOTIVO = "El local cierra por refacciones"


class _PoolDeUnaConexion:
    def __init__(self, conn):
        self._conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self._conn


class _PoolDeVarias:
    """Pool mínimo con conexiones distintas: lo que hace falta para probar pedidos realmente simultáneos."""

    def __init__(self, conns):
        self._libres: asyncio.Queue = asyncio.Queue()
        for c in conns:
            self._libres.put_nowait(c)

    @asynccontextmanager
    async def acquire(self):
        conn = await self._libres.get()
        try:
            yield conn
        finally:
            self._libres.put_nowait(conn)


async def _negocio(db, sufijo, letra, email):
    """Un negocio con una ficha con ese email (Telegram verificado), un servicio y un profesional que lo ofrece."""
    t = uuid.uuid4()
    await db.execute(
        "insert into public.tenants (id, name, slug) values ($1, $2, $3)", t, letra.upper(), f"it-blq-{letra}-{sufijo}"
    )
    cliente, servicio, profesional = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await db.execute(
        "insert into public.end_customers (id, tenant_id, phone, name, email) "
        "values ($1, $2, $3, 'Cliente de prueba', $4)",
        cliente,
        t,
        f"+54911555{uuid.uuid4().int % 10**7:07d}",
        email,
    )
    await db.execute(
        "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
        "values ($1, $2, 'telegram', $3, now())",
        t,
        cliente,
        f"chat-{uuid.uuid4().hex[:8]}",
    )
    await db.execute(
        "insert into public.services (id, tenant_id, name, duration_minutes, price) values ($1, $2, 'Corte', 30, 10)",
        servicio,
        t,
    )
    await db.execute(
        "insert into public.professionals (id, tenant_id, name) values ($1, $2, 'Profesional')", profesional, t
    )
    await db.execute(
        "insert into public.professional_services (tenant_id, professional_id, service_id, confirmation_mode) "
        "values ($1, $2, $3, 'approval')",
        t,
        profesional,
        servicio,
    )
    return {"tenant": t, "cliente": cliente, "servicio": servicio, "profesional": profesional, "email": email}


@pytest.fixture
async def escenario(db_superuser):
    """Negocios A y B con la MISMA ficha de email. En A: owner, `aprobador`, `lectura` y `sin`. En B: su owner."""
    sufijo = uuid.uuid4().hex[:8]
    email = f"{uuid.uuid4().hex[:12]}@prueba.invalid"
    a = await _negocio(db_superuser, sufijo, "a", email)
    b = await _negocio(db_superuser, sufijo, "b", email)
    permisos = {
        "owner": (a, None),
        "aprobador": (a, ("approve_bookings", "view_bookings")),
        "lectura": (a, ("view_bookings",)),
        "sin": (a, ()),
        "b_owner": (b, None),
    }
    usuarios: dict[str, uuid.UUID] = {}
    for nombre, (datos, claves) in permisos.items():
        auth_id = uuid.uuid4()
        await db_superuser.execute(
            "insert into auth.users (id, email) values ($1, $2)", auth_id, f"{auth_id.hex[:12]}@prueba.invalid"
        )
        tu = await db_superuser.fetchval(
            "insert into public.tenant_users (tenant_id, auth_user_id, is_owner, aceptada_at) "
            "values ($1, $2, $3, now()) returning id",
            datos["tenant"],
            auth_id,
            claves is None,
        )
        for clave in claves or ():
            await db_superuser.execute(
                "insert into public.tenant_user_permissions (tenant_user_id, permission_key) values ($1, $2)", tu, clave
            )
        usuarios[nombre] = auth_id
    tenants = [a["tenant"], b["tenant"]]
    try:
        yield {"a": a, "b": b, "usuarios": usuarios}
    finally:
        # Las filas del outbox y del registro de envíos se borran siempre, aunque el test haya fallado.
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            for tabla in (
                "notification_outbox",
                "notifications_log",
                "audit_log",
                "bookings",
                "canales_cliente",
                "professional_services",
                "professionals",
                "services",
                "end_customers",
                "tenant_user_permissions",
                "tenant_users",
            ):
                await db_superuser.execute(f"delete from public.{tabla} where tenant_id = any($1::uuid[])", tenants)
            await db_superuser.execute("delete from public.tenants where id = any($1::uuid[])", tenants)
            await db_superuser.execute("delete from auth.users where id = any($1::uuid[])", list(usuarios.values()))


@pytest.fixture
async def dashboard(conectar_como):
    return await conectar_como("dashboard_service")


def _h(escenario, quien):
    owner = quien in ("owner", "b_owner")
    tenant = escenario["b" if quien == "b_owner" else "a"]["tenant"]
    return {
        "Origin": ORIGEN,
        "Cookie": "__Host-dash_acceso="
        + token(
            user_id=escenario["usuarios"][quien],
            tenant_id=tenant,
            is_owner=owner,
            aal="aal2" if owner else "aal1",
        ),
    }


def _cuerpo(datos, cantidad, **cambios):
    cuerpo = {"email": datos["email"], "confirmar": True, "cantidad_esperada": cantidad, "motivo": MOTIVO}
    cuerpo.update(cambios)
    return cuerpo


async def _turno(db, datos, inicio, estado="confirmed"):
    turno = uuid.uuid4()
    await db.execute(
        "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status, "
        "pending_expires_at) values ($1, $2, $3, $4, $5, tstzrange($6, $7), $8, $9)",
        turno,
        datos["tenant"],
        datos["cliente"],
        datos["servicio"],
        datos["profesional"],
        inicio,
        inicio + DURACION,
        estado,
        datetime.now(timezone.utc) + timedelta(days=20) if estado == "pending" else None,  # noqa: UP017
    )
    return turno


async def _estados(db, datos):
    filas = await db.fetch(
        "select id, status from public.bookings where tenant_id = $1 order by lower(time_range)", datos["tenant"]
    )
    return [f["status"] for f in filas]


async def _auditoria(db, datos):
    # Por `chain_seq` y no por `created_at`: un pedido deja todas sus filas en una transacción, con la misma hora.
    return await db.fetch(
        "select action, actor_type, actor_id, entity, entity_id, metadata from public.audit_log "
        "where tenant_id = $1 and action in ('booking_cancelled', 'bookings_cancelled_in_bulk') order by chain_seq",
        datos["tenant"],
    )


async def _avisos(db, datos):
    """Los avisos; los repasos de Calendar que deja una cancelación sin evento guardado no son avisos."""
    return await db.fetch(
        "select template, status from public.notification_outbox "
        "where tenant_id = $1 and template <> 'sincronizacion_calendar'",
        datos["tenant"],
    )


async def test_la_vista_previa_cuenta_y_no_cambia_nada(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, calendario, bot = app_con_pool(_PoolDeUnaConexion(dashboard))
    await _turno(db_superuser, a, BASE)
    await _turno(db_superuser, a, BASE + timedelta(hours=1), "pending")
    r = await http(app).post(RUTA, headers=_h(escenario, "aprobador"), json={"email": a["email"].upper()})
    assert r.status_code == 200, r.text
    assert r.json()["cantidad"] == 2 and r.json()["confirmada"] is False and r.json()["canceladas"] == 0
    assert await _estados(db_superuser, a) == ["confirmed", "pending"]
    assert await _auditoria(db_superuser, a) == [] and await _avisos(db_superuser, a) == []
    assert not calendario.llamadas and not bot.mensajes


async def test_confirmar_cancela_los_futuros_audita_con_el_actor_y_encola_los_avisos(
    dashboard, db_superuser, escenario
):
    a = escenario["a"]
    app, _, bot = app_con_pool(_PoolDeUnaConexion(dashboard))
    await _turno(db_superuser, a, BASE)
    await _turno(db_superuser, a, BASE + timedelta(hours=1), "pending")
    # No cuentan: uno ya cancelado, uno completado y uno del pasado.
    await _turno(db_superuser, a, BASE + timedelta(hours=2), "cancelled")
    await _turno(db_superuser, a, BASE + timedelta(hours=3), "completed")
    ayer = datetime.now(timezone.utc).replace(microsecond=0, second=0, minute=0) - timedelta(days=2)  # noqa: UP017
    await _turno(db_superuser, a, ayer)
    r = await http(app).post(RUTA, headers=_h(escenario, "aprobador"), json=_cuerpo(a, 2))
    assert r.status_code == 200, r.text
    assert (r.json()["canceladas"], r.json()["omitidas"], r.json()["restantes"]) == (2, 0, 0)
    estados = {
        f["id"]: f["status"]
        for f in await db_superuser.fetch("select id, status from public.bookings where tenant_id = $1", a["tenant"])
    }
    assert sorted(estados.values()) == ["cancelled", "cancelled", "cancelled", "completed", "confirmed"]
    pasado = await db_superuser.fetchval(
        "select status from public.bookings where tenant_id = $1 and lower(time_range) < now()", a["tenant"]
    )
    assert pasado == "confirmed"
    auditoria = await _auditoria(db_superuser, a)
    assert [f["action"] for f in auditoria] == ["booking_cancelled", "booking_cancelled", "bookings_cancelled_in_bulk"]
    assert all(f["actor_type"] == "staff" and f["actor_id"] == escenario["usuarios"]["aprobador"] for f in auditoria)
    resumen = auditoria[-1]
    assert resumen["entity"] == "end_customers" and resumen["entity_id"] == a["cliente"]
    assert json.loads(resumen["metadata"]) == {"motivo": MOTIVO, "canceladas": 2, "omitidas": 0, "restantes": 0}
    avisos = await _avisos(db_superuser, a)
    assert [(f["template"], f["status"]) for f in avisos] == [("turno_cancelado", "sent")]  # uno solo, agrupado
    assert len(bot.mensajes) == 1 and "2 turnos" in bot.mensajes[0]["text"]
    # El confirmado no guardaba id de evento: queda el repaso de Calendar, para más tarde.
    repasos = await db_superuser.fetch(
        "select status, next_attempt_at > now() as despues from public.notification_outbox "
        "where tenant_id = $1 and template = 'sincronizacion_calendar'",
        a["tenant"],
    )
    assert [(f["status"], f["despues"]) for f in repasos] == [("pending", True)]


async def test_la_fila_agrupada_del_outbox_lleva_los_turnos_cancelados_y_no_datos_del_cliente(
    dashboard, db_superuser, escenario
):
    a = escenario["a"]
    app, _, bot = app_con_pool(_PoolDeUnaConexion(dashboard))
    inicios = [BASE + timedelta(hours=i) for i in range(3)]
    for inicio in inicios:
        await _turno(db_superuser, a, inicio)
    r = await http(app).post(RUTA, headers=_h(escenario, "owner"), json=_cuerpo(a, 3))
    assert r.status_code == 200, r.text
    assert r.json()["canceladas"] == 3 and len(r.json()["turnos"]) == 3
    filas = await db_superuser.fetch(
        "select template, status, channel, params::text as params from public.notification_outbox "
        "where tenant_id = $1 and template <> 'sincronizacion_calendar'",
        a["tenant"],
    )
    assert [(f["template"], f["status"]) for f in filas] == [("turno_cancelado", "sent")]
    params = json.loads(filas[0]["params"])
    assert params["servicios"] == ["Corte"]
    assert [par[0] for par in params["turnos"]] == [int(i.timestamp()) for i in inicios]
    assert all(par[1] == 0 for par in params["turnos"])
    assert len(filas[0]["params"]) <= 4000
    assert "Cliente de prueba" not in filas[0]["params"] and a["email"] not in filas[0]["params"]
    assert len(bot.mensajes) == 1 and "3 turnos" in bot.mensajes[0]["text"]


async def test_cancelar_cero_turnos_responde_200_y_no_deja_rastro(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, *_ = app_con_pool(_PoolDeUnaConexion(dashboard))
    r = await http(app).post(RUTA, headers=_h(escenario, "owner"), json=_cuerpo(a, 0))
    assert r.status_code == 200 and r.json()["canceladas"] == 0
    assert await _auditoria(db_superuser, a) == [] and await _avisos(db_superuser, a) == []


async def test_una_cantidad_desactualizada_no_cancela_nada(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, *_ = app_con_pool(_PoolDeUnaConexion(dashboard))
    await _turno(db_superuser, a, BASE)
    r = await http(app).post(RUTA, headers=_h(escenario, "owner"), json=_cuerpo(a, 2))
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "cantidad_distinta"
    assert await _estados(db_superuser, a) == ["confirmed"]
    assert await _auditoria(db_superuser, a) == [] and await _avisos(db_superuser, a) == []


@pytest.mark.parametrize("quien", ["lectura", "sin"])
async def test_sin_el_permiso_responde_403_y_no_toca_nada(dashboard, db_superuser, escenario, quien):
    a = escenario["a"]
    app, *_ = app_con_pool(_PoolDeUnaConexion(dashboard))
    await _turno(db_superuser, a, BASE)
    r = await http(app).post(RUTA, headers=_h(escenario, quien), json=_cuerpo(a, 1))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "permiso_denegado"
    assert await _estados(db_superuser, a) == ["confirmed"]
    assert await _auditoria(db_superuser, a) == [] and await _avisos(db_superuser, a) == []


async def test_aislamiento_el_otro_negocio_con_el_mismo_email_no_se_ve_ni_se_toca(dashboard, db_superuser, escenario):
    a, b = escenario["a"], escenario["b"]
    assert a["email"] == b["email"]
    app, *_ = app_con_pool(_PoolDeUnaConexion(dashboard))
    await _turno(db_superuser, a, BASE)
    await _turno(db_superuser, b, BASE)
    await _turno(db_superuser, b, BASE + timedelta(hours=1))
    # Desde A: ve y cancela solo lo suyo.
    vista = await http(app).post(RUTA, headers=_h(escenario, "owner"), json={"email": a["email"]})
    assert vista.json()["cantidad"] == 1
    r = await http(app).post(RUTA, headers=_h(escenario, "owner"), json=_cuerpo(a, 1))
    assert r.status_code == 200 and r.json()["canceladas"] == 1
    assert await _estados(db_superuser, a) == ["cancelled"]
    assert await _estados(db_superuser, b) == ["confirmed", "confirmed"]
    assert await _auditoria(db_superuser, b) == [] and await _avisos(db_superuser, b) == []
    # Desde B: ve los dos suyos (no el de A, que ya está cancelado) y A no cambia.
    vista = await http(app).post(RUTA, headers=_h(escenario, "b_owner"), json={"email": b["email"]})
    assert vista.json()["cantidad"] == 2
    r = await http(app).post(RUTA, headers=_h(escenario, "b_owner"), json=_cuerpo(b, 2))
    assert r.status_code == 200 and r.json()["canceladas"] == 2
    assert await _estados(db_superuser, a) == ["cancelled"]
    assert len(await _auditoria(db_superuser, a)) == 2  # el cancelado y el resumen: nada de lo de B


async def test_un_email_que_solo_existe_en_otro_negocio_cuenta_cero(dashboard, db_superuser, escenario):
    a = escenario["a"]
    otro = f"{uuid.uuid4().hex[:12]}@prueba.invalid"
    await db_superuser.execute(
        "update public.end_customers set email = $2 where id = $1", escenario["b"]["cliente"], otro
    )
    await _turno(db_superuser, escenario["b"], BASE)
    app, *_ = app_con_pool(_PoolDeUnaConexion(dashboard))
    r = await http(app).post(RUTA, headers=_h(escenario, "owner"), json=_cuerpo(a, 0, email=otro))
    assert r.status_code == 200 and r.json()["cantidad"] == 0 and r.json()["canceladas"] == 0
    assert await _estados(db_superuser, escenario["b"]) == ["confirmed"]


async def test_dos_pedidos_a_la_vez_cancelan_y_avisan_una_sola_vez(conectar_como, db_superuser, escenario):
    a = escenario["a"]
    pool = _PoolDeVarias([await conectar_como("dashboard_service"), await conectar_como("dashboard_service")])
    app, _, bot = app_con_pool(pool)
    await _turno(db_superuser, a, BASE)
    await _turno(db_superuser, a, BASE + timedelta(hours=1))
    cliente = http(app)
    respuestas = await asyncio.gather(
        *(cliente.post(RUTA, headers=_h(escenario, "owner"), json=_cuerpo(a, 2)) for _ in range(2))
    )
    assert all(r.status_code in (200, 409) for r in respuestas), [r.text for r in respuestas]
    assert sum(r.json()["canceladas"] for r in respuestas if r.status_code == 200) == 2
    for r in respuestas:
        if r.status_code == 409:
            assert r.json()["detail"]["codigo"] == "cantidad_distinta"
    assert await _estados(db_superuser, a) == ["cancelled", "cancelled"]
    auditoria = await _auditoria(db_superuser, a)
    assert [f["action"] for f in auditoria].count("booking_cancelled") == 2
    assert [f["action"] for f in auditoria].count("bookings_cancelled_in_bulk") == 1
    assert len(await _avisos(db_superuser, a)) == 1 and len(bot.mensajes) == 1  # los dos turnos, un solo aviso


async def test_una_cancelacion_individual_a_la_vez_no_duplica_el_aviso(conectar_como, db_superuser, escenario):
    a = escenario["a"]
    pool = _PoolDeVarias([await conectar_como("dashboard_service"), await conectar_como("dashboard_service")])
    app, _, _ = app_con_pool(pool)
    primero = await _turno(db_superuser, a, BASE)
    await _turno(db_superuser, a, BASE + timedelta(hours=1))
    cliente = http(app)
    en_bloque, individual = await asyncio.gather(
        cliente.post(RUTA, headers=_h(escenario, "owner"), json=_cuerpo(a, 2)),
        cliente.post(f"/turnos/{primero}/cancelar", headers=_h(escenario, "owner")),
    )
    # Según quién llegue primero, el pedido en bloque puede ver ya la cantidad cambiada (409) o encontrar un turno ya
    # cancelado y omitirlo (200); en todos los casos cada turno se cancela y se avisa una sola vez.
    assert en_bloque.status_code in (200, 409) and individual.status_code in (200, 409), (
        en_bloque.text,
        individual.text,
    )
    assert (en_bloque.status_code, individual.status_code) != (409, 409)
    cancelados = [e for e in await _estados(db_superuser, a) if e == "cancelled"]
    assert len(cancelados) >= 1 and (en_bloque.status_code == 409) == (len(cancelados) == 1)
    # Si el pedido en bloque cancela los dos turnos, avisa una sola vez (agrupado); si no, cada cancelación avisa.
    agrupado = en_bloque.status_code == 200 and en_bloque.json()["canceladas"] == 2
    assert len(await _avisos(db_superuser, a)) == (1 if agrupado else len(cancelados))
    cancelaciones = [f for f in await _auditoria(db_superuser, a) if f["action"] == "booking_cancelled"]
    assert len(cancelaciones) == len(cancelados)


async def test_el_tope_acota_cada_pedido_y_avisa_cuantos_quedan(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, *_ = app_con_pool(_PoolDeUnaConexion(dashboard))
    cantidad = g.TOPE_CANCELACION_EN_BLOQUE + 1
    for i in range(cantidad):
        await _turno(db_superuser, a, BASE + timedelta(hours=i))
    vista = await http(app).post(RUTA, headers=_h(escenario, "owner"), json={"email": a["email"]})
    assert vista.json()["cantidad"] == cantidad and vista.json()["tope"] == g.TOPE_CANCELACION_EN_BLOQUE
    r = await http(app).post(RUTA, headers=_h(escenario, "owner"), json=_cuerpo(a, cantidad))
    assert r.status_code == 200, r.text
    assert (r.json()["canceladas"], r.json()["restantes"]) == (g.TOPE_CANCELACION_EN_BLOQUE, 1)
    estados = await _estados(db_superuser, a)
    assert estados.count("cancelled") == g.TOPE_CANCELACION_EN_BLOQUE and estados[-1] == "confirmed"
    r = await http(app).post(RUTA, headers=_h(escenario, "owner"), json=_cuerpo(a, 1))
    assert (r.json()["canceladas"], r.json()["restantes"]) == (1, 0)
    assert set(await _estados(db_superuser, a)) == {"cancelled"}


@pytest.mark.parametrize("email", ["", "no-es-email", "a" * 400, "ñ@prueba.invalid"])
async def test_un_email_invalido_es_422_de_dominio(dashboard, db_superuser, escenario, email):
    a = escenario["a"]
    app, *_ = app_con_pool(_PoolDeUnaConexion(dashboard))
    await _turno(db_superuser, a, BASE)
    r = await http(app).post(RUTA, headers=_h(escenario, "owner"), json=_cuerpo(a, 1, email=email))
    assert r.status_code == 422
    assert await _estados(db_superuser, a) == ["confirmed"]
