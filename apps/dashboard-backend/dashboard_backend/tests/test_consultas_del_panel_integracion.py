"""Cada condición de los `where` y `join` de las consultas de agenda, lista de espera, seguimiento y notas.

Se corren como superusuario de test, que no está sujeto a RLS: así cada filtro por negocio de la consulta tiene que
alcanzar por sí solo, y quitar cualquier condición cambia algún resultado. Las filas cruzadas entre negocios (que las
claves foráneas no dejarían crear) se siembran con los disparadores apagados. Datos ficticios.
"""

import json
import uuid
from datetime import date, datetime, time, timedelta, timezone

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from turnos_negocio import ZONA_HORARIA  # noqa: E402

from dashboard_backend import agenda, clientes, lista_espera, turnos  # noqa: E402
from dashboard_backend.tests.test_clientes_integracion import escenario  # noqa: E402, F401

UTC = timezone.utc  # noqa: UP017 (también corre con Python 3.10)

TABLAS = (
    "envios_manuales",
    "confirmaciones_turno",
    "lista_espera",
    "bookings",
    "availability_rules",
    "professional_services",
    "professionals",
    "services",
    "end_customers",
)


def _a(dia: date, hora: int, minuto: int = 0) -> datetime:
    return datetime.combine(dia, time(hora, minuto), tzinfo=ZONA_HORARIA)


class Siembra:
    def __init__(self, db, dia: date, hoy: date):
        self.db = db
        self.dia = dia
        self.hoy = hoy
        self.ids: dict[str, uuid.UUID] = {}
        self._pedidos = 0
        self._turnos = 0

    def id(self, nombre: str) -> uuid.UUID:
        return self.ids.setdefault(nombre, uuid.uuid4())

    async def profesional(self, nombre, tenant, activo=True, reglas=()):
        await self.db.execute(
            "insert into public.professionals (id, tenant_id, name, is_active) values ($1, $2, $3, $4)",
            self.id(nombre),
            tenant,
            nombre,
            activo,
        )
        for desde, hasta in reglas:
            await self.db.execute(
                "insert into public.availability_rules (tenant_id, professional_id, day_of_week, start_time, end_time) "
                "values ($1, $2, $3, $4, $5)",
                tenant,
                self.id(nombre),
                (self.dia.weekday() + 1) % 7,
                time(desde),
                time(hasta),
            )

    async def servicio(self, nombre, tenant, minutos=30, activo=True):
        await self.db.execute(
            "insert into public.services (id, tenant_id, name, duration_minutes, price, is_active) "
            "values ($1, $2, $3, $4, 10, $5)",
            self.id(nombre),
            tenant,
            nombre,
            minutos,
            activo,
        )

    async def hace(self, tenant, profesional, servicio):
        await self.db.execute(
            "insert into public.professional_services (tenant_id, professional_id, service_id) values ($1, $2, $3)",
            tenant,
            self.id(profesional),
            self.id(servicio),
        )

    async def ficha(self, nombre, tenant, notas=None, borrada=False):
        await self.db.execute(
            "insert into public.end_customers (id, tenant_id, name, phone, notas, deleted_at) "
            "values ($1, $2, $3, $4, $5, $6)",
            self.id(nombre),
            tenant,
            nombre,
            f"+54911555{len(self.ids):05d}",
            notas,
            datetime.now(UTC) if borrada else None,
        )

    async def turno(self, nombre, tenant, profesional, inicio, estado="confirmed", vence=None):
        self._turnos += 1
        await self.db.execute(
            "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
            "status, pending_expires_at, codigo) "
            "values ($1, $2, $3, $4, $5, tstzrange($6, $7), $8, $9, $10)",
            self.id(nombre),
            tenant,
            self.id("f1"),
            self.id("corto"),
            self.id(profesional),
            inicio,
            inicio + timedelta(minutes=30),
            estado,
            vence,
            f"AAA{'ABCDEFGHJKMNPQRSTUVWXYZ'[self._turnos]}",
        )

    async def pedido(self, nombre, tenant, ficha, servicio, profesional=None, dia=None, estado="activo"):
        self._pedidos += 1
        await self.db.execute(
            "insert into public.lista_espera (id, tenant_id, end_customer_id, service_id, professional_id, dia, "
            "franja, hora_desde, hora_hasta, estado, created_at) "
            "values ($1, $2, $3, $4, $5, $6, 'cualquiera', '00:00', '23:59:59', $7, $8)",
            self.id(nombre),
            tenant,
            self.id(ficha),
            self.id(servicio),
            None if profesional is None else self.id(profesional),
            dia or self.dia,
            estado,
            datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=self._pedidos),
        )


