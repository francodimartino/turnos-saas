"""Pasar turnos contra Postgres real con el rol `dashboard_service`: la baja con su disparador de Calendar y después el
traspaso, dos pedidos a la vez y la repetición con la misma clave. Datos ficticios; Calendar y Telegram simulados.
"""

import asyncio
import json
import uuid
from datetime import datetime, time, timedelta, timezone  # noqa: UP017 (el entorno local puede ser 3.10)

import pytest
from turnos_negocio.calendario import id_evento_de_turno

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

from turnos_dominio import Ventana, calcular_huecos  # noqa: E402

from dashboard_backend.tests.soporte import http  # noqa: E402
from dashboard_backend.tests.soporte_turnos import app_con_pool  # noqa: E402
from dashboard_backend.tests.test_turnos_bloque_integracion import (  # noqa: E402, F401
    _h,
    _PoolDeUnaConexion,
    _PoolDeVarias,
    _turno,
    dashboard,
    escenario,
)

# Dentro de 30 días a las 13 UTC (10 de la mañana en el negocio).
INICIO = datetime.combine(
    datetime.now(timezone.utc).date() + timedelta(days=30),  # noqa: UP017
    time(13),
    tzinfo=timezone.utc,  # noqa: UP017
)


async def _persona(db, datos, nombre):
    """Otra persona del negocio que hace el servicio y atiende todos los días."""
    ident = uuid.uuid4()
    t = datos["tenant"]
    await db.execute("insert into public.professionals (id, tenant_id, name) values ($1, $2, $3)", ident, t, nombre)
    await db.execute(
        "insert into public.professional_services (tenant_id, professional_id, service_id, confirmation_mode) "
        "values ($1, $2, $3, 'approval')",
        t,
        ident,
        datos["servicio"],
    )
    await _atiende(db, datos, ident)
    return ident


async def _atiende(db, datos, profesional):
    for dia in range(7):
        await db.execute(
            "insert into public.availability_rules (tenant_id, professional_id, day_of_week, start_time, end_time) "
            "values ($1, $2, $3, '00:00', '23:59')",
            datos["tenant"],
            profesional,
            dia,
        )


@pytest.fixture
async def negocio(db_superuser, escenario):  # noqa: F811
    a = escenario["a"]
    await _atiende(db_superuser, a, a["profesional"])
    a["pedro"] = await _persona(db_superuser, a, "Pedro")
    secretos: list = []
    a["secretos"] = secretos
    try:
        yield a
    finally:
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.calendar_retiro_eventos where tenant_id = $1", a["tenant"])
            await db_superuser.execute("delete from public.calendar_retiros where tenant_id = $1", a["tenant"])
            await db_superuser.execute("delete from public.tenant_integrations where tenant_id = $1", a["tenant"])
            await db_superuser.execute("delete from public.availability_rules where tenant_id = $1", a["tenant"])
            await db_superuser.execute("delete from public.claves_idempotencia_panel where tenant_id = $1", a["tenant"])
            await db_superuser.execute("delete from public.enlaces_turno where tenant_id = $1", a["tenant"])
            await db_superuser.execute("delete from vault.secrets where id = any($1::uuid[])", secretos)


def _pedido(*pares):
    return {"asignaciones": [{"turno_id": str(t), "profesional_id": str(p)} for t, p in pares]}


def _ruta(profesional):
    return f"/profesionales/{profesional}/turnos-futuros/pasar"


async def _avisos(db, datos):
    return await db.fetchval(
        "select count(*) from public.notification_outbox where tenant_id = $1 and template = 'turno_reasignado'",
        datos["tenant"],
    )


