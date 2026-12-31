"""Job de vencimiento contra Postgres real, conectado como `scheduler_job`.

El job solo vence y encola: lo que se prueba acá es qué turnos y cambios de horario vence, a qué fichas les deja el
aviso en el outbox (con qué canal y cuándo), que no toca nada más del outbox y que los tenants no se mezclan.
"""

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest
from jobs_comun import clave_candado
from turnos_dominio import encolar_aviso_segun_canales
from turnos_negocio import (
    PLANTILLA_CAMBIO_HORARIO_VENCIDO,
    PLANTILLA_VENCIMIENTO,
    inicio_del_aviso,
    mensaje_aviso_turno,
    mensaje_vencimiento,
)

from jobs_vencimiento import ejecutar, ejecutar_unico

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

UTC = timezone.utc  # noqa: UP017
BASE = datetime(2031, 3, 1, 10, 0, tzinfo=UTC)


class PoolDeUnaConexion:
    """Pool de tamaño 1 sobre la conexión del rol `scheduler_job`."""

    def __init__(self, conn):
        self._conn = conn
        self._turno = asyncio.Lock()

    @asynccontextmanager
    async def acquire(self):
        async with self._turno:
            yield self._conn


class PoolDeConexiones:
    """Pool de varias conexiones del rol: el candado de instancia única retiene una durante toda la corrida."""

    def __init__(self, *conexiones):
        self._libres = asyncio.Queue()
        for c in conexiones:
            self._libres.put_nowait(c)

    @asynccontextmanager
    async def acquire(self):
        conn = await self._libres.get()
        try:
            yield conn
        finally:
            self._libres.put_nowait(conn)


class Reportes:
    def __init__(self):
        self.items = []

    def __call__(self, descripcion, **etiquetas):
        self.items.append((descripcion, etiquetas))


class Mundo:
    """Fábrica de tenants, fichas con los canales que se pidan y turnos para vencer."""

    def __init__(self, db):
        self.db = db
        self.tenants: list[uuid.UUID] = []
        self._dia = 0

    async def tenant(self, estado: str = "active") -> dict:
        d = {k: uuid.uuid4() for k in ("tenant", "prof", "servicio")}
        self.tenants.append(d["tenant"])
        await self.db.execute(
            "insert into public.tenants (id, name, slug) values ($1, 'V', $2)",
            d["tenant"],
            f"it-venc-{uuid.uuid4().hex[:10]}",
        )
        await self.db.execute(
            "insert into public.professionals (id, tenant_id, name) values ($1, $2, 'P')", d["prof"], d["tenant"]
        )
        await self.db.execute(
            "insert into public.services (id, tenant_id, name, duration_minutes, price) "
            "values ($1, $2, 'Corte', 30, 10)",
            d["servicio"],
            d["tenant"],
        )
        if estado != "active":
            await self.db.execute("update public.tenants set status = $2 where id = $1", d["tenant"], estado)
        return d

    async def ficha(self, t: dict, canales=(), *, anonimizada: bool = False) -> uuid.UUID:
        """Una ficha con los `canales` [(canal, identificador, verificado)]."""
        cliente = uuid.uuid4()
        await self.db.execute("insert into public.end_customers (id, tenant_id) values ($1, $2)", cliente, t["tenant"])
        for canal, identificador, verificado in canales:
            await self.db.execute(
                "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
                "values ($1, $2, $3, $4, case when $5 then now() end)",
                t["tenant"],
                cliente,
                canal,
                identificador,
                verificado,
            )
        if anonimizada:
            await self.db.execute("update public.end_customers set deleted_at = now() where id = $1", cliente)
        return cliente

    def _inicio(self) -> datetime:
        self._dia += 1
        return BASE + timedelta(days=self._dia)

    async def pendiente_vencido(self, t: dict, cliente: uuid.UUID) -> tuple[uuid.UUID, datetime]:
        turno, inicio = uuid.uuid4(), self._inicio()
        await self.db.execute(
            "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
            "status, pending_expires_at) values ($1, $2, $3, $4, $5, "
            "tstzrange($6::timestamptz, $6::timestamptz + interval '30 minutes'), 'pending', "
            "now() - interval '5 minutes')",
            turno,
            t["tenant"],
            cliente,
            t["servicio"],
            t["prof"],
            inicio,
        )
        return turno, inicio

    async def pendiente_vigente(self, t: dict, cliente: uuid.UUID) -> uuid.UUID:
        turno = uuid.uuid4()
        await self.db.execute(
            "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
            "status, pending_expires_at) values ($1, $2, $3, $4, $5, "
            "tstzrange($6::timestamptz, $6::timestamptz + interval '30 minutes'), 'pending', "
            "now() + interval '2 hours')",
            turno,
            t["tenant"],
            cliente,
            t["servicio"],
            t["prof"],
            self._inicio(),
        )
        return turno

    async def cambio_vencido(self, t: dict, cliente: uuid.UUID) -> tuple[uuid.UUID, datetime, datetime]:
        """Un turno confirmado con un cambio de horario pendiente cuyo plazo ya pasó."""
        turno, inicio, propuesto = uuid.uuid4(), self._inicio(), self._inicio() + timedelta(hours=5)
        await self.db.execute(
            "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
            "status) values ($1, $2, $3, $4, $5, tstzrange($6::timestamptz, $6::timestamptz + interval '30 minutes'), "
            "'confirmed')",
            turno,
            t["tenant"],
            cliente,
            t["servicio"],
            t["prof"],
            inicio,
        )
        await self.db.execute(
            "update public.bookings set starts_at_propuesto = $2::timestamptz, "
            "ends_at_propuesto = $2::timestamptz + interval '30 minutes', "
            "cambio_pendiente_expira_at = now() - interval '1 minute' where id = $1",
            turno,
            propuesto,
        )
        return turno, inicio, propuesto

    async def cambio_vencido_con_original_pasado(
        self, t: dict, cliente: uuid.UUID, *, hace: timedelta = timedelta(hours=3)
    ) -> tuple[uuid.UUID, datetime]:
        """Un turno confirmado cuyo horario original ya pasó y que tiene un cambio de horario pendiente vencido."""
        turno, propuesto = uuid.uuid4(), self._inicio()
        original = datetime.now(UTC) - hace - timedelta(days=self._dia)
        await self.db.execute(
            "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
            "status) values ($1, $2, $3, $4, $5, tstzrange($6::timestamptz, $6::timestamptz + interval '30 minutes'), "
            "'confirmed')",
            turno,
            t["tenant"],
            cliente,
            t["servicio"],
            t["prof"],
            original,
        )
        await self.db.execute(
            "update public.bookings set starts_at_propuesto = $2::timestamptz, "
            "ends_at_propuesto = $2::timestamptz + interval '30 minutes', "
            "cambio_pendiente_expira_at = now() - interval '1 minute' where id = $1",
            turno,
            propuesto,
        )
        return turno, original

    async def limpiar(self) -> None:
        if not self.tenants:
            return
        async with self.db.transaction():
            await self.db.execute("set local session_replication_role = replica")
            await self.db.execute("delete from public.audit_log where tenant_id = any($1::uuid[])", self.tenants)
            await self.db.execute("set local session_replication_role = origin")
            for tabla in (
                "claves_reserva_web",
                "codigos_web",
                "reservas_web_ip",
                "fallos_codigo_web",
                "notification_outbox",
                "notifications_log",
                "bookings",
                "professionals",
                "services",
                "canales_cliente",
                "end_customers",
            ):
                await self.db.execute(f"delete from public.{tabla} where tenant_id = any($1::uuid[])", self.tenants)
            await self.db.execute("delete from public.tenants where id = any($1::uuid[])", self.tenants)


