"""/turnos y /packs contra Postgres real con el rol `dashboard_service`: estados, exclusion constraint, packs, RLS.

Datos ficticios. Dos tenants para probar el aislamiento. Calendar y Telegram van simulados (sin red).
"""

import asyncio
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone  # noqa: UP017 (el entorno local puede ser 3.10)

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

from dashboard_backend.respuestas_turnos import TurnoCambiadoOut  # noqa: E402
from dashboard_backend.tests.soporte import ORIGEN, http, token  # noqa: E402
from dashboard_backend.tests.soporte_turnos import (  # noqa: E402
    CalendarioSimulado,
    app_con_pool,
)

BASE = datetime.now(timezone.utc).replace(microsecond=0, second=0, minute=0) + timedelta(days=30)  # noqa: UP017
DURACION = timedelta(minutes=30)


class _PoolDeUnaConexion:
    def __init__(self, conn):
        self._conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self._conn


class _PoolDeVarias:
    """Pool mínimo con conexiones distintas: lo que hace falta para probar requests realmente simultáneos."""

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


async def _borrar(conn, sql, *args):
    await conn.execute("set session_replication_role = replica")
    try:
        await conn.execute(sql, *args)
    finally:
        await conn.execute("set session_replication_role = origin")


async def _tenant(db, sufijo, letra, usuarios):
    """Crea un tenant con su cliente (Telegram), servicio y profesional que lo ofrece. Devuelve sus ids."""
    t = uuid.uuid4()
    await db.execute(
        "insert into public.tenants (id, name, slug) values ($1, $2, $3)", t, letra.upper(), f"it-tur-{letra}-{sufijo}"
    )
    cliente, servicio, profesional = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    chat = f"chat-{uuid.uuid4().hex[:8]}"
    await db.execute(
        "insert into public.end_customers (id, tenant_id, phone, name) values ($1, $2, $3, 'Cliente de prueba')",
        cliente,
        t,
        f"+54911555{uuid.uuid4().int % 10**7:07d}",
    )
    await db.execute(
        "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
        "values ($1, $2, 'telegram', $3, now())",
        t,
        cliente,
        chat,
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
        "insert into public.professional_services (tenant_id, professional_id, service_id) values ($1, $2, $3)",
        t,
        profesional,
        servicio,
    )
    return {"tenant": t, "cliente": cliente, "servicio": servicio, "profesional": profesional}


@pytest.fixture
async def escenario(db_superuser):
    """Tenants A y B. En A: owner, solo-lectura, sin permisos y un profesional vinculado que solo puede ver."""
    sufijo = uuid.uuid4().hex[:8]
    usuarios: dict[str, uuid.UUID] = {}
    a = await _tenant(db_superuser, sufijo, "a", usuarios)
    b = await _tenant(db_superuser, sufijo, "b", usuarios)
    permisos = {
        "owner": (a, None),
        "lectura": (a, ("view_bookings",)),
        "sin": (a, ()),
        "prof": (a, ("view_bookings",)),
        "b_owner": (b, None),
    }
    tenant_users = {}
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
        tenant_users[nombre] = tu
    # El profesional de A queda vinculado a la cuenta `prof`.
    await db_superuser.execute(
        "update public.professionals set tenant_user_id = $1 where id = $2", tenant_users["prof"], a["profesional"]
    )
    tenants = [a["tenant"], b["tenant"]]
    datos = {"a": a, "b": b, "usuarios": usuarios}
    try:
        yield datos
    finally:
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.audit_log where tenant_id = any($1::uuid[])", tenants)
            await db_superuser.execute("set local session_replication_role = origin")
            for tabla in (
                "bookings",
                "booking_packs",
                "notifications_log",
                "notification_outbox",
                "professional_services",
                "professionals",
                "services",
                "end_customers",
                "tenant_user_permissions",
                "claves_idempotencia_panel",
            ):
                await db_superuser.execute(f"delete from public.{tabla} where tenant_id = any($1::uuid[])", tenants)
        await _borrar(db_superuser, "delete from public.tenant_users where tenant_id = any($1::uuid[])", tenants)
        await _borrar(db_superuser, "delete from public.tenants where id = any($1::uuid[])", tenants)
        await _borrar(db_superuser, "delete from auth.users where id = any($1::uuid[])", list(usuarios.values()))


@pytest.fixture
async def dashboard(conectar_como):
    return await conectar_como("dashboard_service")


def _h(escenario, quien, escribe=True):
    owner = quien in ("owner", "b_owner")
    tenant = escenario["b" if quien == "b_owner" else "a"]["tenant"]
    h = {
        "Cookie": "__Host-dash_acceso="
        + token(
            user_id=escenario["usuarios"][quien],
            tenant_id=tenant,
            is_owner=owner,
            aal="aal2" if owner else "aal1",
            totp_hace=0 if owner else None,
        )
    }
    if escribe:
        h["Origin"] = ORIGEN
    return h


async def _turno(db, datos, *, estado="pending", inicio=BASE, cliente=None, evento=None, pack=None, profesional=None):
    """Inserta un turno como superusuario. `pending` lleva vencimiento futuro (lo exige el check de la tabla)."""
    turno = uuid.uuid4()
    await db.execute(
        "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
        "status, pending_expires_at, google_calendar_event_id, booking_pack_id) "
        "values ($1, $2, $3, $4, $5, tstzrange($6, $7), $8, $9, $10, $11)",
        turno,
        datos["tenant"],
        cliente or datos["cliente"],
        datos["servicio"],
        profesional or datos["profesional"],
        inicio,
        inicio + DURACION,
        estado,
        inicio - timedelta(hours=1) if estado == "pending" else None,
        evento,
        pack,
    )
    return turno


async def _fila(db, turno):
    return await db.fetchrow(
        "select status, pending_expires_at, google_calendar_event_id, lower(time_range) as inicio, "
        "upper(time_range) as fin, booking_pack_id from public.bookings where id = $1",
        turno,
    )


async def _auditoria(db, entidad):
    return [r["action"] for r in await db.fetch("select action from public.audit_log where entity_id = $1", entidad)]


async def _usadas(db, pack):
    return await db.fetchval("select used_sessions from public.booking_packs where id = $1", pack)


def _alta(datos, inicio=BASE, **extra):
    return {
        "end_customer_id": str(datos["cliente"]),
        "service_id": str(datos["servicio"]),
        "professional_id": str(datos["profesional"]),
        "start_at": inicio.isoformat(),
        **extra,
    }


# --- aprobar / rechazar --------------------------------------------------------------------------------------


