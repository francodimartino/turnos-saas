"""Agenda, lista de espera, seguimiento de turnos y notas contra Postgres real con el rol `dashboard_service`.

El escenario (negocios A y B con su staff) es el de los tests de clientes. Datos ficticios.
"""

import json
import uuid
from datetime import datetime, time, timedelta

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from turnos_negocio import ZONA_HORARIA  # noqa: E402

from dashboard_backend.tests.soporte import http  # noqa: E402
from dashboard_backend.tests.soporte_clientes import app_clientes  # noqa: E402
from dashboard_backend.tests.test_clientes_integracion import (  # noqa: E402, F401
    _h,
    _PoolDeUnaConexion,
    dashboard,
    escenario,
)

NOTA = "Prefiere hablar por la tarde"


def _a(dia, hora, minuto=0):
    return datetime.combine(dia, time(hora, minuto), tzinfo=ZONA_HORARIA)


@pytest.fixture
async def agenda(db_superuser, escenario):  # noqa: F811
    """En A: un profesional de 9 a 12 y de 14 a 18, un turno a las 20, un bloqueo, un pedido en espera, un recordatorio
    enviado y la confirmación del cliente."""
    dia = datetime.now(ZONA_HORARIA).date() + timedelta(days=10)
    tenant = escenario["a"]
    ids = {n: uuid.uuid4() for n in ("profesional", "servicio", "ficha", "turno", "pedido")}
    await db_superuser.execute(
        "insert into public.professionals (id, tenant_id, name) values ($1, $2, 'Ana')", ids["profesional"], tenant
    )
    await db_superuser.execute(
        "insert into public.services (id, tenant_id, name, duration_minutes, price) values ($1, $2, 'Corte', 30, 10)",
        ids["servicio"],
        tenant,
    )
    await db_superuser.execute(
        "insert into public.professional_services (tenant_id, professional_id, service_id) values ($1, $2, $3)",
        tenant,
        ids["profesional"],
        ids["servicio"],
    )
    for desde, hasta in ((9, 12), (14, 18)):
        await db_superuser.execute(
            "insert into public.availability_rules (tenant_id, professional_id, day_of_week, start_time, end_time) "
            "values ($1, $2, $3, $4, $5)",
            tenant,
            ids["profesional"],
            (dia.weekday() + 1) % 7,
            time(desde),
            time(hasta),
        )
    await db_superuser.execute(
        "insert into public.availability_blocks (tenant_id, professional_id, time_range) "
        "values ($1, $2, tstzrange($3, $4))",
        tenant,
        ids["profesional"],
        _a(dia, 17),
        _a(dia + timedelta(days=1), 10),
    )
    await db_superuser.execute(
        "insert into public.end_customers (id, tenant_id, name, phone) values ($1, $2, 'Persona', '+5491155500177')",
        ids["ficha"],
        tenant,
    )
    await db_superuser.execute(
        "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status) "
        "values ($1, $2, $3, $4, $5, tstzrange($6, $7), 'confirmed')",
        ids["turno"],
        tenant,
        ids["ficha"],
        ids["servicio"],
        ids["profesional"],
        _a(dia, 20),
        _a(dia, 20, 30),
    )
    await db_superuser.execute(
        "insert into public.lista_espera (id, end_customer_id, service_id, dia, franja) "
        "values ($1, $2, $3, $4, 'manana')",
        ids["pedido"],
        ids["ficha"],
        ids["servicio"],
        dia,
    )
    async with db_superuser.transaction():
        await db_superuser.execute("select set_config('app.current_tenant_id', $1, true)", str(tenant))
        await db_superuser.execute("select set_config('app.current_actor_id', $1, true)", str(escenario["owner"]))
        await db_superuser.execute(
            "insert into public.envios_manuales (end_customer_id, tipo, booking_id) values ($1, 'recordatorio', $2)",
            ids["ficha"],
            ids["turno"],
        )
    await db_superuser.execute("insert into public.confirmaciones_turno (booking_id) values ($1)", ids["turno"])
    try:
        yield {**ids, "dia": dia}
    finally:
        for tabla in (
            "envios_manuales",
            "confirmaciones_turno",
            "lista_espera",
            "availability_blocks",
            "availability_rules",
            "professional_services",
        ):
            await db_superuser.execute(f"delete from public.{tabla} where tenant_id = $1", tenant)  # noqa: S608


@pytest.fixture
def app(dashboard):  # noqa: F811
    return app_clientes(pool=_PoolDeUnaConexion(dashboard))[0]