@pytest.fixture
async def mundo(db_superuser):
    m = Mundo(db_superuser)
    try:
        yield m
    finally:
        await m.limpiar()


async def _correr(conectar_como, **kwargs):
    reportes = Reportes()
    pool = PoolDeUnaConexion(await conectar_como("scheduler_job"))
    resultado = await ejecutar(pool, reportar=reportes, **kwargs)
    assert reportes.items == [] and resultado.fallos == 0
    return resultado


async def _filas(db, tenant, plantilla):
    return await db.fetch(
        "select id, tenant_id, end_customer_id, channel, template, status, attempts, params, "
        "next_attempt_at, next_attempt_at <= now() as inmediata "
        "from public.notification_outbox where tenant_id = $1 and template = $2",
        tenant,
        plantilla,
    )


async def _estado(db, turno):
    return await db.fetchval("select status from public.bookings where id = $1", turno)


# --- turnos pendientes vencidos --------------------------------------------------------------------------------------


async def test_cada_ficha_con_algun_canal_verificado_recibe_su_aviso_con_el_mejor_canal_y_sin_envio_inmediato(
    conectar_como, db_superuser, mundo
):
    t = await mundo.tenant()
    solo_telegram = await mundo.ficha(t, [("telegram", "tg-1", True)])
    telegram_y_email = await mundo.ficha(t, [("email", "a@example.com", True), ("telegram", "tg-2", True)])
    solo_email = await mundo.ficha(t, [("email", "b@example.com", True)])
    solo_whatsapp = await mundo.ficha(t, [("whatsapp", "wa-1", True)])
    email_y_whatsapp = await mundo.ficha(t, [("email", "c@example.com", True), ("whatsapp", "wa-2", True)])
    esperados = {
        solo_telegram: "telegram",
        telegram_y_email: "telegram",
        solo_email: "email",
        solo_whatsapp: "whatsapp",
        email_y_whatsapp: "whatsapp",
    }
    turnos = {c: (await mundo.pendiente_vencido(t, c))[0] for c in esperados}

    r = await _correr(conectar_como)

    assert r.vencidos >= 5 and r.avisos_encolados >= 5 and r.exit_code == 0
    for cliente, canal in esperados.items():
        assert await _estado(db_superuser, turnos[cliente]) == "cancelled"
        (fila,) = [
            f for f in await _filas(db_superuser, t["tenant"], PLANTILLA_VENCIMIENTO) if f["end_customer_id"] == cliente
        ]
        assert (fila["channel"], fila["status"], fila["attempts"], fila["inmediata"]) == (canal, "pending", 0, True)
        assert str(fila["params"]).count(str(turnos[cliente])) == 1


async def test_ficha_anonimizada_sin_canales_o_con_canal_sin_verificar_no_recibe_aviso_pero_el_turno_se_cancela(
    conectar_como, db_superuser, mundo
):
    t = await mundo.tenant()
    anonimizada = await mundo.ficha(t, [("telegram", "tg-an", True)])
    sin_canales = await mundo.ficha(t)
    sin_verificar = await mundo.ficha(t, [("email", "d@example.com", False)])
    cancelados = []
    for cliente in (anonimizada, sin_canales, sin_verificar):
        cancelados.append((await mundo.pendiente_vencido(t, cliente))[0])
    await db_superuser.execute("update public.end_customers set deleted_at = now() where id = $1", anonimizada)

    r = await _correr(conectar_como)

    assert r.sin_aviso >= 3
    assert [await _estado(db_superuser, x) for x in cancelados] == ["cancelled"] * 3
    assert await _filas(db_superuser, t["tenant"], PLANTILLA_VENCIMIENTO) == []


async def test_tenant_suspendido_cancela_sin_encolar(conectar_como, db_superuser, mundo):
    t = await mundo.tenant(estado="suspended")
    cliente = await mundo.ficha(t, [("telegram", "tg-s", True)])
    turno, _ = await mundo.pendiente_vencido(t, cliente)
    await _correr(conectar_como)
    assert await _estado(db_superuser, turno) == "cancelled"
    assert await _filas(db_superuser, t["tenant"], PLANTILLA_VENCIMIENTO) == []


async def test_es_idempotente_y_no_toca_lo_que_no_vencio(conectar_como, db_superuser, mundo):
    t = await mundo.tenant()
    cliente = await mundo.ficha(t, [("email", "e@example.com", True)])
    vencido, _ = await mundo.pendiente_vencido(t, cliente)
    vigente = await mundo.pendiente_vigente(t, cliente)
    await _correr(conectar_como)
    await _correr(conectar_como)
    assert len(await _filas(db_superuser, t["tenant"], PLANTILLA_VENCIMIENTO)) == 1
    assert await _estado(db_superuser, vencido) == "cancelled" and await _estado(db_superuser, vigente) == "pending"


async def test_dos_tenants_con_vencidos_cada_aviso_queda_en_su_tenant(conectar_como, db_superuser, mundo):
    a, b = await mundo.tenant(), await mundo.tenant()
    ca = await mundo.ficha(a, [("telegram", "tg-a", True)])
    cb = await mundo.ficha(b, [("email", "b2@example.com", True)])
    turno_a, _ = await mundo.pendiente_vencido(a, ca)
    turno_b, _ = await mundo.pendiente_vencido(b, cb)
    vigente_b = await mundo.pendiente_vigente(b, cb)

    await _correr(conectar_como)

    (fila_a,) = await _filas(db_superuser, a["tenant"], PLANTILLA_VENCIMIENTO)
    (fila_b,) = await _filas(db_superuser, b["tenant"], PLANTILLA_VENCIMIENTO)
    assert (fila_a["end_customer_id"], fila_a["channel"], str(turno_a) in str(fila_a["params"])) == (
        ca,
        "telegram",
        True,
    )
    assert (fila_b["end_customer_id"], fila_b["channel"], str(turno_b) in str(fila_b["params"])) == (cb, "email", True)
    assert str(turno_b) not in str(fila_a["params"]) and str(turno_a) not in str(fila_b["params"])
    assert await _estado(db_superuser, vigente_b) == "pending"