async def test_la_baja_retira_del_google_anterior_y_al_pasar_se_crea_en_el_de_la_persona_nueva(
    dashboard,  # noqa: F811
    db_superuser,
    escenario,  # noqa: F811
    negocio,
):
    juanita, pedro = negocio["profesional"], negocio["pedro"]
    cuenta = await db_superuser.fetchval(
        "select id from public.tenant_users where tenant_id = $1 and auth_user_id = $2",
        negocio["tenant"],
        escenario["usuarios"]["sin"],
    )
    await db_superuser.execute("update public.professionals set tenant_user_id = $2 where id = $1", juanita, cuenta)
    secreto = await db_superuser.fetchval(
        "select vault.create_secret($1, $2)", json.dumps({"refresh_token": "r"}), f"it-reasig-{negocio['tenant']}"
    )
    negocio["secretos"].append(secreto)
    await db_superuser.execute(
        "insert into public.tenant_integrations (tenant_id, integration_type, professional_id, secret_id) "
        "values ($1, 'google_calendar', $2, $3)",
        negocio["tenant"],
        juanita,
        secreto,
    )
    turno = await _turno(db_superuser, negocio, INICIO)
    await db_superuser.execute(
        "update public.bookings set google_calendar_event_id = 'eventoanterior' where id = $1", turno
    )
    app, calendario, _ = app_con_pool(_PoolDeUnaConexion(dashboard))

    baja = await http(app).post(
        f"/staff/{cuenta}/desactivar", headers=_h(escenario, "owner"), json={"deja_de_atender": True}
    )

    assert baja.status_code == 200, baja.text
    assert not await db_superuser.fetchval("select is_active from public.professionals where id = $1", juanita)
    retiro = await db_superuser.fetch(
        "select e.event_id, r.professional_id from public.calendar_retiro_eventos e "
        "join public.calendar_retiros r on r.id = e.retiro_id where e.booking_id = $1",
        turno,
    )
    assert sorted((f["event_id"], f["professional_id"]) for f in retiro) == sorted(
        [("eventoanterior", juanita), (id_evento_de_turno(turno, "eventoanterior"), juanita)]
    )

    r = await http(app).post(_ruta(juanita), headers=_h(escenario, "owner"), json=_pedido((turno, pedro)))

    assert r.status_code == 200, r.text
    assert [p["turno_id"] for p in r.json()["pasados"]] == [str(turno)], r.text
    # al anterior no se le pide nada acá (lo hace el retiro); el evento se crea en el calendario de la persona nueva
    assert [(c.professional_id, c.google_calendar_event_id) for c in calendario.llamadas] == [(pedro, None)]
    fila = await db_superuser.fetchrow(
        "select professional_id, google_calendar_event_id from public.bookings where id = $1", turno
    )
    assert (fila["professional_id"], fila["google_calendar_event_id"]) == (pedro, "evt-nuevo")
    assert await _avisos(db_superuser, negocio) == 1
    # y queda encolada la sincronización de respaldo, con el id que el traspaso guardó en el turno y un minuto después
    encolada = await db_superuser.fetchrow(
        "select o.params ->> 'evento_id' as evento, b.calendar_id_traspaso as guardado, "
        "o.next_attempt_at > now() + interval '30 seconds' as despues "
        "from public.notification_outbox o join public.bookings b on b.id = $2 "
        "where o.tenant_id = $1 and o.template = 'sincronizacion_calendar' and o.params ->> 'profesional_id' = $3",
        negocio["tenant"],
        turno,
        str(pedro),
    )
    assert encolada is not None
    assert encolada["evento"] == encolada["guardado"] and len(encolada["evento"]) == 32
    assert encolada["despues"]


async def test_el_horario_que_le_queda_a_quien_sigue_activo_vuelve_a_estar_libre(
    dashboard,  # noqa: F811
    db_superuser,
    escenario,  # noqa: F811
    negocio,
):
    """Como al mover o cancelar: no se avisa solo a nadie de la lista de espera; el hueco se calcula de la agenda y ahí
    lo ven Hoy y la Agenda para ofrecerlo a mano."""
    turno = await _turno(db_superuser, negocio, INICIO)
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    horario = Ventana(INICIO, INICIO + timedelta(minutes=30))

    async def libres():
        return await calcular_huecos(db_superuser, negocio["profesional"], negocio["servicio"], horario)

    assert await libres() == []
    r = await http(app).post(
        _ruta(negocio["profesional"]), headers=_h(escenario, "owner"), json=_pedido((turno, negocio["pedro"]))
    )

    assert r.status_code == 200, r.text
    assert await libres() == [horario]
    assert (
        await db_superuser.fetchval("select count(*) from public.avisos_hueco where tenant_id = $1", negocio["tenant"])
        == 0
    )