async def test_la_agenda_sale_de_la_base_y_otro_negocio_no_ve_nada(app, escenario, agenda):  # noqa: F811
    params = {"dia": agenda["dia"].isoformat()}
    dia = agenda["dia"]

    cuerpo = (await http(app).get("/agenda", params=params, headers=_h(escenario, "lectura", escribe=False))).json()

    assert (cuerpo["apertura"], cuerpo["cierre"]) == (_a(dia, 9).isoformat(), _a(dia, 20, 30).isoformat())
    (profesional,) = cuerpo["profesionales"]
    assert [(x["start_at"], x["end_at"]) for x in profesional["libres"]] == [
        (_a(dia, 9).isoformat(), _a(dia, 12).isoformat()),
        (_a(dia, 14).isoformat(), _a(dia, 17).isoformat()),
    ]
    assert [(x["ofrecible"], x["personas_en_espera"]) for x in profesional["libres"]] == [(True, 1), (False, 0)]

    ajena = (await http(app).get("/agenda", params=params, headers=_h(escenario, "b_owner", "b", escribe=False))).json()
    assert ajena["profesionales"] == [] and ajena["apertura"] is None and ajena["sin_horarios"] is True


async def test_listar_y_dar_de_baja_un_pedido_con_su_aislamiento(app, db_superuser, escenario, agenda):  # noqa: F811
    params = {"dia": agenda["dia"].isoformat()}
    lectura = _h(escenario, "lectura", escribe=False)
    (pedido,) = (await http(app).get("/lista-espera", params=params, headers=lectura)).json()["pedidos"]
    assert (pedido["id"], pedido["customer_phone"], pedido["franja"]) == (
        str(agenda["pedido"]),
        "+5491155500177",
        "manana",
    )
    ajeno = _h(escenario, "b_owner", "b")
    assert (await http(app).get("/lista-espera", params=params, headers=ajeno)).json()["pedidos"] == []

    de_otro = await http(app).delete(f"/lista-espera/{agenda['pedido']}", headers=ajeno)
    inexistente = await http(app).delete(f"/lista-espera/{uuid.uuid4()}", headers=ajeno)
    assert de_otro.status_code == inexistente.status_code == 404
    assert de_otro.json() == inexistente.json()
    sin_permiso = await http(app).delete(f"/lista-espera/{agenda['pedido']}", headers=_h(escenario, "lectura"))
    assert sin_permiso.status_code == 403

    baja = await http(app).delete(f"/lista-espera/{agenda['pedido']}", headers=_h(escenario, "viejo"))
    assert baja.status_code == 204, baja.text
    estado = await db_superuser.fetchval("select estado from public.lista_espera where id = $1", agenda["pedido"])
    assert estado == "cancelado"
    auditoria = await db_superuser.fetchrow(
        "select tenant_id, entity from public.audit_log where action = 'waitlist_entry_cancelled' and entity_id = $1",
        agenda["pedido"],
    )
    assert (auditoria["tenant_id"], auditoria["entity"]) == (escenario["a"], "lista_espera")


async def test_seguimiento_y_notas_de_un_turno(app, db_superuser, escenario, agenda):  # noqa: F811
    r = await http(app).patch(f"/clientes/{agenda['ficha']}", json={"notas": NOTA}, headers=_h(escenario, "completo"))
    assert r.status_code == 200, r.text
    assert await db_superuser.fetchval("select notas from public.end_customers where id = $1", agenda["ficha"]) == NOTA
    metadata = await db_superuser.fetchval(
        "select metadata from public.audit_log where action = 'customer_updated' and entity_id = $1", agenda["ficha"]
    )
    assert json.loads(metadata)["campos"] == ["notas"] and NOTA not in metadata

    lectura = _h(escenario, "lectura", escribe=False)
    detalle = (await http(app).get(f"/turnos/{agenda['turno']}", headers=lectura)).json()
    assert (detalle["notas"], detalle["recordatorio_enviado"], detalle["cliente_confirmo"]) == (NOTA, True, True)
    rango = {"desde": _a(agenda["dia"], 0).isoformat(), "hasta": _a(agenda["dia"], 23).isoformat()}
    (turno,) = (await http(app).get("/turnos", params=rango, headers=lectura)).json()["turnos"]
    assert (turno["recordatorio_enviado"], turno["cliente_confirmo"]) == (True, True) and "notas" not in turno

    ajeno = _h(escenario, "b_owner", "b")
    for ruta in (f"/turnos/{agenda['turno']}", f"/clientes/{agenda['ficha']}"):
        r = await http(app).get(ruta, headers=ajeno)
        assert r.status_code == 404 and NOTA not in r.text
    r = await http(app).patch(f"/clientes/{agenda['ficha']}", json={"notas": "otra"}, headers=ajeno)
    assert r.status_code == 404