async def test_el_job_no_reclama_ni_envia_ni_registra_envios(conectar_como, db_superuser, mundo):
    """La fila queda como nació: sin reclamo (ni intentos ni arriendo) y sin registro de envío."""
    t = await mundo.tenant()
    cliente = await mundo.ficha(t, [("telegram", "tg-n", True)])
    await mundo.pendiente_vencido(t, cliente)
    await _correr(conectar_como)
    (antes,) = await _filas(db_superuser, t["tenant"], PLANTILLA_VENCIMIENTO)
    await _correr(conectar_como)
    (fila,) = await _filas(db_superuser, t["tenant"], PLANTILLA_VENCIMIENTO)
    assert (fila["status"], fila["attempts"]) == ("pending", 0)
    assert fila["next_attempt_at"] == antes["next_attempt_at"]  # un reclamo la habría corrido por el arriendo
    registros = await db_superuser.fetchval(
        "select count(*) from public.notifications_log where tenant_id = $1", t["tenant"]
    )
    assert registros == 0


async def test_el_texto_del_aviso_lo_arma_turnos_negocio_a_partir_de_lo_encolado(conectar_como, db_superuser, mundo):
    t = await mundo.tenant()
    cliente = await mundo.ficha(t, [("email", "f@example.com", True)])
    _, inicio = await mundo.pendiente_vencido(t, cliente)
    await _correr(conectar_como)
    (fila,) = await _filas(db_superuser, t["tenant"], PLANTILLA_VENCIMIENTO)
    texto = mensaje_aviso_turno(
        fila["template"], servicio="Corte", profesional="P", inicio=inicio_del_aviso(fila, {"starts_at": inicio})
    )
    assert texto == mensaje_vencimiento(inicio, "Corte")


# --- cambios de horario pendientes vencidos --------------------------------------------------------------------------


async def test_un_cambio_de_horario_vencido_conserva_el_original_y_encola_su_aviso_con_la_plantilla_del_cambio(
    conectar_como, db_superuser, mundo
):
    t = await mundo.tenant()
    cliente = await mundo.ficha(t, [("email", "g@example.com", True), ("whatsapp", "wa-g", True)])
    turno, inicio, propuesto = await mundo.cambio_vencido(t, cliente)

    r = await _correr(conectar_como)

    assert r.cambios_vencidos >= 1 and r.cambios_avisos_encolados >= 1
    fila = await db_superuser.fetchrow(
        "select lower(time_range) as inicio, starts_at_propuesto, cambio_pendiente_expira_at, status "
        "from public.bookings where id = $1",
        turno,
    )
    assert (fila["inicio"], fila["starts_at_propuesto"], fila["cambio_pendiente_expira_at"], fila["status"]) == (
        inicio, None, None, "confirmed",
    )  # fmt: skip
    (aviso,) = await _filas(db_superuser, t["tenant"], PLANTILLA_CAMBIO_HORARIO_VENCIDO)
    assert (aviso["channel"], aviso["status"], aviso["attempts"], aviso["inmediata"]) == (
        "whatsapp",
        "pending",
        0,
        True,
    )
    assert str(turno) in str(aviso["params"]) and "inicio_propuesto" in str(aviso["params"])
    texto = mensaje_aviso_turno(
        aviso["template"], servicio="Corte", profesional="P", inicio=inicio_del_aviso(aviso, {"starts_at": inicio})
    )
    assert texto is not None and "venció sin respuesta del negocio" in texto and "sigue para el" in texto
    assert not await _filas(db_superuser, t["tenant"], PLANTILLA_VENCIMIENTO)
    assert propuesto != inicio


async def test_cambios_vencidos_de_dos_tenants_y_de_una_ficha_sin_canal(conectar_como, db_superuser, mundo):
    a, b, c = await mundo.tenant(), await mundo.tenant(), await mundo.tenant()
    ca = await mundo.ficha(a, [("telegram", "tg-ca", True)])
    cb = await mundo.ficha(b, [("email", "h@example.com", True)])
    cc = await mundo.ficha(c)
    await mundo.cambio_vencido(a, ca)
    await mundo.cambio_vencido(b, cb)
    sin_canal, _, _ = await mundo.cambio_vencido(c, cc)

    r = await _correr(conectar_como)

    assert r.cambios_sin_aviso >= 1
    (fa,) = await _filas(db_superuser, a["tenant"], PLANTILLA_CAMBIO_HORARIO_VENCIDO)
    (fb,) = await _filas(db_superuser, b["tenant"], PLANTILLA_CAMBIO_HORARIO_VENCIDO)
    assert (fa["channel"], fb["channel"]) == ("telegram", "email")
    assert await _filas(db_superuser, c["tenant"], PLANTILLA_CAMBIO_HORARIO_VENCIDO) == []
    revertido = await db_superuser.fetchval("select starts_at_propuesto from public.bookings where id = $1", sin_canal)
    assert revertido is None


# --- la regla es la misma que usan el bot y el dashboard -------------------------------------------------------------