async def _pool_de_dos(conectar_como):
    return _PoolDeVarias([await conectar_como("dashboard_service"), await conectar_como("dashboard_service")])


async def test_dos_pedidos_a_la_vez_sobre_el_mismo_turno_lo_pasan_una_sola_vez(
    conectar_como,
    db_superuser,
    escenario,  # noqa: F811
    negocio,
):
    otra = await _persona(db_superuser, negocio, "Caro")
    turno = await _turno(db_superuser, negocio, INICIO)
    app, _, _ = app_con_pool(await _pool_de_dos(conectar_como))
    cliente = http(app)

    respuestas = await asyncio.gather(
        *(
            cliente.post(_ruta(negocio["profesional"]), headers=_h(escenario, "owner"), json=_pedido((turno, destino)))
            for destino in (negocio["pedro"], otra)
        )
    )

    assert [r.status_code for r in respuestas] == [200, 200], [r.text for r in respuestas]
    assert sum(len(r.json()["pasados"]) for r in respuestas) == 1
    assert await _avisos(db_superuser, negocio) == 1


async def test_dos_turnos_al_mismo_horario_de_la_persona_nueva_gana_uno_solo(
    conectar_como,
    db_superuser,
    escenario,  # noqa: F811
    negocio,
):
    otra = await _persona(db_superuser, negocio, "Caro")
    primero = await _turno(db_superuser, negocio, INICIO)
    segundo = await _turno(db_superuser, {**negocio, "profesional": otra}, INICIO)
    app, _, _ = app_con_pool(await _pool_de_dos(conectar_como))
    cliente = http(app)

    respuestas = await asyncio.gather(
        *(
            cliente.post(_ruta(origen), headers=_h(escenario, "owner"), json=_pedido((turno, negocio["pedro"])))
            for origen, turno in ((negocio["profesional"], primero), (otra, segundo))
        )
    )

    assert [r.status_code for r in respuestas] == [200, 200], [r.text for r in respuestas]
    assert sum(len(r.json()["pasados"]) for r in respuestas) == 1
    assert [n["motivo"] for r in respuestas for n in r.json()["no_pasados"]] == ["ocupado"]
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.bookings where professional_id = $1 and status <> 'cancelled'",
            negocio["pedro"],
        )
        == 1
    )


async def test_repetir_con_la_misma_clave_no_mueve_ni_avisa_dos_veces(
    dashboard,  # noqa: F811
    db_superuser,
    escenario,  # noqa: F811
    negocio,
):
    turno = await _turno(db_superuser, negocio, INICIO)
    app, calendario, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    cabeceras = {**_h(escenario, "owner"), "Idempotency-Key": str(uuid.uuid4())}
    cuerpo = _pedido((turno, negocio["pedro"]))

    primera = await http(app).post(_ruta(negocio["profesional"]), headers=cabeceras, json=cuerpo)
    segunda = await http(app).post(_ruta(negocio["profesional"]), headers=cabeceras, json=cuerpo)

    assert primera.status_code == segunda.status_code == 200, segunda.text
    assert segunda.json() == primera.json() and len(primera.json()["pasados"]) == 1
    assert len(calendario.llamadas) == 1
    assert await _avisos(db_superuser, negocio) == 1


async def test_cancelar_mientras_se_pasa_el_turno_cancela_en_vez_de_decir_que_no_existe(
    conectar_como,
    db_superuser,
    escenario,  # noqa: F811
    negocio,
):
    turno = await _turno(db_superuser, negocio, INICIO)
    app, _, _ = app_con_pool(_PoolDeUnaConexion(await conectar_como("dashboard_service")))
    traspaso = db_superuser.transaction()
    await traspaso.start()
    await db_superuser.execute("update public.bookings set professional_id = $2 where id = $1", turno, negocio["pedro"])
    pedido = asyncio.ensure_future(http(app).post(f"/turnos/{turno}/cancelar", headers=_h(escenario, "owner")))
    await asyncio.sleep(1)  # el pedido queda esperando el candado del turno
    await traspaso.commit()

    r = await pedido

    assert r.status_code == 200, r.text
    assert await db_superuser.fetchval("select status from public.bookings where id = $1", turno) == "cancelled"


