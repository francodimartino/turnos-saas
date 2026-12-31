"""La pantalla Hoy contra Postgres real.

Cada condición de sus consultas se corre como superusuario de test, que no está sujeto a RLS: el filtro por negocio de
la consulta tiene que alcanzar por sí solo y quitar cualquier condición cambia algún resultado. Las filas cruzadas
entre negocios se siembran con los disparadores apagados. El endpoint, aparte, corre con el rol `dashboard_service`.
El escenario (negocios A y B con su staff) es el de los tests de clientes. Datos ficticios.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from turnos_negocio import ZONA_HORARIA  # noqa: E402

from dashboard_backend import hoy  # noqa: E402
from dashboard_backend.tests.soporte import http  # noqa: E402
from dashboard_backend.tests.soporte_clientes import app_clientes  # noqa: E402
from dashboard_backend.tests.test_clientes_integracion import (  # noqa: E402, F401
    _h,
    _PoolDeUnaConexion,
    dashboard,
    escenario,
)
from dashboard_backend.tests.test_consultas_del_panel_integracion import TABLAS, Siembra, _a  # noqa: E402

UTC = timezone.utc  # noqa: UP017 (también corre con Python 3.10)


def _codigos():
    letras = "ABCDEFGHJKMNPQRSTUVWXYZ"
    return (f"H{a}{b}{c}" for a in letras for b in letras for c in letras)


@pytest.fixture
async def base(db_superuser, escenario):  # noqa: F811
    """El "ahora" de las consultas es el mediodía de dentro de diez días."""
    a, b = escenario["a"], escenario["b"]
    db = db_superuser
    dia = datetime.now(ZONA_HORARIA).date() + timedelta(days=10)
    ayer, manana = dia - timedelta(days=1), dia + timedelta(days=1)
    ahora = _a(dia, 12)
    s = Siembra(db, dia, datetime.now(ZONA_HORARIA).date())
    codigos = _codigos()

    async def turno(nombre, tenant, inicio, estado="confirmed", ficha="f1", servicio="corto", prof="ana", vence=None):
        await db.execute(
            "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
            "status, pending_expires_at, codigo) values ($1, $2, $3, $4, $5, tstzrange($6, $7), $8, $9, $10)",
            s.id(nombre),
            tenant,
            s.id(ficha),
            s.id(servicio),
            s.id(prof),
            inicio,
            inicio + timedelta(minutes=30),
            estado,
            vence,
            next(codigos),
        )

    async def cambio(nombre, inicio, vence):
        await db.execute(
            "update public.bookings set starts_at_propuesto = $2, ends_at_propuesto = $3, "
            "cambio_pendiente_expira_at = $4 where id = $1",
            s.id(nombre),
            inicio,
            inicio + timedelta(minutes=30),
            vence,
        )

    async def envio(tenant, ficha, tipo, turno_=None, aviso=None, cuando=None):
        await db.execute(
            "insert into public.envios_manuales (tenant_id, end_customer_id, tipo, booking_id, aviso_hueco_id, "
            "confirmado_por, confirmado_at) values ($1, $2, $3, $4, $5, $6, $7)",
            tenant,
            s.id(ficha),
            tipo,
            None if turno_ is None else s.id(turno_),
            None if aviso is None else s.id(aviso),
            uuid.uuid4(),
            cuando or _a(ayer, 9),
        )

    async def aviso(nombre, tenant, pedido, prof, inicio):
        await db.execute(
            "insert into public.avisos_hueco (id, tenant_id, lista_espera_id, professional_id, time_range, "
            "token_hash, created_at, vence_at) values ($1, $2, $3, $4, tstzrange($5, $6), $7, $8, $5)",
            s.id(nombre),
            tenant,
            s.id(pedido),
            s.id(prof),
            inicio,
            inicio + timedelta(minutes=45),
            uuid.uuid4().hex + uuid.uuid4().hex,
            _a(ayer, 8),
        )

    async with db.transaction():
        await db.execute("set local session_replication_role = replica")
        await s.profesional("ana", a)
        await s.profesional("bea", a)
        await s.profesional("de_b", b)
        await s.servicio("corto", a)
        await s.servicio("servicio_de_b", b)
        for ficha in ("f1", "f2", "f3", "f4", "frecuente", "cancelona", "pocas"):
            await s.ficha(ficha, a)
        await s.ficha("anonimizada", a, borrada=True)
        await s.ficha("ficha_de_b", b)

        vigente, vencido = _a(dia, 13), _a(dia, 11)
        await turno("de_hoy", a, _a(dia, 15))
        await turno("temprano", a, _a(dia, 9), "completed")
        await turno("pendiente", a, _a(dia, 16), "pending", vence=vigente)
        await turno("pendiente_vencido", a, _a(dia, 17), "pending", vence=vencido)
        await turno("cancelado", a, _a(dia, 18), "cancelled")
        await turno("de_ayer", a, _a(ayer, 10))
        await turno("de_manana", a, _a(manana, 10))
        await turno("pide_pasar_a_hoy", a, _a(manana, 11))
        await turno("pide_pasar_vencido", a, _a(manana, 12))
        await turno("cambio_empezado", a, _a(ayer, 11))
        await turno("de_b", b, _a(dia, 10), ficha="ficha_de_b", servicio="servicio_de_b", prof="de_b")
        await turno("pendiente_de_b", b, _a(dia, 11), "pending", "ficha_de_b", "servicio_de_b", "de_b", _a(dia, 12, 30))
        await turno("con_ficha_ajena", a, _a(dia, 19), ficha="ficha_de_b")
        await turno("con_servicio_ajeno", a, _a(dia, 20), servicio="servicio_de_b")
        await turno("con_profesional_ajeno", a, _a(dia, 21), prof="de_b")
        # Con estos, la ficha de B junta tres turnos cargados en el negocio A: no alcanza con contar turnos.
        for i in range(2):
            await turno(f"viejo_ajeno_{i}", a, _a(dia - timedelta(days=20 - i), 10), "completed", "ficha_de_b")

        await cambio("pide_pasar_a_hoy", _a(dia, 14), _a(dia, 23))
        await cambio("pide_pasar_vencido", _a(dia, 14), vencido)
        await cambio("cambio_empezado", _a(manana, 15), _a(dia, 23))

        await envio(a, "f1", "recordatorio", "de_hoy", cuando=_a(ayer, 18))
        await envio(a, "f1", "recordatorio", "de_hoy", cuando=_a(dia, 8))
        await envio(a, "f1", "cambio", "de_hoy", cuando=_a(dia, 9))
        await envio(b, "f1", "recordatorio", "de_hoy", cuando=_a(dia, 10))
        await envio(a, "f1", "recordatorio", "de_manana")
        for tenant, nombre in ((a, "temprano"), (b, "de_hoy")):
            await db.execute(
                "insert into public.confirmaciones_turno (booking_id, tenant_id) values ($1, $2)",
                s.id(nombre),
                tenant,
            )

        # Avisos del hueco de Ana, de 10:00 a 11:00.
        for ficha in ("f1", "f2", "f3", "f4"):
            await s.pedido(f"pedido_{ficha}", a, ficha, "corto")
        await s.pedido("pedido_de_b", b, "f4", "servicio_de_b")
        await aviso("aviso_f1", a, "pedido_f1", "ana", _a(dia, 10))
        await aviso("aviso_otro_profesional", a, "pedido_f2", "bea", _a(dia, 10))
        await aviso("aviso_otro_horario", a, "pedido_f3", "ana", _a(dia, 15))
        await aviso("aviso_de_b", b, "pedido_de_b", "ana", _a(dia, 10))
        await envio(a, "f1", "aviso_hueco", aviso="aviso_f1", cuando=_a(dia, 8))
        await envio(a, "f2", "aviso_hueco", aviso="aviso_otro_profesional")
        await envio(a, "f3", "aviso_hueco", aviso="aviso_otro_horario")
        await envio(a, "f4", "aviso_hueco", aviso="aviso_de_b")
        await envio(b, "f2", "aviso_hueco", aviso="aviso_f1")

        # Para recuperar: "frecuente" tiene tres turnos; "cancelona", dos y uno cancelado; "pocas", dos y uno de otro
        # negocio.
        for i, (ficha, estado) in enumerate(
            (
                ("frecuente", "completed"),
                ("frecuente", "completed"),
                ("frecuente", "confirmed"),
                ("cancelona", "completed"),
                ("cancelona", "completed"),
                ("cancelona", "cancelled"),
                ("pocas", "completed"),
                ("pocas", "completed"),
            )
        ):
            await turno(f"viejo_{i}", a, _a(dia - timedelta(days=60 - i), 10), estado, ficha)
        await turno("viejo_de_b", b, _a(dia - timedelta(days=50), 10), "completed", "pocas", "servicio_de_b", "de_b")
        for i in range(3):
            await turno(f"anonima_{i}", a, _a(dia - timedelta(days=40 - i), 10), "completed", "anonimizada")
            await turno(
                f"ajena_{i}",
                b,
                _a(dia - timedelta(days=30 - i), 10),
                "completed",
                "ficha_de_b",
                "servicio_de_b",
                "de_b",
            )
        await envio(a, "frecuente", "recuperacion", cuando=_a(ayer, 17))
        await envio(a, "frecuente", "recordatorio", "viejo_2", cuando=_a(dia, 8))
        await envio(b, "frecuente", "recuperacion", cuando=_a(dia, 9))
        await envio(a, "f2", "recuperacion", cuando=_a(dia, 10))
    try:
        yield s, ahora
    finally:
        async with db.transaction():
            await db.execute("set local session_replication_role = replica")
            for tabla in ("avisos_hueco", *TABLAS):
                await db.execute(f"delete from public.{tabla} where tenant_id = any($1::uuid[])", [a, b])  # noqa: S608


async def test_los_turnos_de_hoy_y_su_seguimiento(db_superuser, escenario, base):  # noqa: F811
    s, ahora = base
    inicio, fin = _a(s.dia, 0), _a(s.dia + timedelta(days=1), 0)

    filas = await db_superuser.fetch(hoy.SQL_TURNOS_DE_HOY, escenario["a"], inicio, fin, ahora)

    # En orden de horario original: el que pide pasar a hoy es de mañana.
    assert [f["id"] for f in filas] == [s.id(n) for n in ("temprano", "de_hoy", "pendiente", "pide_pasar_a_hoy")]
    por_id = {f["id"]: f for f in filas}
    de_hoy = por_id[s.id("de_hoy")]
    assert (de_hoy["recordatorios"], de_hoy["ultimo_recordatorio_at"], de_hoy["cliente_confirmo"]) == (
        2,
        _a(s.dia, 8),
        False,
    )
    assert (por_id[s.id("temprano")]["recordatorios"], por_id[s.id("temprano")]["cliente_confirmo"]) == (0, True)
    assert por_id[s.id("pide_pasar_a_hoy")]["propuesto_inicio"] == _a(s.dia, 14)
    assert de_hoy["propuesto_inicio"] is None

    # Con el cambio ya vencido, el propio turno de mañana no propone nada.
    manana = await db_superuser.fetch(hoy.SQL_TURNOS_DE_HOY, escenario["a"], fin, fin + timedelta(days=1), ahora)
    vencido = next(f for f in manana if f["id"] == s.id("pide_pasar_vencido"))
    assert (vencido["propuesto_inicio"], vencido["propuesto_fin"]) == (None, None)


async def test_lo_que_espera_respuesta_del_negocio(db_superuser, escenario, base):  # noqa: F811
    s, ahora = base

    fila = await db_superuser.fetchrow(hoy.SQL_POR_APROBAR, escenario["a"], ahora)

    # "pendiente" y "pide_pasar_a_hoy": ni el vencido, ni el cambio vencido o de un turno que ya empezó, ni B.
    assert (fila["turnos_nuevos"], fila["cambios"], fila["vence_at"]) == (1, 1, _a(s.dia, 13))


async def test_quienes_ya_recibieron_el_aviso_del_hueco(db_superuser, escenario, base):  # noqa: F811
    s, _ = base
    fichas = [s.id(n) for n in ("f1", "f2", "f3", "f4", "anonimizada", "ficha_de_b")]

    filas = await db_superuser.fetch(
        hoy.SQL_PERSONAS_DEL_HUECO, escenario["a"], fichas, s.id("ana"), _a(s.dia, 10), _a(s.dia, 11)
    )

    assert {f["end_customer_id"]: f["enviado_at"] for f in filas} == {
        s.id("f1"): _a(s.dia, 8),
        s.id("f2"): None,
        s.id("f3"): None,
        s.id("f4"): None,
    }
    solo_una = await db_superuser.fetch(
        hoy.SQL_PERSONAS_DEL_HUECO, escenario["a"], [s.id("f2")], s.id("ana"), _a(s.dia, 10), _a(s.dia, 11)
    )
    assert [f["end_customer_id"] for f in solo_una] == [s.id("f2")]


async def test_los_candidatos_a_recuperar(db_superuser, escenario, base):  # noqa: F811
    s, _ = base

    filas = await db_superuser.fetch(hoy.SQL_CANDIDATOS_A_RECUPERAR, escenario["a"], 3)

    # f1 tiene turnos de sobra para el filtro (la regla la aplica después `turnos_dominio.visitas`).
    assert {f["id"]: f["enviado_at"] for f in filas} == {
        s.id("f1"): None,
        s.id("frecuente"): _a(s.dia - timedelta(days=1), 17),
    }


@pytest.fixture
def app(dashboard):  # noqa: F811
    return app_clientes(pool=_PoolDeUnaConexion(dashboard))[0]


async def test_hoy_sale_de_la_base_con_el_rol_del_panel_y_cada_negocio_ve_lo_suyo(
    app,
    db_superuser,
    escenario,  # noqa: F811
    base,
):
    s, _ = base
    # A atiende los siete días, así hoy tiene horario corra cuando corra; B no tiene ningún horario cargado.
    async with db_superuser.transaction():
        await db_superuser.execute("set local session_replication_role = replica")
        await db_superuser.execute(
            "insert into public.availability_rules (tenant_id, professional_id, day_of_week, start_time, end_time) "
            "select $1, $2, d, '09:00', '18:00' from generate_series(0, 6) as d",
            escenario["a"],
            s.id("ana"),
        )

    lectura = await http(app).get("/hoy", headers=_h(escenario, "lectura", escribe=False))
    ajeno = await http(app).get("/hoy", headers=_h(escenario, "b_owner", "b", escribe=False))
    sin_permiso = await http(app).get("/hoy", headers=_h(escenario, "sin", escribe=False))

    assert lectura.status_code == 200, lectura.text
    assert ajeno.status_code == 200, ajeno.text
    assert sin_permiso.status_code == 403
    # La siembra no tiene turnos en la fecha de hoy: con horario es un día sin turnos y sin horario, uno cerrado. Por
    # aprobar, cada uno ve solo lo suyo.
    for respuesta, turnos_nuevos, cerrado, situacion in (
        (lectura, 2, False, "sin_turnos"),
        (ajeno, 1, True, "cerrado"),
    ):
        cuerpo = respuesta.json()
        aprobar = next(t for t in cuerpo["tareas"] if t["tipo"] == "aprobar")
        assert aprobar["turnos_nuevos"] == turnos_nuevos
        assert (cuerpo["cerrado"], cuerpo["titular"]["situacion"], cuerpo["onda"]) == (cerrado, situacion, [])
    assert str(s.id("frecuente")) not in ajeno.text


async def test_sin_confirmar_no_incluye_a_los_que_ya_empezaron(db_superuser, escenario, base):  # noqa: F811
    s, ahora = base
    # "de_hoy" empieza a las 15 y ya tiene recordatorio; a "pendiente" no se le recuerda. Se le manda también a uno que
    # ya pasó (a las 9, sin su confirmación) y a uno en curso.
    async with db_superuser.transaction():
        await db_superuser.execute("set local session_replication_role = replica")
        await db_superuser.execute("delete from public.confirmaciones_turno where booking_id = $1", s.id("temprano"))
        await db_superuser.execute("update public.bookings set status = 'confirmed' where id = $1", s.id("temprano"))
        for nombre in ("temprano", "viejo_0"):
            await db_superuser.execute(
                "insert into public.envios_manuales (tenant_id, end_customer_id, tipo, booking_id, confirmado_por, "
                "confirmado_at) values ($1, $2, 'recordatorio', $3, $4, $5)",
                escenario["a"],
                s.id("f1"),
                s.id(nombre),
                uuid.uuid4(),
                ahora - timedelta(days=1),
            )
        # "viejo_0" pasa a ser un turno de hoy en curso: de 11:45 a 12:15.
        await db_superuser.execute(
            "update public.bookings set status = 'confirmed', end_customer_id = $2, "
            "time_range = tstzrange($3, $4) where id = $1",
            s.id("viejo_0"),
            s.id("f1"),
            ahora - timedelta(minutes=15),
            ahora + timedelta(minutes=15),
        )

    cuerpo = await hoy.ver_hoy(db_superuser, escenario["a"], ahora)

    tarea = next(t for t in cuerpo["tareas"] if t["tipo"] == "confirmar")
    assert [d["booking_id"] for d in tarea["destinatarios"]] == [s.id("de_hoy")]
    assert tarea["cantidad"] == 1