async def test_la_funcion_sql_aplica_la_regla_compartida_del_dominio(conectar_como, db_superuser, mundo):
    """Para cada configuración de ficha, la fila que encola el job es la que encola `encolar_aviso_segun_canales`."""
    t = await mundo.tenant()
    configuraciones = {
        "solo_telegram": ([("telegram", "tg-r1", True)], False),
        "telegram_y_email": ([("telegram", "tg-r2", True), ("email", "r2@example.com", True)], False),
        "solo_email": ([("email", "r3@example.com", True)], False),
        "solo_whatsapp": ([("whatsapp", "wa-r4", True)], False),
        "dos_telegram": ([("telegram", "tg-r5", True), ("telegram", "tg-r5b", True)], False),
        "sin_verificar": ([("email", "r6@ejemplo.com", False)], False),
        "sin_canales": ([], False),
        "anonimizada": ([("telegram", "tg-r7", True)], True),
    }
    fichas, turnos = {}, {}
    for nombre, (canales, anonimizada) in configuraciones.items():
        fichas[nombre] = await mundo.ficha(t, canales)
        turnos[nombre], _ = await mundo.pendiente_vencido(t, fichas[nombre])
        if anonimizada:
            await db_superuser.execute(
                "update public.end_customers set deleted_at = now() where id = $1", fichas[nombre]
            )

    # lo que encolaría el bot o el dashboard (confirmado por el commit para poder leer la fila con el superusuario)
    dashboard = await conectar_como("dashboard_service")
    del_dominio = {}
    for nombre, cliente in fichas.items():
        async with dashboard.transaction():
            await dashboard.execute("select set_config('app.current_tenant_id', $1, true)", str(t["tenant"]))
            aviso = await encolar_aviso_segun_canales(
                dashboard,
                end_customer_id=cliente,
                plantilla=PLANTILLA_VENCIMIENTO,
                booking_id=turnos[nombre],
                inicio=BASE,
            )
        canal = None
        if aviso.outbox_id is not None:
            canal = await db_superuser.fetchval(
                "select channel from public.notification_outbox where id = $1", aviso.outbox_id
            )
        del_dominio[nombre] = (aviso.estado == "encolado", canal)
    await db_superuser.execute("delete from public.notification_outbox where tenant_id = $1", t["tenant"])

    await _correr(conectar_como)

    del_job = {}
    for nombre, cliente in fichas.items():
        filas = [
            f for f in await _filas(db_superuser, t["tenant"], PLANTILLA_VENCIMIENTO) if f["end_customer_id"] == cliente
        ]
        del_job[nombre] = (bool(filas), filas[0]["channel"] if filas else None)
    assert del_job == del_dominio
    assert del_job["solo_email"] == (True, "email") and del_job["anonimizada"] == (False, None)


# --- auditoría por negocio ------------------------------------------------------------------------------------------


async def _auditoria(db, accion, tenants):
    return await db.fetch(
        "select tenant_id, actor_type, actor_id, action, entity, entity_id, metadata::text as metadata "
        "from public.audit_log where action = $1 and tenant_id = any($2::uuid[])",
        accion,
        tenants,
    )


async def test_cada_turno_vencido_deja_un_audit_log_con_el_tenant_de_su_turno(conectar_como, db_superuser, mundo):
    a, b = await mundo.tenant(), await mundo.tenant()
    ca = await mundo.ficha(a, [("telegram", "tg-a", True)])
    cb = await mundo.ficha(b)  # sin canal: no hay aviso, pero el turno igual se cancela y se audita
    turno_a, _ = await mundo.pendiente_vencido(a, ca)
    turno_a2, _ = await mundo.pendiente_vencido(a, ca)
    turno_b, _ = await mundo.pendiente_vencido(b, cb)
    vigente_b = await mundo.pendiente_vigente(b, cb)

    await _correr(conectar_como)

    filas = await _auditoria(db_superuser, "booking_expired", [a["tenant"], b["tenant"]])
    assert sorted((f["tenant_id"], f["entity_id"]) for f in filas) == sorted(
        [(a["tenant"], turno_a), (a["tenant"], turno_a2), (b["tenant"], turno_b)]
    )
    assert {f["entity"] for f in filas} == {"bookings"}
    assert {f["actor_type"] for f in filas} == {"system"} and {f["actor_id"] for f in filas} == {None}
    assert vigente_b not in {f["entity_id"] for f in filas}


async def test_el_audit_log_del_vencimiento_no_lleva_datos_de_la_persona(conectar_como, db_superuser, mundo):
    a = await mundo.tenant()
    c = await mundo.ficha(a, [("email", "persona.privada@example.com", True)])
    await mundo.pendiente_vencido(a, c)

    await _correr(conectar_como)

    (fila,) = await _auditoria(db_superuser, "booking_expired", [a["tenant"]])
    assert "persona.privada" not in fila["metadata"] and str(c) not in fila["metadata"]


async def test_un_cambio_de_horario_vencido_deja_su_audit_log_con_el_tenant_de_su_turno(
    conectar_como, db_superuser, mundo
):
    a, b = await mundo.tenant(), await mundo.tenant()
    ca = await mundo.ficha(a, [("telegram", "tg-a", True)])
    cb = await mundo.ficha(b)
    turno_a, _, _ = await mundo.cambio_vencido(a, ca)
    turno_b, _, _ = await mundo.cambio_vencido(b, cb)

    await _correr(conectar_como)

    filas = await _auditoria(db_superuser, "booking_change_expired", [a["tenant"], b["tenant"]])
    assert sorted((f["tenant_id"], f["entity_id"]) for f in filas) == sorted(
        [(a["tenant"], turno_a), (b["tenant"], turno_b)]
    )
    assert await _auditoria(db_superuser, "booking_expired", [a["tenant"], b["tenant"]]) == []


async def test_un_tenant_suspendido_audita_su_turno_cancelado_aunque_no_se_encole_aviso(
    conectar_como, db_superuser, mundo
):
    s = await mundo.tenant("suspended")
    c = await mundo.ficha(s, [("telegram", "tg-s", True)])
    turno, _ = await mundo.pendiente_vencido(s, c)

    await _correr(conectar_como)

    assert await _filas(db_superuser, s["tenant"], PLANTILLA_VENCIMIENTO) == []
    (fila,) = await _auditoria(db_superuser, "booking_expired", [s["tenant"]])
    assert (fila["tenant_id"], fila["entity_id"]) == (s["tenant"], turno)


async def test_una_segunda_corrida_no_repite_la_auditoria(conectar_como, db_superuser, mundo):
    a = await mundo.tenant()
    c = await mundo.ficha(a, [("telegram", "tg-a", True)])
    await mundo.pendiente_vencido(a, c)
    await mundo.cambio_vencido(a, c)

    await _correr(conectar_como)
    await _correr(conectar_como)

    assert len(await _auditoria(db_superuser, "booking_expired", [a["tenant"]])) == 1
    assert len(await _auditoria(db_superuser, "booking_change_expired", [a["tenant"]])) == 1


async def test_sin_nada_vencido_no_se_audita_nada(conectar_como, db_superuser, mundo):
    a = await mundo.tenant()
    c = await mundo.ficha(a, [("telegram", "tg-a", True)])
    await mundo.pendiente_vigente(a, c)

    r = await _correr(conectar_como)

    assert (r.vencidos, r.cambios_vencidos) == (0, 0)
    assert await _auditoria(db_superuser, "booking_expired", [a["tenant"]]) == []