async def test_dos_pedidos_a_la_vez_no_superan_el_tope_de_traspasos_del_dia(
    conectar_como,  # noqa: F811
    db_superuser,
    escenario,  # noqa: F811
    negocio,
):
    turno = await _turno(db_superuser, negocio, INICIO)
    traspasado = "select public.audit_log_append($1, 'system', null, 'booking_reassigned', 'bookings', $2, '{}')"
    for _ in range(4):
        await db_superuser.fetchval(traspasado, negocio["tenant"], turno)
    app, _, _ = app_con_pool(_PoolDeUnaConexion(await conectar_como("dashboard_service")))
    otro = db_superuser.transaction()
    await otro.start()
    await db_superuser.execute("select 1 from public.bookings where id = $1 for update", turno)
    await db_superuser.fetchval(traspasado, negocio["tenant"], turno)  # el quinto, todavía sin confirmar
    pedido = asyncio.ensure_future(
        http(app).post(
            _ruta(negocio["profesional"]),
            headers=_h(escenario, "owner"),
            json=_pedido((turno, negocio["pedro"])),
        )
    )
    await asyncio.sleep(1)  # el pedido queda esperando el candado del turno
    await otro.commit()

    r = await pedido

    assert r.status_code == 200, r.text
    assert [p["motivo"] for p in r.json()["no_pasados"]] == ["tope_diario_de_traspasos"], r.text


async def test_al_pasar_un_turno_siguen_el_recordatorio_enviado_la_confirmacion_y_el_enlace(
    dashboard,  # noqa: F811
    db_superuser,
    escenario,  # noqa: F811
    negocio,
):
    turno = await _turno(db_superuser, negocio, INICIO)
    tenant = negocio["tenant"]
    cuenta = await db_superuser.fetchval("select id from public.tenant_users where tenant_id = $1 limit 1", tenant)
    async with db_superuser.transaction():
        await db_superuser.execute("set local session_replication_role = replica")
        await db_superuser.execute(
            "insert into public.envios_manuales (tenant_id, end_customer_id, tipo, booking_id, confirmado_por) "
            "select tenant_id, end_customer_id, 'recordatorio', id, $2 from public.bookings where id = $1",
            turno,
            cuenta,
        )
        await db_superuser.execute(
            "insert into public.confirmaciones_turno (booking_id, tenant_id) values ($1, $2)", turno, tenant
        )
        await db_superuser.execute(
            "insert into public.enlaces_turno (tenant_id, booking_id, token_hash, vence_at) values ($1, $2, $3, $4)",
            tenant,
            turno,
            "a" * 64,
            INICIO,
        )
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))

    r = await http(app).post(
        _ruta(negocio["profesional"]), headers=_h(escenario, "owner"), json=_pedido((turno, negocio["pedro"]))
    )

    assert [p["turno_id"] for p in r.json()["pasados"]] == [str(turno)], r.text
    despues = (await http(app).get(f"/turnos/{turno}", headers=_h(escenario, "owner"))).json()
    assert (despues["recordatorio_enviado"], despues["cliente_confirmo"]) == (True, True), despues
    enlace = await db_superuser.fetchrow(
        "select vence_at, revocado_at from public.enlaces_turno where booking_id = $1 and token_hash = $2",
        turno,
        "a" * 64,
    )
    assert (enlace["vence_at"], enlace["revocado_at"]) == (INICIO, None)