@pytest.fixture
async def base(db_superuser, escenario):  # noqa: F811
    a, b = escenario["a"], escenario["b"]
    db = db_superuser
    hoy = datetime.now(ZONA_HORARIA).date()
    dia = hoy + timedelta(days=10)
    s = Siembra(db, dia, hoy)
    async with db.transaction():
        await db.execute("set local session_replication_role = replica")
        for tenant, minima, maxima in ((a, 30, 40), (b, 600, 5)):
            await db.execute(
                "update public.tenants set settings = $2::jsonb where id = $1",
                tenant,
                json.dumps({"booking_min_notice_minutes": minima, "booking_max_advance_days": maxima}),
            )

        await s.profesional("ana", a, reglas=((9, 12), (14, 18)))
        await s.profesional("bea", a)
        await s.profesional("zoe", a, activo=False, reglas=((6, 8), (22, 23)))
        await s.profesional("de_b", b, reglas=((6, 7),))

        await s.servicio("corto", a)
        await s.servicio("largo", a, minutos=120)
        await s.servicio("apagado", a, activo=False)
        await s.servicio("servicio_de_b", b)
        for servicio in ("corto", "largo", "apagado"):
            await s.hace(a, "ana", servicio)
        await s.hace(a, "bea", "largo")
        await s.hace(b, "bea", "corto")  # fila de otro negocio sobre un par del negocio A

        await s.ficha("f1", a, notas="nota de A")
        await s.ficha("f2", a, notas="otra nota de A")
        await s.ficha("f3", a)
        await s.ficha("f4", a)
        await s.ficha("anonimizada", a, borrada=True)
        await s.ficha("ficha_de_b", b)

        await s.turno("confirmado", a, "ana", _a(dia, 10))
        vigente = datetime.now(UTC) + timedelta(days=1)
        vencido = datetime.now(UTC) - timedelta(days=1)
        await s.turno("pendiente", a, "ana", _a(dia, 20), "pending", vigente)
        await s.turno("cancelado", a, "ana", _a(dia, 22), "cancelled")
        await s.turno("vencido", a, "ana", _a(dia, 7), "pending", vencido)
        await s.turno("de_ayer", a, "ana", _a(dia - timedelta(days=1), 10))
        await s.turno("de_manana", a, "ana", _a(dia + timedelta(days=1), 10))
        await s.turno("turno_de_b", b, "de_b", _a(dia, 5))

        await s.pedido("vale", a, "f1", "corto")
        await s.pedido("vale_largo", a, "f2", "largo", "ana")
        await s.pedido("cancelado", a, "f3", "corto", estado="cancelado")
        await s.pedido("cumplido", a, "f4", "corto", estado="cumplido")
        await s.pedido("otro_dia", a, "f1", "corto", dia=dia + timedelta(days=1))
        await s.pedido("pasado", a, "f1", "corto", dia=hoy - timedelta(days=1))
        await s.pedido("servicio_apagado", a, "f1", "apagado")
        await s.pedido("ficha_anonimizada", a, "anonimizada", "corto")
        await s.pedido("ficha_ajena", a, "ficha_de_b", "corto")
        await s.pedido("servicio_ajeno", a, "f3", "servicio_de_b")
        await s.pedido("profesional_ajeno", a, "f3", "corto", "de_b")
        await s.pedido("de_otro_negocio", b, "f2", "corto")

        for tenant, turno, tipo in (
            (a, "confirmado", "recordatorio"),
            (a, "pendiente", "cambio"),
            (b, "pendiente", "recordatorio"),
        ):
            await db.execute(
                "insert into public.envios_manuales (tenant_id, end_customer_id, tipo, booking_id, confirmado_por) "
                "values ($1, $2, $3, $4, $5)",
                tenant,
                s.id("f1"),
                tipo,
                s.id(turno),
                uuid.uuid4(),
            )
        for tenant, turno in ((a, "confirmado"), (b, "pendiente")):
            await db.execute(
                "insert into public.confirmaciones_turno (booking_id, tenant_id) values ($1, $2)", s.id(turno), tenant
            )
    try:
        yield s
    finally:
        async with db.transaction():
            await db.execute("set local session_replication_role = replica")
            for tabla in TABLAS:
                await db.execute(f"delete from public.{tabla} where tenant_id = any($1::uuid[])", [a, b])  # noqa: S608


async def test_estas_pruebas_ven_las_filas_de_todos_los_negocios(db_superuser, escenario, base):  # noqa: F811
    negocios = await db_superuser.fetch(
        "select distinct tenant_id from public.bookings where tenant_id = any($1::uuid[])",
        [escenario["a"], escenario["b"]],
    )

    assert len(negocios) == 2


async def test_la_agenda_toma_solo_profesionales_activos_y_turnos_que_ocupan(db_superuser, escenario, base):  # noqa: F811
    a, dia = escenario["a"], base.dia

    profesionales = await db_superuser.fetch(agenda.SQL_PROFESIONALES, a)
    assert [p["id"] for p in profesionales] == [base.id("ana"), base.id("bea")]

    filas = await db_superuser.fetch(agenda.SQL_TURNOS_DEL_DIA, a, _a(dia, 0), _a(dia + timedelta(days=1), 0))
    assert sorted(f["inicio"] for f in filas) == [_a(dia, 10), _a(dia, 20)]

    vista = await agenda.ver_agenda(db_superuser, a, dia, datetime.now(ZONA_HORARIA))

    assert (vista["apertura"], vista["cierre"]) == (_a(dia, 9), _a(dia, 20, 30))
    assert [p["professional_id"] for p in vista["profesionales"]] == [base.id("ana"), base.id("bea")]
    ana = vista["profesionales"][0]
    assert [(x["start_at"], x["ofrecible"], x["personas_en_espera"]) for x in ana["libres"]] == [
        (_a(dia, 9), True, 1),
        (_a(dia, 10, 30), True, 1),
        (_a(dia, 14), True, 2),
    ]