async def test_dos_corridas_simultaneas_auditan_cada_turno_una_sola_vez(conectar_como, db_superuser, mundo):
    a, b = await mundo.tenant(), await mundo.tenant()
    turnos = []
    for t in (a, b):
        c = await mundo.ficha(t, [("telegram", f"tg-{t['tenant'].hex[:6]}", True)])
        for _ in range(3):
            turnos.append((await mundo.pendiente_vencido(t, c))[0])

    resultados = await asyncio.gather(
        *[
            ejecutar(PoolDeUnaConexion(await conectar_como("scheduler_job")), reportar=lambda *_, **__: None)
            for _ in range(2)
        ]
    )

    assert sum(r.vencidos for r in resultados) == 6 and all(r.fallos == 0 for r in resultados)
    filas = await _auditoria(db_superuser, "booking_expired", [a["tenant"], b["tenant"]])
    assert sorted(f["entity_id"] for f in filas) == sorted(turnos)


async def test_el_job_no_puede_escribir_en_audit_log_por_su_cuenta(conectar_como):
    conn = await conectar_como("scheduler_job")
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await conn.execute(
            "insert into public.audit_log (tenant_id, actor_type, action) values ($1, 'system', 'x')", uuid.uuid4()
        )
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await conn.fetchval("select * from public.audit_log limit 1")


# --- un negocio por vez ---------------------------------------------------------------------------------------------


@asynccontextmanager
async def _trigger_que_falla_para(db, tenant):
    """Trigger de prueba: cancelar un pending de `tenant` falla (una fila problemática de ese negocio)."""
    sufijo = uuid.uuid4().hex[:8]
    funcion = f"public.zz_falla_vencimiento_{sufijo}"
    await db.execute(
        f"create function {funcion}() returns trigger language plpgsql as $$ "
        f"begin if old.tenant_id = '{tenant}' then raise exception 'falla de prueba'; end if; return new; end $$"
    )
    await db.execute(
        f"create trigger zz_falla_vencimiento_{sufijo} before update on public.bookings for each row "
        f"when (old.status = 'pending' and new.status = 'cancelled') execute function {funcion}()"
    )
    try:
        yield
    finally:
        await db.execute(f"drop trigger zz_falla_vencimiento_{sufijo} on public.bookings")
        await db.execute(f"drop function {funcion}()")


async def test_un_negocio_con_una_fila_que_falla_no_frena_el_vencimiento_de_los_demas(
    conectar_como, db_superuser, mundo, caplog
):
    a, b = await mundo.tenant(), await mundo.tenant()
    ca, cb = await mundo.ficha(a, [("telegram", "tg-a", True)]), await mundo.ficha(b, [("telegram", "tg-b", True)])
    turno_a, _ = await mundo.pendiente_vencido(a, ca)
    cambio_a, _, _ = await mundo.cambio_vencido(a, ca)
    turno_b, _ = await mundo.pendiente_vencido(b, cb)
    reportes = Reportes()

    async with _trigger_que_falla_para(db_superuser, a["tenant"]):
        pool = PoolDeUnaConexion(await conectar_como("scheduler_job"))
        with caplog.at_level(logging.INFO, logger="jobs_vencimiento"):
            r = await ejecutar(pool, reportar=reportes)

    assert (r.fallos, r.exit_code, r.vencidos, r.cambios_vencidos) == (1, 1, 1, 1)
    assert (
        await _estado(db_superuser, turno_a) == "pending"
    )  # el turno de A quedó como estaba (su transacción volvió atrás)
    assert await _estado(db_superuser, turno_b) == "cancelled"
    assert reportes.items == [("no se pudo vencer turnos", {"motivo": "RaiseError", "tenant_id": str(a["tenant"])})]
    (fallo,) = [x for x in caplog.records if x.getMessage() == "vencimiento_fallo"]
    assert fallo.tenant_id == str(a["tenant"]) and "falla de prueba" not in caplog.text
    assert [f["entity_id"] for f in await _auditoria(db_superuser, "booking_expired", [a["tenant"], b["tenant"]])] == [
        turno_b
    ]
    assert len(await _filas(db_superuser, b["tenant"], PLANTILLA_VENCIMIENTO)) == 1
    assert await _filas(db_superuser, a["tenant"], PLANTILLA_VENCIMIENTO) == []
    # el paso siguiente del mismo negocio que falló sí corrió: su cambio de horario se revirtió y quedó auditado
    (rev,) = await _auditoria(db_superuser, "booking_change_expired", [a["tenant"]])
    assert (rev["tenant_id"], rev["entity_id"]) == (a["tenant"], cambio_a)


async def test_la_funcion_de_un_negocio_no_toca_los_turnos_de_otro(conectar_como, db_superuser, mundo):
    a, b = await mundo.tenant(), await mundo.tenant()
    turno_a, _ = await mundo.pendiente_vencido(a, await mundo.ficha(a))
    turno_b, _ = await mundo.pendiente_vencido(b, await mundo.ficha(b))
    conn = await conectar_como("scheduler_job")

    filas = await conn.fetch("select * from public.expire_pending_bookings($1)", a["tenant"])

    assert [(f["tenant_id"], f["booking_id"]) for f in filas] == [(a["tenant"], turno_a)]
    assert await _estado(db_superuser, turno_a) == "cancelled" and await _estado(db_superuser, turno_b) == "pending"
    assert await conn.fetch("select * from public.expire_pending_bookings($1)", a["tenant"]) == []  # idempotente
    assert await conn.fetch("select * from public.expire_pending_bookings($1)", uuid.uuid4()) == []  # negocio sin nada
    assert await conn.fetch("select * from public.expire_pending_bookings($1)", None) == []  # sin negocio: nada


async def test_el_listado_trae_solo_los_negocios_con_algo_vencido_sin_repetir(conectar_como, mundo):
    con_turnos, con_cambio, sin_nada = await mundo.tenant(), await mundo.tenant(), await mundo.tenant()
    c1, c2, c3 = await mundo.ficha(con_turnos), await mundo.ficha(con_cambio), await mundo.ficha(sin_nada)
    await mundo.pendiente_vencido(con_turnos, c1)
    await mundo.pendiente_vencido(con_turnos, c1)
    await mundo.cambio_vencido(con_cambio, c2)
    await mundo.pendiente_vigente(sin_nada, c3)
    conn = await conectar_como("scheduler_job")

    negocios = [f["tenant_id"] for f in await conn.fetch("select tenant_id from public.tenants_con_vencimientos()")]

    propios = {con_turnos["tenant"], con_cambio["tenant"], sin_nada["tenant"]}
    assert sorted(t for t in negocios if t in propios) == sorted([con_turnos["tenant"], con_cambio["tenant"]])
    assert len(negocios) == len(set(negocios))


async def test_un_negocio_con_solo_turnos_vigentes_no_vence_nada_ni_falla(conectar_como, mundo):
    a = await mundo.tenant()
    await mundo.pendiente_vigente(a, await mundo.ficha(a))
    r = await _correr(conectar_como)
    assert (r.vencidos, r.cambios_vencidos, r.fallos) == (0, 0, 0)