async def test_el_listado_trae_solo_los_turnos_vivos_y_solo_a_quien_puede_tomarlos(
    dashboard,  # noqa: F811
    db_superuser,
    escenario,  # noqa: F811
    negocio,
):
    juanita, pedro = negocio["profesional"], negocio["pedro"]
    inactiva = await _persona(db_superuser, negocio, "Inactiva")
    await db_superuser.execute("update public.professionals set is_active = false where id = $1", inactiva)
    sin_servicio = await _persona(db_superuser, negocio, "Sin servicio")
    await db_superuser.execute("delete from public.professional_services where professional_id = $1", sin_servicio)
    ocupada = await _persona(db_superuser, negocio, "Ocupada")
    await _turno(db_superuser, {**negocio, "profesional": ocupada}, INICIO)

    primero = await _turno(db_superuser, negocio, INICIO)
    segundo = await _turno(db_superuser, negocio, INICIO + timedelta(hours=1), "pending")
    tercero = await _turno(db_superuser, negocio, INICIO + timedelta(hours=2))
    await _turno(db_superuser, negocio, INICIO - timedelta(days=60))  # ya pasó
    await _turno(db_superuser, negocio, INICIO + timedelta(hours=3), "cancelled")
    vencido = await _turno(db_superuser, negocio, INICIO + timedelta(hours=4), "pending")
    await db_superuser.execute(
        "update public.bookings set pending_expires_at = now() - interval '1 minute' where id = $1", vencido
    )
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    ruta = f"/profesionales/{juanita}/turnos-futuros"

    async def pedir(**parametros):
        r = await http(app).get(ruta, headers=_h(escenario, "owner"), params=parametros)
        assert r.status_code == 200, r.text
        return r.json()

    todo = await pedir()
    assert todo["total"] == 3
    assert [t["id"] for t in todo["turnos"]] == [str(primero), str(segundo), str(tercero)]
    por_turno = {t["id"]: [p["id"] for p in t["pueden_tomarlo"]] for t in todo["turnos"]}
    assert por_turno[str(primero)] == [str(pedro)]  # a esa hora Ocupada tiene un turno
    assert sorted(por_turno[str(tercero)]) == sorted([str(pedro), str(ocupada)])

    pagina = await pedir(limite=1, desde=1)
    assert pagina["total"] == 3 and [t["id"] for t in pagina["turnos"]] == [str(segundo)]
    elegidos = await pedir(turno_id=[str(tercero), str(vencido)])
    assert [t["id"] for t in elegidos["turnos"]] == [str(tercero)]

    # otro negocio: ni su gente ni sus turnos se pueden pedir desde este
    ajeno = escenario["b"]
    await _turno(db_superuser, ajeno, INICIO)
    r = await http(app).get(f"/profesionales/{ajeno['profesional']}/turnos-futuros", headers=_h(escenario, "owner"))
    assert r.status_code == 404, r.text
    assert str(ajeno["profesional"]) not in json.dumps(todo)


async def test_no_se_pasa_un_turno_de_otro_negocio_ni_a_una_persona_de_otro_negocio(
    dashboard,  # noqa: F811
    db_superuser,
    escenario,  # noqa: F811
    negocio,
):
    otro = escenario["b"]
    propio = await _turno(db_superuser, negocio, INICIO)
    ajeno = await _turno(db_superuser, otro, INICIO + timedelta(hours=2))
    app, calendario, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    antes = await _avisos(db_superuser, negocio)

    r = await http(app).post(
        _ruta(negocio["profesional"]),
        headers=_h(escenario, "owner"),
        json=_pedido((propio, otro["profesional"]), (ajeno, negocio["pedro"])),
    )

    assert r.status_code == 200, r.text
    assert r.json()["pasados"] == [], r.text
    motivos = {n["turno_id"]: n["motivo"] for n in r.json()["no_pasados"]}
    assert set(motivos) == {str(propio), str(ajeno)}
    assert motivos[str(ajeno)] == "turno_no_encontrado"
    filas = await db_superuser.fetch(
        "select id, professional_id from public.bookings where id = any($1)", [propio, ajeno]
    )
    assert {f["id"]: f["professional_id"] for f in filas} == {
        propio: negocio["profesional"],
        ajeno: otro["profesional"],
    }
    assert calendario.llamadas == [] and await _avisos(db_superuser, negocio) == antes

    ajena = await http(app).post(
        _ruta(otro["profesional"]), headers=_h(escenario, "owner"), json=_pedido((ajeno, negocio["pedro"]))
    )
    assert ajena.status_code == 404, ajena.text