async def test_aprobar_confirma_audita_guarda_el_evento_y_avisa_con_registro(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, calendario, bot = app_con_pool(_PoolDeUnaConexion(dashboard))
    turno = await _turno(db_superuser, a)
    r = await http(app).post(f"/turnos/{turno}/aprobar", headers=_h(escenario, "owner"))
    assert r.status_code == 200, r.text
    fila = await _fila(db_superuser, turno)
    assert fila["status"] == "confirmed" and fila["pending_expires_at"] is None
    assert fila["google_calendar_event_id"] == "evt-nuevo"
    assert "booking_approved" in await _auditoria(db_superuser, turno)
    assert len(calendario.llamadas) == 1 and calendario.llamadas[0].status == "confirmed"
    assert len(bot.mensajes) == 1
    log = await db_superuser.fetch(
        "select status, template, channel from public.notifications_log where end_customer_id = $1", a["cliente"]
    )
    assert [(x["status"], x["template"], x["channel"]) for x in log] == [("sent", "turno_confirmado", "telegram")]
    # El aviso se encoló en la transacción del cambio y el envío inmediato cerró la fila.
    outbox = await db_superuser.fetch(
        "select status, template, channel, params from public.notification_outbox where end_customer_id = $1",
        a["cliente"],
    )
    assert [(x["status"], x["template"], x["channel"]) for x in outbox] == [("sent", "turno_confirmado", "telegram")]
    assert str(turno) in str(outbox[0]["params"])


async def test_rechazar_cancela_sin_tocar_el_calendario(dashboard, db_superuser, escenario):
    app, calendario, bot = app_con_pool(_PoolDeUnaConexion(dashboard))
    turno = await _turno(db_superuser, escenario["a"])
    r = await http(app).post(f"/turnos/{turno}/rechazar", headers=_h(escenario, "owner"))
    assert r.status_code == 200, r.text
    assert (await _fila(db_superuser, turno))["status"] == "cancelled"
    assert not calendario.llamadas
    assert len(bot.mensajes) == 1


async def test_el_profesional_vinculado_aprueba_su_turno_pero_no_puede_cancelar(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    pendiente = await _turno(db_superuser, a)
    r = await http(app).post(f"/turnos/{pendiente}/aprobar", headers=_h(escenario, "prof"))
    assert r.status_code == 200, r.text
    r = await http(app).post(f"/turnos/{pendiente}/cancelar", headers=_h(escenario, "prof"))
    assert r.status_code == 403
    assert (await _fila(db_superuser, pendiente))["status"] == "confirmed"


async def test_quien_no_es_el_profesional_ni_tiene_el_permiso_no_aprueba(dashboard, db_superuser, escenario):
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    turno = await _turno(db_superuser, escenario["a"])
    for quien in ("sin", "lectura"):
        r = await http(app).post(f"/turnos/{turno}/aprobar", headers=_h(escenario, quien))
        assert r.status_code == 403
    assert (await _fila(db_superuser, turno))["status"] == "pending"


async def test_aprobar_dos_veces_o_un_turno_cancelado_es_409(dashboard, db_superuser, escenario):
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    turno = await _turno(db_superuser, escenario["a"])
    assert (await http(app).post(f"/turnos/{turno}/aprobar", headers=_h(escenario, "owner"))).status_code == 200
    r = await http(app).post(f"/turnos/{turno}/aprobar", headers=_h(escenario, "owner"))
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "estado_invalido"
    cancelado = await _turno(db_superuser, escenario["a"], estado="cancelled", inicio=BASE + timedelta(days=1))
    r = await http(app).post(f"/turnos/{cancelado}/aprobar", headers=_h(escenario, "owner"))
    assert r.status_code == 409


async def test_la_base_rechaza_una_transicion_invalida_aunque_el_backend_la_intentara(
    dashboard, db_superuser, escenario
):
    a = escenario["a"]
    cancelado = await _turno(db_superuser, a, estado="cancelled")
    await dashboard.execute("begin")
    try:
        await dashboard.execute("select set_config('app.current_tenant_id', $1, true)", str(a["tenant"]))
        with pytest.raises(asyncpg.exceptions.CheckViolationError):
            await dashboard.execute("update public.bookings set status = 'confirmed' where id = $1", cancelado)
    finally:
        await dashboard.execute("rollback")
    assert (await _fila(db_superuser, cancelado))["status"] == "cancelled"


# --- mover / cancelar / completar ----------------------------------------------------------------------------


async def test_mover_actualiza_el_mismo_turno_y_un_choque_es_409_sin_cambios(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, calendario, bot = app_con_pool(_PoolDeUnaConexion(dashboard))
    primero = await _turno(db_superuser, a, estado="confirmed", inicio=BASE, evento="evt-1")
    segundo = await _turno(db_superuser, a, estado="confirmed", inicio=BASE + timedelta(hours=2), evento="evt-2")
    # Choque con el primero: el exclusion constraint lo rechaza.
    r = await http(app).post(
        f"/turnos/{segundo}/mover",
        json={"start_at": (BASE + timedelta(minutes=15)).isoformat()},
        headers=_h(escenario, "owner"),
    )
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["codigo"] == "horario_ocupado"
    assert (await _fila(db_superuser, segundo))["inicio"] == BASE + timedelta(hours=2)
    assert not calendario.llamadas and not bot.mensajes
    # Horario libre: mismo booking, mismo id, misma duración.
    nuevo = BASE + timedelta(hours=5)
    r = await http(app).post(
        f"/turnos/{segundo}/mover", json={"start_at": nuevo.isoformat()}, headers=_h(escenario, "owner")
    )
    assert r.status_code == 200, r.text
    fila = await _fila(db_superuser, segundo)
    assert (fila["inicio"], fila["fin"]) == (nuevo, nuevo + DURACION)
    assert await db_superuser.fetchval("select count(*) from public.bookings where tenant_id = $1", a["tenant"]) == 2
    assert (await _fila(db_superuser, primero))["inicio"] == BASE
    assert calendario.llamadas[0].google_calendar_event_id == "evt-2" and calendario.llamadas[0].inicio == nuevo
    assert "booking_moved" in await _auditoria(db_superuser, segundo)
    assert len(bot.mensajes) == 1


async def test_cancelar_borra_el_evento_avisa_y_no_deja_de_existir_la_fila(dashboard, db_superuser, escenario):
    app, calendario, bot = app_con_pool(_PoolDeUnaConexion(dashboard))
    turno = await _turno(db_superuser, escenario["a"], estado="confirmed", evento="evt-9")
    r = await http(app).post(f"/turnos/{turno}/cancelar", headers=_h(escenario, "owner"))
    assert r.status_code == 200, r.text
    fila = await _fila(db_superuser, turno)
    assert fila["status"] == "cancelled" and fila["google_calendar_event_id"] is None
    assert calendario.llamadas[0].status == "cancelled" and calendario.llamadas[0].google_calendar_event_id == "evt-9"
    assert len(bot.mensajes) == 1
    r = await http(app).post(f"/turnos/{turno}/cancelar", headers=_h(escenario, "owner"))
    assert r.status_code == 409


async def test_completar_un_confirmado_y_no_se_puede_volver_atras(dashboard, db_superuser, escenario):
    app, calendario, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    turno = await _turno(db_superuser, escenario["a"], estado="confirmed")
    assert (await http(app).post(f"/turnos/{turno}/completar", headers=_h(escenario, "owner"))).status_code == 200
    assert (await _fila(db_superuser, turno))["status"] == "completed"
    assert not calendario.llamadas
    r = await http(app).post(f"/turnos/{turno}/cancelar", headers=_h(escenario, "owner"))
    assert r.status_code == 409
    assert (await _fila(db_superuser, turno))["status"] == "completed"


# --- packs ---------------------------------------------------------------------------------------------------


async def test_cancelar_devuelve_exactamente_una_sesion_del_pack(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    r = await http(app).post(
        "/packs",
        json={"end_customer_id": str(a["cliente"]), "service_id": str(a["servicio"]), "total_sessions": 3},
        headers=_h(escenario, "owner"),
    )
    assert r.status_code == 201, r.text
    pack = uuid.UUID(r.json()["id"])
    assert r.json()["origin"] == "manual_grant" and r.json()["payment_status"] == "not_required"
    turnos = []
    for i in range(2):
        r = await http(app).post(
            "/turnos",
            json=_alta(a, BASE + timedelta(hours=i), booking_pack_id=str(pack)),
            headers=_h(escenario, "owner"),
        )
        assert r.status_code == 201, r.text
        turnos.append(r.json()["id"])
    assert await _usadas(db_superuser, pack) == 2
    r = await http(app).post(f"/turnos/{turnos[0]}/cancelar", headers=_h(escenario, "owner"))
    assert r.status_code == 200, r.text
    assert await _usadas(db_superuser, pack) == 1  # bajó exactamente 1, por el trigger
    r = await http(app).post(f"/turnos/{turnos[0]}/cancelar", headers=_h(escenario, "owner"))
    assert r.status_code == 409
    assert await _usadas(db_superuser, pack) == 1  # un segundo cancelar no devuelve otra sesión
    listado = await http(app).get(
        f"/packs?end_customer_id={a['cliente']}", headers=_h(escenario, "lectura", escribe=False)
    )
    assert [(p["id"], p["used_sessions"]) for p in listado.json()["packs"]] == [(str(pack), 1)]


async def test_un_pack_se_agota_y_el_sobreuso_es_409(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    pack = await db_superuser.fetchval(
        "insert into public.booking_packs (tenant_id, end_customer_id, service_id, total_sessions, origin) "
        "values ($1, $2, $3, 1, 'manual_grant') returning id",
        a["tenant"],
        a["cliente"],
        a["servicio"],
    )
    ok = await http(app).post("/turnos", json=_alta(a, booking_pack_id=str(pack)), headers=_h(escenario, "owner"))
    assert ok.status_code == 201, ok.text
    r = await http(app).post(
        "/turnos", json=_alta(a, BASE + timedelta(hours=3), booking_pack_id=str(pack)), headers=_h(escenario, "owner")
    )
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "pack_no_disponible"
    assert await _usadas(db_superuser, pack) == 1


async def test_un_pack_comprado_sin_pagar_no_se_redime_y_no_consume_sesion(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, calendario, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    pack = await db_superuser.fetchval(
        "insert into public.booking_packs (tenant_id, end_customer_id, service_id, total_sessions, origin, "
        "payment_status) values ($1, $2, $3, 5, 'purchase', 'pending') returning id",
        a["tenant"],
        a["cliente"],
        a["servicio"],
    )
    r = await http(app).post("/turnos", json=_alta(a, booking_pack_id=str(pack)), headers=_h(escenario, "owner"))
    assert r.status_code == 422, r.text
    assert await _usadas(db_superuser, pack) == 0  # el rollback deshizo el consumo
    assert await db_superuser.fetchval("select count(*) from public.bookings where tenant_id = $1", a["tenant"]) == 0
    assert not calendario.llamadas


async def test_un_pack_de_otro_cliente_no_se_puede_usar(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    otro = await db_superuser.fetchval(
        "insert into public.end_customers (tenant_id, phone, name) values ($1, '+5491155509999', 'Otro') returning id",
        a["tenant"],
    )
    pack = await db_superuser.fetchval(
        "insert into public.booking_packs (tenant_id, end_customer_id, service_id, total_sessions, origin) "
        "values ($1, $2, $3, 3, 'manual_grant') returning id",
        a["tenant"],
        otro,
        a["servicio"],
    )
    r = await http(app).post("/turnos", json=_alta(a, booking_pack_id=str(pack)), headers=_h(escenario, "owner"))
    assert r.status_code == 409
    assert await _usadas(db_superuser, pack) == 0


# --- alta del negocio y doble reserva ------------------------------------------------------------------------


async def test_crear_nace_confirmado_con_evento_y_el_choque_es_409(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, calendario, bot = app_con_pool(_PoolDeUnaConexion(dashboard))
    r = await http(app).post("/turnos", json=_alta(a, tenant_id=str(uuid.uuid4())), headers=_h(escenario, "owner"))
    assert r.status_code == 201, r.text
    fila = await _fila(db_superuser, uuid.UUID(r.json()["id"]))
    assert fila["status"] == "confirmed" and fila["fin"] - fila["inicio"] == DURACION
    assert fila["google_calendar_event_id"] == "evt-nuevo"
    assert not bot.mensajes
    choque = await http(app).post(
        "/turnos", json=_alta(a, BASE + timedelta(minutes=10)), headers=_h(escenario, "owner")
    )
    assert choque.status_code == 409 and choque.json()["detail"]["codigo"] == "horario_ocupado"
    assert len(calendario.llamadas) == 1
    sin_permiso = await http(app).post(
        "/turnos", json=_alta(a, BASE + timedelta(days=1)), headers=_h(escenario, "lectura")
    )
    assert sin_permiso.status_code == 403


async def test_dos_altas_simultaneas_del_mismo_horario_dejan_un_solo_turno(conectar_como, db_superuser, escenario):
    a = escenario["a"]
    pool = _PoolDeVarias([await conectar_como("dashboard_service"), await conectar_como("dashboard_service")])
    app, _, _ = app_con_pool(pool)
    cliente = http(app)
    h = _h(escenario, "owner")
    # El choque de dos inserts en el exclusion constraint deadlockea de forma intermitente: se repite la carrera
    # varias veces (un horario distinto por ronda, uno de ellos solapado y no idéntico) para no depender de la suerte.
    for ronda in range(10):
        inicio = BASE + timedelta(days=1 + ronda)
        cuerpos = [_alta(a, inicio), _alta(a, inicio + timedelta(minutes=10 * (ronda % 2)))]
        respuestas = await asyncio.gather(*(cliente.post("/turnos", json=c, headers=h) for c in cuerpos))
        assert sorted(r.status_code for r in respuestas) == [201, 409], (ronda, [r.text for r in respuestas])
        assert all("deadlock" not in r.text for r in respuestas)
        vigentes = await db_superuser.fetchval(
            "select count(*) from public.bookings where professional_id = $1 and status <> 'cancelled' "
            "and time_range && tstzrange($2, $3)",
            a["profesional"],
            inicio,
            inicio + timedelta(minutes=40),
        )
        assert vigentes == 1, ronda


# --- Calendar que falla --------------------------------------------------------------------------------------


async def test_un_fallo_de_calendar_no_revierte_el_cambio_y_queda_registrado(dashboard, db_superuser, escenario):
    app, calendario, bot = app_con_pool(
        _PoolDeUnaConexion(dashboard), calendario=CalendarioSimulado(error=RuntimeError("google caido"))
    )
    turno = await _turno(db_superuser, escenario["a"])
    r = await http(app).post(f"/turnos/{turno}/aprobar", headers=_h(escenario, "owner"))
    assert r.status_code == 200, r.text
    assert r.json()["calendario"]["estado"] == "error"
    fila = await _fila(db_superuser, turno)
    assert fila["status"] == "confirmed" and fila["google_calendar_event_id"] is None
    acciones = await _auditoria(db_superuser, turno)
    assert "booking_approved" in acciones and "calendar_sync_failed" in acciones
    assert len(bot.mensajes) == 1


# --- clientes anonimizados -----------------------------------------------------------------------------------


async def test_los_turnos_de_un_cliente_anonimizado_se_marcan_y_no_se_le_avisa(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, calendario, bot = app_con_pool(_PoolDeUnaConexion(dashboard))
    anonimo = await db_superuser.fetchval(
        "insert into public.end_customers (tenant_id, channel_user_hash, deleted_at) "
        "values ($1, 'hash-de-prueba', now()) returning id",
        a["tenant"],
    )
    turno = await _turno(db_superuser, a, estado="confirmed", cliente=anonimo, evento="evt-5")
    normal = await _turno(db_superuser, a, estado="confirmed", inicio=BASE + timedelta(hours=3))
    desde, hasta = (BASE - timedelta(days=1)).isoformat(), (BASE + timedelta(days=1)).isoformat()
    r = await http(app).get(
        "/turnos", params={"desde": desde, "hasta": hasta}, headers=_h(escenario, "lectura", escribe=False)
    )
    assert r.status_code == 200, r.text
    marcas = {x["id"]: x["sin_cliente_identificable"] for x in r.json()["turnos"]}
    assert marcas == {str(turno): True, str(normal): False}
    detalle = await http(app).get(f"/turnos/{turno}", headers=_h(escenario, "lectura", escribe=False))
    assert detalle.json()["sin_cliente_identificable"] is True
    r = await http(app).post(
        f"/turnos/{turno}/mover",
        json={"start_at": (BASE + timedelta(hours=8)).isoformat()},
        headers=_h(escenario, "owner"),
    )
    assert r.status_code == 200, r.text
    assert r.json()["aviso"] == "cliente_anonimizado" and not bot.mensajes
    assert not hasattr(calendario.llamadas[0], "cliente_telefono")
    r = await http(app).post(
        "/packs",
        json={"end_customer_id": str(anonimo), "service_id": str(a["servicio"]), "total_sessions": 2},
        headers=_h(escenario, "owner"),
    )
    assert r.status_code == 409


# --- permisos de lectura y aislamiento entre tenants ---------------------------------------------------------


async def test_la_lectura_exige_view_bookings(dashboard, db_superuser, escenario):
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    turno = await _turno(db_superuser, escenario["a"])
    desde, hasta = (BASE - timedelta(days=1)).isoformat(), (BASE + timedelta(days=1)).isoformat()
    h = _h(escenario, "sin", escribe=False)
    assert (await http(app).get("/turnos", params={"desde": desde, "hasta": hasta}, headers=h)).status_code == 403
    assert (await http(app).get(f"/turnos/{turno}", headers=h)).status_code == 403
    assert (await http(app).get("/packs", headers=h)).status_code == 403
    ok = await http(app).get(f"/turnos/{turno}", headers=_h(escenario, "lectura", escribe=False))
    assert ok.status_code == 200 and ok.json()["status"] == "pending" and "tenant_id" not in ok.json()


async def test_un_tenant_no_ve_ni_toca_los_turnos_y_packs_de_otro(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, calendario, bot = app_con_pool(_PoolDeUnaConexion(dashboard))
    pendiente = await _turno(db_superuser, a)
    confirmado = await _turno(db_superuser, a, estado="confirmed", inicio=BASE + timedelta(hours=3), evento="evt-1")
    pack = await db_superuser.fetchval(
        "insert into public.booking_packs (tenant_id, end_customer_id, service_id, total_sessions, origin) "
        "values ($1, $2, $3, 3, 'manual_grant') returning id",
        a["tenant"],
        a["cliente"],
        a["servicio"],
    )
    h = _h(escenario, "b_owner")
    hl = _h(escenario, "b_owner", escribe=False)
    desde, hasta = (BASE - timedelta(days=1)).isoformat(), (BASE + timedelta(days=1)).isoformat()
    assert (await http(app).get("/turnos", params={"desde": desde, "hasta": hasta}, headers=hl)).json()["turnos"] == []
    assert (await http(app).get(f"/turnos/{pendiente}", headers=hl)).status_code == 404
    assert (await http(app).get("/packs", headers=hl)).json()["packs"] == []
    for accion in ("aprobar", "rechazar"):
        assert (await http(app).post(f"/turnos/{pendiente}/{accion}", headers=h)).status_code == 404
    for accion in ("cancelar", "completar"):
        assert (await http(app).post(f"/turnos/{confirmado}/{accion}", headers=h)).status_code == 404
    r = await http(app).post(f"/turnos/{confirmado}/mover", json={"start_at": BASE.isoformat()}, headers=h)
    assert r.status_code == 404
    # Crear usando ids de A desde B: no existen en B.
    assert (await http(app).post("/turnos", json=_alta(a), headers=h)).status_code == 422
    r = await http(app).post(
        "/packs",
        json={"end_customer_id": str(a["cliente"]), "service_id": str(a["servicio"]), "total_sessions": 2},
        headers=h,
    )
    assert r.status_code == 404
    assert (await _fila(db_superuser, pendiente))["status"] == "pending"
    assert (await _fila(db_superuser, confirmado))["status"] == "confirmed"
    assert await _usadas(db_superuser, pack) == 0
    assert not calendario.llamadas and not bot.mensajes
    assert (
        await db_superuser.fetchval("select count(*) from public.booking_packs where tenant_id = $1", a["tenant"]) == 1
    )


# --- pendientes vencidos: el dashboard los libera y avisa por el outbox (igual que el bot) --------------------


async def _pendiente(db, datos, inicio, *, vencido):
    """Un `pending` sobre `inicio`, ya vencido o todavía vigente, de otro cliente del mismo tenant."""
    cliente = uuid.uuid4()
    chat = f"chat-{uuid.uuid4().hex[:8]}"
    await db.execute(
        "insert into public.end_customers (id, tenant_id, phone, name) values ($1, $2, $3, 'Cliente con pendiente')",
        cliente,
        datos["tenant"],
        f"+54911556{uuid.uuid4().int % 10**7:07d}",
    )
    await db.execute(
        "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
        "values ($1, $2, 'telegram', $3, now())",
        datos["tenant"],
        cliente,
        chat,
    )
    turno = uuid.uuid4()
    vence = datetime.now(timezone.utc) + timedelta(hours=-1 if vencido else 1)  # noqa: UP017
    await db.execute(
        "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
        "status, pending_expires_at) values ($1, $2, $3, $4, $5, tstzrange($6, $7), 'pending', $8)",
        turno,
        datos["tenant"],
        cliente,
        datos["servicio"],
        datos["profesional"],
        inicio,
        inicio + DURACION,
        vence,
    )
    return turno, cliente


async def _avisos_vencimiento(db, cliente):
    return await db.fetch(
        "select status, params from public.notification_outbox "
        "where end_customer_id = $1 and template = 'turno_vencido'",
        cliente,
    )


async def test_alta_sobre_un_pendiente_vencido_lo_libera_crea_el_turno_y_avisa_por_el_outbox(
    dashboard, db_superuser, escenario
):
    a = escenario["a"]
    app, _, bot = app_con_pool(_PoolDeUnaConexion(dashboard))
    vencido, cliente = await _pendiente(db_superuser, a, BASE, vencido=True)
    r = await http(app).post("/turnos", json=_alta(a), headers=_h(escenario, "owner"))
    assert r.status_code == 201, r.text
    assert (await _fila(db_superuser, vencido))["status"] == "cancelled"
    assert (await _fila(db_superuser, uuid.UUID(r.json()["id"])))["status"] == "confirmed"
    (aviso,) = await _avisos_vencimiento(db_superuser, cliente)
    assert aviso["status"] == "sent"  # enviado tras el commit y cerrado por el outbox
    assert str(vencido) in str(aviso["params"])
    chat = await db_superuser.fetchval(
        "select identificador from public.canales_cliente where end_customer_id = $1 and canal = 'telegram'", cliente
    )
    assert [m["chat_id"] for m in bot.mensajes] == [chat]


async def test_alta_sobre_un_pendiente_vigente_sigue_siendo_409_y_no_lo_toca(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, _, bot = app_con_pool(_PoolDeUnaConexion(dashboard))
    vigente, cliente = await _pendiente(db_superuser, a, BASE, vencido=False)
    r = await http(app).post("/turnos", json=_alta(a), headers=_h(escenario, "owner"))
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "horario_ocupado"
    assert (await _fila(db_superuser, vigente))["status"] == "pending"
    assert not await _avisos_vencimiento(db_superuser, cliente) and not bot.mensajes


async def test_mover_sobre_un_pendiente_vencido_lo_libera_mueve_y_avisa_por_el_outbox(
    dashboard, db_superuser, escenario
):
    a = escenario["a"]
    app, _, bot = app_con_pool(_PoolDeUnaConexion(dashboard))
    destino = BASE + timedelta(hours=3)
    vencido, cliente = await _pendiente(db_superuser, a, destino, vencido=True)
    confirmado = await _turno(db_superuser, a, estado="confirmed", inicio=BASE)
    r = await http(app).post(
        f"/turnos/{confirmado}/mover", json={"start_at": destino.isoformat()}, headers=_h(escenario, "owner")
    )
    assert r.status_code == 200, r.text
    assert (await _fila(db_superuser, vencido))["status"] == "cancelled"
    assert (await _fila(db_superuser, confirmado))["inicio"] == destino
    (aviso,) = await _avisos_vencimiento(db_superuser, cliente)
    assert aviso["status"] == "sent"


async def test_mover_sobre_un_pendiente_vigente_sigue_siendo_409_y_no_lo_toca(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, _, bot = app_con_pool(_PoolDeUnaConexion(dashboard))
    destino = BASE + timedelta(hours=3)
    vigente, cliente = await _pendiente(db_superuser, a, destino, vencido=False)
    confirmado = await _turno(db_superuser, a, estado="confirmed", inicio=BASE)
    r = await http(app).post(
        f"/turnos/{confirmado}/mover", json={"start_at": destino.isoformat()}, headers=_h(escenario, "owner")
    )
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "horario_ocupado"
    assert (await _fila(db_superuser, vigente))["status"] == "pending"
    assert (await _fila(db_superuser, confirmado))["inicio"] == BASE
    assert not await _avisos_vencimiento(db_superuser, cliente)


# --- altas con Idempotency-Key -------------------------------------------------------------------------------


async def test_dos_altas_de_pack_con_la_misma_clave_dejan_un_solo_pack_y_guardan_la_respuesta(
    dashboard, db_superuser, escenario
):
    a = escenario["a"]
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    clave = str(uuid.uuid4())
    cuerpo = {"end_customer_id": str(a["cliente"]), "service_id": str(a["servicio"]), "total_sessions": 4}
    h = {**_h(escenario, "owner"), "Idempotency-Key": clave}
    primera = await http(app).post("/packs", json=cuerpo, headers=h)
    segunda = await http(app).post("/packs", json=cuerpo, headers=h)
    assert (primera.status_code, segunda.status_code) == (201, 201), (primera.text, segunda.text)
    assert segunda.json() == primera.json()
    assert segunda.headers["Idempotent-Replayed"] == "true"
    assert (
        await db_superuser.fetchval("select count(*) from public.booking_packs where tenant_id = $1", a["tenant"]) == 1
    )
    guardada = await db_superuser.fetchrow(
        "select operacion, estado_http, respuesta is not null as con_respuesta from public.claves_idempotencia_panel "
        "where tenant_id = $1 and clave = $2",
        a["tenant"],
        clave,
    )
    assert dict(guardada) == {"operacion": "pack", "estado_http": 201, "con_respuesta": True}
    otro_pedido = await http(app).post("/packs", json={**cuerpo, "total_sessions": 9}, headers=h)
    assert otro_pedido.status_code == 409 and otro_pedido.json()["detail"]["codigo"] == "clave_reutilizada"


async def test_dos_altas_simultaneas_con_la_misma_clave_crean_una_sola_vez(conectar_como, db_superuser, escenario):
    a = escenario["a"]
    pool = _PoolDeVarias([await conectar_como("dashboard_service"), await conectar_como("dashboard_service")])
    app, _, _ = app_con_pool(pool)
    cliente = http(app)
    for ronda in range(5):
        clave = str(uuid.uuid4())
        cuerpo = {"end_customer_id": str(a["cliente"]), "service_id": str(a["servicio"]), "total_sessions": 2 + ronda}
        h = {**_h(escenario, "owner"), "Idempotency-Key": clave}
        respuestas = await asyncio.gather(*(cliente.post("/packs", json=cuerpo, headers=h) for _ in range(2)))
        assert [r.status_code for r in respuestas] == [201, 201], (ronda, [r.text for r in respuestas])
        assert respuestas[0].json() == respuestas[1].json()
        creados = await db_superuser.fetchval(
            "select count(*) from public.booking_packs where tenant_id = $1 and total_sessions = $2",
            a["tenant"],
            2 + ronda,
        )
        assert creados == 1, ronda


async def test_un_alta_rechazada_no_deja_la_clave_y_el_reintento_funciona(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    clave = str(uuid.uuid4())
    h = {**_h(escenario, "owner"), "Idempotency-Key": clave}
    inexistente = {"end_customer_id": str(uuid.uuid4()), "service_id": str(a["servicio"]), "total_sessions": 1}
    r = await http(app).post("/packs", json=inexistente, headers=h)
    assert r.status_code == 404
    assert (
        await db_superuser.fetchval("select count(*) from public.claves_idempotencia_panel where clave = $1", clave)
        == 0
    )
    valido = {"end_customer_id": str(a["cliente"]), "service_id": str(a["servicio"]), "total_sessions": 1}
    assert (await http(app).post("/packs", json=valido, headers=h)).status_code == 201


async def test_la_clave_de_un_usuario_no_devuelve_la_respuesta_a_otro_ni_cruza_negocios(
    dashboard, db_superuser, escenario
):
    a = escenario["a"]
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    clave = str(uuid.uuid4())
    cuerpo = {"end_customer_id": str(a["cliente"]), "service_id": str(a["servicio"]), "total_sessions": 3}
    como_owner = {**_h(escenario, "owner"), "Idempotency-Key": clave}
    assert (await http(app).post("/packs", json=cuerpo, headers=como_owner)).status_code == 201
    # Otro usuario de otro negocio con la misma clave: su propia alta, sin ver la del primero.
    b = escenario["b"]
    cuerpo_b = {"end_customer_id": str(b["cliente"]), "service_id": str(b["servicio"]), "total_sessions": 3}
    como_b = {**_h(escenario, "b_owner"), "Idempotency-Key": clave}
    r = await http(app).post("/packs", json=cuerpo_b, headers=como_b)
    assert r.status_code == 201 and "Idempotent-Replayed" not in r.headers
    assert (
        await db_superuser.fetchval("select count(*) from public.claves_idempotencia_panel where clave = $1", clave)
        == 2
    )


async def test_las_claves_vencidas_del_negocio_se_podan_al_dar_otra_alta(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    vieja = str(uuid.uuid4())
    await db_superuser.execute(
        "insert into public.claves_idempotencia_panel "
        "(tenant_id, auth_user_id, clave, operacion, huella, created_at) "
        "values ($1, $2, $3, 'pack', repeat('a', 64), now() - interval '25 hours')",
        a["tenant"],
        escenario["usuarios"]["owner"],
        vieja,
    )
    cuerpo = {"end_customer_id": str(a["cliente"]), "service_id": str(a["servicio"]), "total_sessions": 1}
    h = {**_h(escenario, "owner"), "Idempotency-Key": str(uuid.uuid4())}
    assert (await http(app).post("/packs", json=cuerpo, headers=h)).status_code == 201
    assert (
        await db_superuser.fetchval("select count(*) from public.claves_idempotencia_panel where clave = $1", vieja)
        == 0
    )


# --- altas con Idempotency-Key: servicio, profesional, cliente y turno manual -----------------------------------


def _con_clave(escenario, clave=None, quien="owner"):
    return {**_h(escenario, quien), "Idempotency-Key": clave or str(uuid.uuid4())}


async def _guardada(db, tenant, clave):
    fila = await db.fetchrow(
        "select auth_user_id, operacion, estado_http, respuesta is not null as con_respuesta "
        "from public.claves_idempotencia_panel where tenant_id = $1 and clave = $2",
        tenant,
        clave,
    )
    return None if fila is None else dict(fila)


async def _contar(db, sql, *args):
    return await db.fetchval(sql, *args)


async def test_dos_altas_de_servicio_con_la_misma_clave_crean_un_servicio(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    clave = str(uuid.uuid4())
    h = _con_clave(escenario, clave)
    cuerpo = {"name": "Servicio idempotente", "duration_minutes": 45, "price": 1500}
    primera = await http(app).post("/servicios", json=cuerpo, headers=h)
    segunda = await http(app).post("/servicios", json=cuerpo, headers=h)
    assert (primera.status_code, segunda.status_code) == (201, 201), (primera.text, segunda.text)
    assert segunda.json() == primera.json()
    assert segunda.headers["Idempotent-Replayed"] == "true"
    assert (
        await _contar(
            db_superuser,
            "select count(*) from public.services where tenant_id = $1 and name = 'Servicio idempotente'",
            a["tenant"],
        )
        == 1
    )
    assert await _guardada(db_superuser, a["tenant"], clave) == {
        "auth_user_id": escenario["usuarios"]["owner"],
        "operacion": "servicio",
        "estado_http": 201,
        "con_respuesta": True,
    }


async def test_dos_altas_de_profesional_con_la_misma_clave_crean_un_profesional(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    clave = str(uuid.uuid4())
    h = _con_clave(escenario, clave)
    primera = await http(app).post("/profesionales", json={"name": "Profesional idempotente"}, headers=h)
    segunda = await http(app).post("/profesionales", json={"name": "Profesional idempotente"}, headers=h)
    assert (primera.status_code, segunda.status_code) == (201, 201), (primera.text, segunda.text)
    assert segunda.json() == primera.json()
    assert (
        await _contar(
            db_superuser,
            "select count(*) from public.professionals where tenant_id = $1 and name = 'Profesional idempotente'",
            a["tenant"],
        )
        == 1
    )
    assert (await _guardada(db_superuser, a["tenant"], clave))["operacion"] == "profesional"


async def test_dos_altas_de_cliente_con_la_misma_clave_crean_un_cliente(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    clave = str(uuid.uuid4())
    h = _con_clave(escenario, clave)
    cuerpo = {"phone": "+5491155509876", "name": "Cliente idempotente"}
    primera = await http(app).post("/clientes", json=cuerpo, headers=h)
    segunda = await http(app).post("/clientes", json=cuerpo, headers=h)
    # sin clave, el segundo pedido sería 409 `cliente_duplicado` por el teléfono: con la clave es la misma respuesta
    assert (primera.status_code, segunda.status_code) == (201, 201), (primera.text, segunda.text)
    assert segunda.json() == primera.json()
    assert (
        await _contar(
            db_superuser,
            "select count(*) from public.end_customers where tenant_id = $1 and phone = '+5491155509876'",
            a["tenant"],
        )
        == 1
    )
    assert (await _guardada(db_superuser, a["tenant"], clave))["operacion"] == "cliente"


async def test_anonimizar_la_ficha_borra_las_claves_que_guardan_sus_datos_y_deja_las_de_otras(
    dashboard, db_superuser, escenario
):
    a = escenario["a"]
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    de_ana, de_otra = str(uuid.uuid4()), str(uuid.uuid4())
    ana = await http(app).post(
        "/clientes", json={"phone": "+5491155507001", "name": "Ana Idem"}, headers=_con_clave(escenario, de_ana)
    )
    otra = await http(app).post(
        "/clientes", json={"phone": "+5491155507002", "name": "Otra Idem"}, headers=_con_clave(escenario, de_otra)
    )
    assert (ana.status_code, otra.status_code) == (201, 201), (ana.text, otra.text)
    assert await _guardada(db_superuser, a["tenant"], de_ana) is not None
    r = await http(app).post(f"/clientes/{ana.json()['id']}/anonimizar", headers=_h(escenario, "owner"))
    assert r.status_code == 200, r.text
    assert await _guardada(db_superuser, a["tenant"], de_ana) is None  # su nombre y teléfono ya no están en la base
    assert await _guardada(db_superuser, a["tenant"], de_otra) is not None


async def test_anonimizar_como_web_reservas_borra_las_claves_que_guardan_los_datos_de_la_ficha(
    dashboard, conectar_como, db_superuser, escenario
):
    """El borrado que pide la propia persona desde la web no pasa por el panel: lo cubre el disparador de la base."""
    a = escenario["a"]
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    clave = str(uuid.uuid4())
    alta = await http(app).post(
        "/clientes", json={"phone": "+5491155507003", "name": "Web Idem"}, headers=_con_clave(escenario, clave)
    )
    assert alta.status_code == 201, alta.text
    assert await _guardada(db_superuser, a["tenant"], clave) is not None
    web = await conectar_como("web_reservas")
    async with web.transaction():
        await web.execute("select set_config('app.current_tenant_id', $1, true)", str(a["tenant"]))
        await web.fetchval("select public.anonymize_end_customer($1)", uuid.UUID(alta.json()["id"]))
    assert await _guardada(db_superuser, a["tenant"], clave) is None


async def test_una_provisional_abandonada_se_reconstruye_desde_la_fila_real_del_turno(
    dashboard, db_superuser, escenario
):
    a = escenario["a"]
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    clave = str(uuid.uuid4())
    h = _con_clave(escenario, clave)
    cuerpo = _alta(a, BASE + timedelta(days=40))
    primera = await http(app).post("/turnos", json=cuerpo, headers=h)
    assert primera.status_code == 201, primera.text
    turno = primera.json()["id"]
    # el proceso murió tras el COMMIT: queda la provisional, vieja, y el evento de Calendar ya guardado en el turno
    await db_superuser.execute(
        "update public.claves_idempotencia_panel set estado_http = 202, created_at = now() - interval '10 minutes', "
        "respuesta = jsonb_build_object('id', $3::text) where tenant_id = $1 and clave = $2",
        a["tenant"],
        clave,
        turno,
    )
    await db_superuser.execute(
        "update public.bookings set google_calendar_event_id = 'evt-reconstruido' where id = $1", uuid.UUID(turno)
    )
    repetida = await http(app).post("/turnos", json=cuerpo, headers=h)
    assert repetida.status_code == 201, repetida.text
    assert repetida.headers["Idempotent-Replayed"] == "true"
    reconstruida = TurnoCambiadoOut.model_validate(repetida.json())  # la fila real de detalle_booking cumple el modelo
    assert str(reconstruida.id) == turno
    assert reconstruida.google_calendar_event_id == "evt-reconstruido"
    assert reconstruida.calendario.estado == "creado" and reconstruida.aviso == "no_aplica"
    assert (await _guardada(db_superuser, a["tenant"], clave))["estado_http"] == 201
    # sin evento y sin Calendar conectado: lo que habría respondido la sincronización
    await db_superuser.execute(
        "update public.bookings set google_calendar_event_id = null where id = $1", uuid.UUID(turno)
    )
    await db_superuser.execute(
        "update public.claves_idempotencia_panel set estado_http = 202, created_at = now() - interval '10 minutes', "
        "respuesta = jsonb_build_object('id', $3::text) where tenant_id = $1 and clave = $2",
        a["tenant"],
        clave,
        turno,
    )
    sin_calendar = await http(app).post("/turnos", json=cuerpo, headers=h)
    assert sin_calendar.status_code == 201, sin_calendar.text
    assert TurnoCambiadoOut.model_validate(sin_calendar.json()).calendario.estado == "sin_conexion"
    assert await _contar(db_superuser, "select count(*) from public.bookings where id = $1", uuid.UUID(turno)) == 1


async def test_la_poda_global_borra_las_claves_vencidas_de_todos_los_negocios_sin_nuevas_altas(
    dashboard, db_superuser, escenario
):
    a, b = escenario["a"], escenario["b"]
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    vencida, vigente = str(uuid.uuid4()), str(uuid.uuid4())
    for clave in (vencida, vigente):
        pack = {"end_customer_id": str(a["cliente"]), "service_id": str(a["servicio"]), "total_sessions": 2}
        r = await http(app).post("/packs", json=pack, headers=_con_clave(escenario, clave))
        assert r.status_code == 201, r.text
    await db_superuser.execute(
        "update public.claves_idempotencia_panel set created_at = now() - interval '25 hours' "
        "where tenant_id = $1 and clave = $2",
        a["tenant"],
        vencida,
    )
    await db_superuser.execute(
        "insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella, created_at) "
        "values ($1, $2, $3, 'pack', $4, now() - interval '30 hours')",
        b["tenant"],
        escenario["usuarios"]["b_owner"],
        str(uuid.uuid4()),
        "0" * 64,
    )
    await db_superuser.execute("select * from public.podar_datos_web_vencidos()")
    assert await _guardada(db_superuser, a["tenant"], vencida) is None
    assert await _guardada(db_superuser, a["tenant"], vigente) is not None
    assert (
        await _contar(
            db_superuser, "select count(*) from public.claves_idempotencia_panel where tenant_id = $1", b["tenant"]
        )
        == 0
    )


async def test_dos_altas_de_turno_manual_con_la_misma_clave_crean_un_turno_y_repiten_la_respuesta_completa(
    dashboard, db_superuser, escenario
):
    a = escenario["a"]
    app, calendario, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    clave = str(uuid.uuid4())
    h = _con_clave(escenario, clave)
    cuerpo = _alta(a)
    primera = await http(app).post("/turnos", json=cuerpo, headers=h)
    llamadas = len(calendario.llamadas)
    segunda = await http(app).post("/turnos", json=cuerpo, headers=h)
    assert (primera.status_code, segunda.status_code) == (201, 201), (primera.text, segunda.text)
    assert segunda.json() == primera.json()  # completa: con el Calendar y el aviso de la primera vez
    assert segunda.headers["Idempotent-Replayed"] == "true"
    assert len(calendario.llamadas) == llamadas
    assert await _contar(db_superuser, "select count(*) from public.bookings where tenant_id = $1", a["tenant"]) == 1
    assert await _guardada(db_superuser, a["tenant"], clave) == {
        "auth_user_id": escenario["usuarios"]["owner"],
        "operacion": "turno",
        "estado_http": 201,
        "con_respuesta": True,
    }


async def test_un_turno_manual_rechazado_no_deja_la_clave(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    clave = str(uuid.uuid4())
    h = _con_clave(escenario, clave)
    ocupado = _alta(a)
    assert (await http(app).post("/turnos", json=ocupado, headers=_con_clave(escenario))).status_code == 201
    r = await http(app).post("/turnos", json=ocupado, headers=h)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "horario_ocupado"
    assert await _guardada(db_superuser, a["tenant"], clave) is None


async def test_dos_altas_simultaneas_de_servicio_con_la_misma_clave_crean_una_sola_vez(
    conectar_como, db_superuser, escenario
):
    a = escenario["a"]
    pool = _PoolDeVarias([await conectar_como("dashboard_service"), await conectar_como("dashboard_service")])
    app, _, _ = app_con_pool(pool)
    cliente = http(app)
    for ronda in range(5):
        h = _con_clave(escenario)
        cuerpo = {"name": f"Carrera {ronda}", "duration_minutes": 30, "price": 10}
        respuestas = await asyncio.gather(*(cliente.post("/servicios", json=cuerpo, headers=h) for _ in range(2)))
        assert [r.status_code for r in respuestas] == [201, 201], (ronda, [r.text for r in respuestas])
        assert respuestas[0].json() == respuestas[1].json()
        assert (
            await _contar(
                db_superuser,
                "select count(*) from public.services where tenant_id = $1 and name = $2",
                a["tenant"],
                f"Carrera {ronda}",
            )
            == 1
        )


async def test_dos_altas_simultaneas_de_turno_con_la_misma_clave_crean_un_turno_y_nunca_repiten_la_provisional(
    conectar_como, db_superuser, escenario
):
    a = escenario["a"]
    pool = _PoolDeVarias([await conectar_como("dashboard_service"), await conectar_como("dashboard_service")])
    app, _, _ = app_con_pool(pool)
    cliente = http(app)
    for ronda in range(5):
        clave = str(uuid.uuid4())
        h = _con_clave(escenario, clave)
        cuerpo = _alta(a, BASE + timedelta(days=20 + ronda))
        respuestas = await asyncio.gather(*(cliente.post("/turnos", json=cuerpo, headers=h) for _ in range(2)))
        estados = sorted(r.status_code for r in respuestas)
        assert estados in ([201, 201], [201, 409]), (ronda, [r.text for r in respuestas])
        completas = [r for r in respuestas if r.status_code == 201]
        for r in respuestas:
            if r.status_code == 409:
                assert r.json()["detail"]["codigo"] == "pedido_en_curso", r.text
                assert "Idempotent-Replayed" not in r.headers
        if len(completas) == 2:  # la segunda llegó con la primera ya terminada: misma respuesta completa
            assert completas[0].json() == completas[1].json()
        assert completas[0].json()["calendario"]["estado"] != "no_aplica"
        assert (
            await _contar(
                db_superuser,
                "select count(*) from public.bookings where tenant_id = $1 and lower(time_range) = $2",
                a["tenant"],
                BASE + timedelta(days=20 + ronda),
            )
            == 1
        )
        # el reintento posterior devuelve la respuesta completa de la primera vez, no la provisional
        reintento = await cliente.post("/turnos", json=cuerpo, headers=h)
        assert reintento.status_code == 201, reintento.text
        assert reintento.json() == completas[0].json()
        assert reintento.headers["Idempotent-Replayed"] == "true"


async def test_la_clave_de_otro_usuario_del_negocio_no_devuelve_la_respuesta_ajena(dashboard, db_superuser, escenario):
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    clave = str(uuid.uuid4())
    cuerpo = {"name": "Servicio compartido", "duration_minutes": 30, "price": 10}
    assert (await http(app).post("/servicios", json=cuerpo, headers=_con_clave(escenario, clave))).status_code == 201
    # otro negocio con la misma clave: su propia alta, no la respuesta del primero
    r = await http(app).post("/servicios", json=cuerpo, headers=_con_clave(escenario, clave, quien="b_owner"))
    assert r.status_code == 201 and "Idempotent-Replayed" not in r.headers


async def test_rechazar_con_motivo_marca_el_turno_guarda_el_motivo_y_no_lo_audita(dashboard, db_superuser, escenario):
    a = escenario["a"]
    app, _, bot = app_con_pool(_PoolDeUnaConexion(dashboard))
    turno = await _turno(db_superuser, a)
    r = await http(app).post(
        f"/turnos/{turno}/rechazar", json={"motivo": "No atendemos"}, headers=_h(escenario, "owner")
    )
    assert r.status_code == 200, r.text
    assert await db_superuser.fetchval("select cierre from public.bookings where id = $1", turno) == "rechazado"
    motivos = await db_superuser.fetch("select motivo from public.rechazos_turno where booking_id = $1", turno)
    assert [m["motivo"] for m in motivos] == ["No atendemos"]
    metadata = await db_superuser.fetchval(
        "select metadata::text from public.audit_log where entity_id = $1 and action = 'booking_rejected'", turno
    )
    assert "con_motivo" in metadata and "No atendemos" not in metadata
    assert bot.mensajes[0]["text"].endswith("Motivo del negocio: No atendemos")
    outbox = await db_superuser.fetch(
        "select params::text as params from public.notification_outbox where end_customer_id = $1", a["cliente"]
    )
    assert all("No atendemos" not in o["params"] for o in outbox)