# --- cambio vencido con el horario original ya pasado: el turno se cancela y se avisa ---------------------------------

CAMBIO_CANCELADO = "cambio_horario_vencido_cancelado"
AVISO_NEGOCIO_CANCELADO = "aviso_negocio_cambio_vencido_cancelado"


async def _avisos_del_turno(db, tenant, turno):
    return await db.fetch(
        "select destino, template, channel, end_customer_id, status, attempts, params "
        "from public.notification_outbox where tenant_id = $1 and params ->> 'booking_id' = $2 order by template",
        tenant,
        str(turno),
    )


async def test_un_cambio_vencido_con_el_original_pasado_cancela_el_turno_y_avisa_a_la_persona_y_al_negocio(
    conectar_como, db_superuser, mundo
):
    t = await mundo.tenant()
    cliente = await mundo.ficha(t, [("email", "p@example.com", True), ("telegram", "tg-p", True)])
    turno, original = await mundo.cambio_vencido_con_original_pasado(t, cliente)

    r = await _correr(conectar_como)

    assert r.cambios_vencidos >= 1 and r.cambios_avisos_encolados >= 1
    fila = await db_superuser.fetchrow(
        "select status, starts_at_propuesto, ends_at_propuesto, cambio_pendiente_expira_at, "
        "lower(time_range) as inicio from public.bookings where id = $1",
        turno,
    )
    assert tuple(fila) == ("cancelled", None, None, None, original)  # el estado del cambio se limpia
    avisos = {a["template"]: a for a in await _avisos_del_turno(db_superuser, t["tenant"], turno)}
    assert set(avisos) == {CAMBIO_CANCELADO, AVISO_NEGOCIO_CANCELADO, "sincronizacion_calendar"}
    persona, negocio = avisos[CAMBIO_CANCELADO], avisos[AVISO_NEGOCIO_CANCELADO]
    assert (persona["destino"], persona["channel"], persona["end_customer_id"]) == ("cliente", "telegram", cliente)
    assert (negocio["destino"], negocio["channel"], negocio["end_customer_id"]) == ("negocio", None, None)
    assert {persona["status"], negocio["status"]} == {"pending"} and {persona["attempts"], negocio["attempts"]} == {0}
    assert "inicio_propuesto" in str(persona["params"]) and "inicio" in str(negocio["params"])
    (auditoria,) = await _auditoria(db_superuser, "booking_change_expired", [t["tenant"]])
    assert auditoria["entity_id"] == turno and "cambio_horario_expirado_original_pasado" in auditoria["metadata"]


async def test_el_original_pasado_se_cancela_y_el_futuro_vuelve_a_su_horario(conectar_como, db_superuser, mundo):
    t = await mundo.tenant()
    cliente = await mundo.ficha(t, [("telegram", "tg-borde", True)])
    ya_paso, _ = await mundo.cambio_vencido_con_original_pasado(t, cliente)
    futuro, _, _ = await mundo.cambio_vencido(t, cliente)

    await _correr(conectar_como)

    assert await _estado(db_superuser, ya_paso) == "cancelled"
    assert await _estado(db_superuser, futuro) == "confirmed"
    assert [a["template"] for a in await _avisos_del_turno(db_superuser, t["tenant"], futuro)] == [
        PLANTILLA_CAMBIO_HORARIO_VENCIDO
    ]


async def test_una_ficha_sin_canales_cancela_y_avisa_solo_al_negocio(conectar_como, db_superuser, mundo):
    t = await mundo.tenant()
    cliente = await mundo.ficha(t)
    turno, _ = await mundo.cambio_vencido_con_original_pasado(t, cliente)

    await _correr(conectar_como)

    assert await _estado(db_superuser, turno) == "cancelled"
    assert {a["template"] for a in await _avisos_del_turno(db_superuser, t["tenant"], turno)} == {
        AVISO_NEGOCIO_CANCELADO,
        "sincronizacion_calendar",
    }


async def test_si_el_job_corre_dos_veces_sale_un_solo_aviso_por_turno(conectar_como, db_superuser, mundo):
    t = await mundo.tenant()
    cliente = await mundo.ficha(t, [("telegram", "tg-dos", True)])
    turno, _ = await mundo.cambio_vencido_con_original_pasado(t, cliente)

    await _correr(conectar_como)
    antes = await _avisos_del_turno(db_superuser, t["tenant"], turno)
    segunda = await _correr(conectar_como)

    assert segunda.cambios_vencidos == 0
    assert len(antes) == 3 and len(await _avisos_del_turno(db_superuser, t["tenant"], turno)) == 3
    assert len(await _auditoria(db_superuser, "booking_change_expired", [t["tenant"]])) == 1


async def test_dos_vencimientos_simultaneos_avisan_y_auditan_cada_turno_una_sola_vez(
    conectar_como, db_superuser, mundo
):
    t = await mundo.tenant()
    cliente = await mundo.ficha(t, [("telegram", "tg-sim", True)])
    cancelados = [(await mundo.cambio_vencido_con_original_pasado(t, cliente))[0] for _ in range(3)]
    revertidos = [(await mundo.cambio_vencido(t, cliente))[0] for _ in range(3)]

    resultados = await asyncio.gather(
        *[
            ejecutar(PoolDeUnaConexion(await conectar_como("scheduler_job")), reportar=lambda *_, **__: None)
            for _ in range(2)
        ]
    )

    assert sum(r.cambios_vencidos for r in resultados) == 6 and all(r.fallos == 0 for r in resultados)
    for turno in cancelados:
        assert await _estado(db_superuser, turno) == "cancelled"
        assert len(await _avisos_del_turno(db_superuser, t["tenant"], turno)) == 3
    for turno in revertidos:
        assert [a["template"] for a in await _avisos_del_turno(db_superuser, t["tenant"], turno)] == [
            PLANTILLA_CAMBIO_HORARIO_VENCIDO
        ]
    filas = await _auditoria(db_superuser, "booking_change_expired", [t["tenant"]])
    assert sorted(f["entity_id"] for f in filas) == sorted(cancelados + revertidos)