async def test_los_pedidos_que_cuentan_en_la_agenda(db_superuser, escenario, base):  # noqa: F811
    filas = await db_superuser.fetch(agenda.SQL_PEDIDOS_DEL_DIA, escenario["a"], base.dia)

    assert [f["id"] for f in filas] == [base.id(n) for n in ("vale", "vale_largo", "profesional_ajeno")]
    assert [f["duration_minutes"] for f in filas] == [30, 120, 30]
    assert [sorted(f["profesionales"]) for f in filas] == [
        [base.id("ana")],
        sorted([base.id("ana"), base.id("bea")]),
        [base.id("ana")],
    ]


async def test_los_ajustes_de_la_agenda_son_los_del_negocio(db_superuser, escenario, base):  # noqa: F811
    filas = await db_superuser.fetch(agenda.SQL_AJUSTES, escenario["a"])

    assert [(f["anticipacion"], f["maxima"]) for f in filas] == [("30", "40")]


async def test_listar_la_lista_de_espera_filtra_por_negocio_estado_dia_y_ficha(db_superuser, escenario, base):  # noqa: F811
    a, hoy = escenario["a"], base.hoy

    del_dia = await lista_espera.listar(db_superuser, a, base.dia, hoy, 50, 0)

    esperados = ("vale", "vale_largo", "servicio_apagado", "profesional_ajeno")
    assert [p["id"] for p in del_dia] == [base.id(n) for n in esperados]
    assert [(p["customer_name"], p["service_name"], p["professional_name"]) for p in del_dia] == [
        ("f1", "corto", None),
        ("f2", "largo", "ana"),
        ("f1", "apagado", None),
        ("f3", "corto", None),
    ]

    desde_hoy = await lista_espera.listar(db_superuser, a, None, hoy, 50, 0)

    esperados = ("vale", "vale_largo", "servicio_apagado", "profesional_ajeno", "otro_dia")
    assert [p["id"] for p in desde_hoy] == [base.id(n) for n in esperados]


async def test_dar_de_baja_solo_un_pedido_activo_del_negocio(db_superuser, escenario, base):  # noqa: F811
    a, b = escenario["a"], escenario["b"]
    estados = "select id, estado from public.lista_espera where tenant_id = any($1::uuid[]) order by id"
    antes = await db_superuser.fetch(estados, [a, b])

    for tenant, pedido in ((b, base.id("vale")), (b, base.id("cancelado")), (a, uuid.uuid4())):
        with pytest.raises(lista_espera.ErrorPedidoInexistente):
            await lista_espera.dar_de_baja(db_superuser, tenant, pedido)
    for nombre in ("cancelado", "cumplido"):
        with pytest.raises(lista_espera.ErrorPedidoCerrado):
            await lista_espera.dar_de_baja(db_superuser, a, base.id(nombre))

    assert await db_superuser.fetch(estados, [a, b]) == antes


async def test_el_seguimiento_de_un_turno_cuenta_solo_lo_suyo_y_de_su_negocio(db_superuser, escenario, base):  # noqa: F811
    pedidos = [base.id(n) for n in ("confirmado", "pendiente", "turno_de_b")]

    filas = await db_superuser.fetch(turnos.SQL_SEGUIMIENTO, escenario["a"], pedidos)

    assert sorted((f["id"], f["recordatorio_enviado"], f["cliente_confirmo"]) for f in filas) == sorted(
        [(base.id("confirmado"), True, True), (base.id("pendiente"), False, False)]
    )


async def test_las_notas_se_leen_y_se_escriben_solo_en_la_ficha_del_negocio(db_superuser, escenario, base):  # noqa: F811
    a, b, f1 = escenario["a"], escenario["b"], base.id("f1")
    for consulta in (turnos.SQL_NOTAS, clientes.SQL_DETALLE):
        assert [f["notas"] for f in await db_superuser.fetch(consulta, a, f1)] == ["nota de A"]
        assert await db_superuser.fetch(consulta, b, f1) == []

    async def escribir(tenant, ficha):
        sin_cambio = (False, None) * 4
        return await db_superuser.fetch(clientes.SQL_ACTUALIZAR, tenant, ficha, *sin_cambio, True, "editada")

    assert await escribir(b, f1) == []
    assert await escribir(a, base.id("anonimizada")) == []
    assert [f["id"] for f in await escribir(a, f1)] == [f1]
    notas = "select notas from public.end_customers where id = $1"
    assert await db_superuser.fetchval(notas, f1) == "editada"
    assert await db_superuser.fetchval(notas, base.id("f2")) == "otra nota de A"