async def test_vencer_un_negocio_no_toca_los_turnos_ni_los_avisos_de_otro(conectar_como, db_superuser, mundo):
    a, b = await mundo.tenant(), await mundo.tenant()
    ca = await mundo.ficha(a, [("telegram", "tg-a2", True)])
    cb = await mundo.ficha(b, [("telegram", "tg-b2", True)])
    turno_a, _ = await mundo.cambio_vencido_con_original_pasado(a, ca)
    turno_b, _ = await mundo.cambio_vencido_con_original_pasado(b, cb)

    conn = await conectar_como("scheduler_job")
    filas = await conn.fetch("select * from public.revert_expired_booking_changes($1)", a["tenant"])

    assert [(f["tenant_id"], f["booking_id"]) for f in filas] == [(a["tenant"], turno_a)]
    assert await _estado(db_superuser, turno_a) == "cancelled" and await _estado(db_superuser, turno_b) == "confirmed"
    assert await _avisos_del_turno(db_superuser, b["tenant"], turno_b) == []
    auditadas = await _auditoria(db_superuser, "booking_change_expired", [a["tenant"], b["tenant"]])
    assert {f["tenant_id"] for f in auditadas} == {a["tenant"]}


# --- poda global de los datos efímeros de la web ----------------------------------------------------------------------

TABLAS_WEB = ("codigos_web", "reservas_web_ip", "fallos_codigo_web", "claves_reserva_web")
HUELLA = "a" * 64


async def _sembrar_web(db, t: dict, cliente: uuid.UUID, *, vencidas: int = 2) -> None:
    """`vencidas` filas viejas (2 horas; 3 días las claves) y una vigente en cada tabla efímera de la web."""
    await db.execute("set session_replication_role = replica")
    try:
        for i in range(vencidas + 1):
            vieja = i < vencidas
            edad = "interval '2 hours'" if vieja else "interval '5 minutes'"
            edad_clave = "interval '3 days'" if vieja else "interval '1 minute'"
            await db.execute(
                "insert into public.codigos_web (tenant_id, email_hash, codigo_hash, created_at, expira_at) "
                f"values ($1, repeat('1', 64), repeat('2', 64), now() - {edad}, now() - {edad} + interval '5 minutes')",  # noqa: S608
                t["tenant"],
            )
            await db.execute(
                "insert into public.reservas_web_ip (tenant_id, ip_hash, created_at) "
                f"values ($1, repeat('3', 64), now() - {edad})",  # noqa: S608
                t["tenant"],
            )
            await db.execute(
                "insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash, created_at) "
                f"values ($1, repeat('4', 64), repeat('5', 64), now() - {edad})",  # noqa: S608
                t["tenant"],
            )
            await db.execute(
                "insert into public.claves_reserva_web (tenant_id, end_customer_id, clave, booking_id, huella, "
                f"created_at) values ($1, $2, $3, gen_random_uuid(), $4, now() - {edad_clave})",  # noqa: S608
                t["tenant"],
                cliente,
                f"clave-poda-{i:04d}",
                HUELLA,
            )
    finally:
        await db.execute("set session_replication_role = origin")


async def _contar_web(db, t: dict) -> dict:
    return {
        tabla: await db.fetchval(f"select count(*) from public.{tabla} where tenant_id = $1", t["tenant"])  # noqa: S608
        for tabla in TABLAS_WEB
    }


async def test_una_corrida_poda_los_datos_web_vencidos_de_negocios_sin_trafico_y_repetirla_no_borra_mas(
    conectar_como, db_superuser, mundo, caplog
):
    a, b = await mundo.tenant(), await mundo.tenant()
    ca, cb = await mundo.ficha(a), await mundo.ficha(b)
    await _sembrar_web(db_superuser, a, ca, vencidas=2)
    await _sembrar_web(db_superuser, b, cb, vencidas=3)

    with caplog.at_level(logging.INFO, logger="jobs_vencimiento"):
        r = await _correr(conectar_como)

    # se borró lo de los dos negocios (puede sumarse lo de otros datos de la base de prueba, nunca menos)
    assert r.web_codigos_borrados >= 5 and r.web_reservas_ip_borradas >= 5
    assert r.web_fallos_borrados >= 5 and r.web_claves_borradas >= 5
    for negocio in (a, b):
        assert await _contar_web(db_superuser, negocio) == dict.fromkeys(TABLAS_WEB, 1)  # solo queda la vigente
    (resumen,) = [x for x in caplog.records if x.getMessage() == "vencimiento_terminado"]
    assert resumen.web_claves_borradas == r.web_claves_borradas
    assert str(a["tenant"]) not in caplog.text and str(b["tenant"]) not in caplog.text

    otra = await _correr(conectar_como)
    assert (
        otra.web_codigos_borrados,
        otra.web_reservas_ip_borradas,
        otra.web_fallos_borrados,
        otra.web_claves_borradas,
    ) == (0, 0, 0, 0)
    for negocio in (a, b):
        assert await _contar_web(db_superuser, negocio) == dict.fromkeys(TABLAS_WEB, 1)


async def test_una_corrida_informa_las_solicitudes_de_cambio_de_email_vencidas_y_deja_las_vigentes(
    conectar_como, db_superuser, mundo, caplog
):
    a = await mundo.tenant()
    personas = [uuid.uuid4() for _ in range(3)]
    await db_superuser.execute("set session_replication_role = replica")
    try:
        for persona in personas:
            await db_superuser.execute(
                "insert into public.tenant_users (id, tenant_id) values ($1, $2)", persona, a["tenant"]
            )
        # dos vencidas hace más de 24 horas (se podan) y una vigente (se queda)
        for persona, creada, vence in (
            (personas[0], "interval '4 days'", "interval '3 days'"),
            (personas[1], "interval '5 days'", "interval '4 days'"),
            (personas[2], "interval '1 hour'", "interval '-47 hours'"),
        ):
            await db_superuser.execute(
                "insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, "
                f"created_at, expira_at) values ($1, $2, $3, $4, now() - {creada}, now() - {vence})",  # noqa: S608
                a["tenant"],
                persona,
                f"nuevo-{persona.hex[:8]}@ejemplo.test",
                persona.hex * 2,
            )
    finally:
        await db_superuser.execute("set session_replication_role = origin")

    try:
        with caplog.at_level(logging.INFO, logger="jobs_vencimiento"):
            r = await _correr(conectar_como)

        assert r.web_cambios_email_borrados >= 2
        (resumen,) = [x for x in caplog.records if x.getMessage() == "vencimiento_terminado"]
        assert resumen.web_cambios_email_borrados == r.web_cambios_email_borrados
        assert "ejemplo.test" not in caplog.text
        quedan = await db_superuser.fetchval(
            "select count(*) from public.solicitudes_cambio_email where tenant_id = $1", a["tenant"]
        )
        assert quedan == 1
        assert (await _correr(conectar_como)).web_cambios_email_borrados == 0
    finally:
        # el `mundo` borra el negocio al terminar: antes se van las personas que sembró este test
        await db_superuser.execute("set session_replication_role = replica")
        try:
            await db_superuser.execute("delete from public.solicitudes_cambio_email where tenant_id = $1", a["tenant"])
            await db_superuser.execute("delete from public.tenant_users where tenant_id = $1", a["tenant"])
        finally:
            await db_superuser.execute("set session_replication_role = origin")


async def test_sin_datos_web_vencidos_la_poda_no_borra_nada_ni_falla(conectar_como, db_superuser, mundo):
    a = await mundo.tenant()
    await _sembrar_web(db_superuser, a, await mundo.ficha(a), vencidas=0)
    await _correr(conectar_como)  # deja la base sin vencidos de otras pruebas
    r = await _correr(conectar_como)
    assert (r.web_codigos_borrados, r.web_reservas_ip_borradas, r.web_fallos_borrados, r.web_claves_borradas) == (
        0,
        0,
        0,
        0,
    )
    assert await _contar_web(db_superuser, a) == dict.fromkeys(TABLAS_WEB, 1)


async def test_una_corrida_poda_el_tope_general_de_pedidos_sin_que_entre_ningun_pedido(
    conectar_como, db_superuser, caplog
):
    # la tabla no es de ningún negocio: las filas propias se reconocen por su hash
    vencido, vigente = uuid.uuid4().hex * 2, uuid.uuid4().hex * 2
    insertar = "insert into public.pedidos_codigo_web_global (email_hash, created_at) values ($1, now() - $2::interval)"
    contar = "select count(*) from public.pedidos_codigo_web_global where email_hash = $1"
    try:
        for huella, edad in ((vencido, timedelta(minutes=61)), (vigente, timedelta(minutes=50))):
            await db_superuser.execute(insertar, huella, edad)

        with caplog.at_level(logging.INFO, logger="jobs_vencimiento"):
            r = await _correr(conectar_como)

        assert r.web_pedidos_globales_borrados >= 1
        assert await db_superuser.fetchval(contar, vencido) == 0
        assert await db_superuser.fetchval(contar, vigente) == 1
        (resumen,) = [x for x in caplog.records if x.getMessage() == "vencimiento_terminado"]
        assert resumen.web_pedidos_globales_borrados == r.web_pedidos_globales_borrados
        assert vencido not in caplog.text
        assert (await _correr(conectar_como)).web_pedidos_globales_borrados == 0
    finally:
        await db_superuser.execute(
            "delete from public.pedidos_codigo_web_global where email_hash = any($1::text[])", [vencido, vigente]
        )


async def test_el_job_con_el_rol_real_no_puede_leer_ni_borrar_las_tablas_web_por_su_cuenta(conectar_como):
    conn = await conectar_como("scheduler_job")
    for tabla in TABLAS_WEB:
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.fetchval(f"select count(*) from public.{tabla}")  # noqa: S608
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.execute(f"delete from public.{tabla}")  # noqa: S608


# --- una corrida cortada a la mitad y una sola instancia a la vez --------------------------------------------------


async def _pool_de_dos(conectar_como):
    return PoolDeConexiones(await conectar_como("scheduler_job"), await conectar_como("scheduler_job"))


class ProcesoCortado(BaseException):  # noqa: N818 - no es un Exception: ningún `except Exception` del job lo captura
    """El proceso desaparece en medio de la corrida (como un SIGKILL): nada del job puede atraparlo."""


class ConexionQueSeCorta:
    """La conexión real del rol, que corta el proceso cuando pide vencer los turnos de un negocio puntual."""

    def __init__(self, conn, tenant_de_corte):
        self._conn = conn
        self._tenant_de_corte = tenant_de_corte

    async def fetch(self, sql, *args):
        if "expire_pending_bookings" in sql and args[0] == self._tenant_de_corte:
            raise ProcesoCortado
        return await self._conn.fetch(sql, *args)

    def __getattr__(self, nombre):
        return getattr(self._conn, nombre)


async def test_si_el_job_se_corta_a_la_mitad_volver_a_correrlo_deja_todo_vencido_y_con_un_solo_aviso_por_turno(
    conectar_como, db_superuser, mundo
):
    negocios = [await mundo.tenant() for _ in range(3)]
    turnos = {}
    for t in negocios:
        cliente = await mundo.ficha(t, [("telegram", f"tg-{uuid.uuid4().hex[:8]}", True)])
        turnos[t["tenant"]] = [(await mundo.pendiente_vencido(t, cliente))[0] for _ in range(2)]

    conn = await conectar_como("scheduler_job")
    cortada = ConexionQueSeCorta(conn, negocios[1]["tenant"])
    with pytest.raises(ProcesoCortado):
        await ejecutar(PoolDeUnaConexion(cortada), reportar=Reportes())
    assert {await _estado(db_superuser, b) for b in turnos[negocios[1]["tenant"]]} == {"pending"}
    for lista in turnos.values():  # negocio por negocio: cada uno quedó vencido entero o sin tocar, nunca a medias
        assert len({await _estado(db_superuser, b) for b in lista}) == 1

    reanudada = await _correr(conectar_como)
    assert reanudada.exit_code == 0
    for t, lista in turnos.items():
        for turno in lista:
            assert await _estado(db_superuser, turno) == "cancelled"
        filas = await _filas(db_superuser, t, PLANTILLA_VENCIMIENTO)
        assert len(filas) == len(lista)  # ni aviso perdido ni aviso duplicado
        assert len({str(f["params"]) for f in filas}) == len(lista)

    repetida = await _correr(conectar_como)
    assert (repetida.vencidos, repetida.cambios_vencidos, repetida.avisos_encolados) == (0, 0, 0)


async def test_con_otra_instancia_corriendo_la_segunda_sale_limpia_sin_vencer_nada_y_despues_corre(
    conectar_como, db_superuser, mundo
):
    t = await mundo.tenant()
    turno, _ = await mundo.pendiente_vencido(t, await mundo.ficha(t))
    en_curso = await conectar_como("scheduler_job")  # la primera instancia, a mitad de su corrida
    async with en_curso.transaction():
        assert await en_curso.fetchval(
            "select pg_try_advisory_xact_lock(hashtextextended($1, 0))", clave_candado("vencimiento")
        )
        reportes = Reportes()
        omitida = await ejecutar_unico(await _pool_de_dos(conectar_como), reportar=reportes)
        assert (omitida.omitida, omitida.exit_code, omitida.vencidos, reportes.items) == (True, 0, 0, [])
        assert await _estado(db_superuser, turno) == "pending"

    reportes = Reportes()
    despues = await ejecutar_unico(await _pool_de_dos(conectar_como), reportar=reportes)
    assert (despues.omitida, despues.exit_code, reportes.items) == (False, 0, [])
    assert despues.vencidos >= 1 and await _estado(db_superuser, turno) == "cancelled"
