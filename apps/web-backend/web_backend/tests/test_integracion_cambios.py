"""Cancelar y mover turnos propios contra Postgres real con el rol `web_reservas`.

Lo que el doble en memoria no puede probar: los grants del rol sobre `bookings` al cancelar y mover, el exclusion
constraint con dos personas que piden el mismo horario a la vez, los avisos en el outbox, la auditoría con el
actor `web`, la RLS con dos negocios y el cálculo de horarios sin contar el propio turno.
"""

import asyncio
import uuid
from datetime import date, datetime, timedelta

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from turnos_dominio.alta import SQL_APLICAR_CAMBIO_PENDIENTE  # noqa: E402
from turnos_dominio.cambios import SQL_DESCARTAR_CAMBIO  # noqa: E402
from turnos_negocio import ZONA_HORARIA  # noqa: E402

from web_backend.tests import test_integracion_reservas as _res  # noqa: E402
from web_backend.tests.soporte import http  # noqa: E402
from web_backend.tests.test_integracion import _hora  # noqa: E402
from web_backend.tests.test_integracion_acceso import _cookie, _encabezados  # noqa: E402
from web_backend.tests.test_integracion_reservas import (  # noqa: E402
    EMAIL_ANA,
    EMAIL_BETO,
    _apps_concurrentes,
    _contar,
    _inicio,
    _proximo_lunes,
    _reservar,
    _sesion,
)

# Los escenarios de la prueba de reservas (dos negocios con su catálogo y la app con el rol real) sirven tal cual.
escenario = _res.escenario
servicio = _res.servicio


def _url(escenario, turno, accion, slug=None) -> str:
    return f"/negocios/{slug or escenario['slug_a']}/reservas/{turno}/{accion}"


async def _reservar_turno(app, escenario, token, hhmm="10:00", **cambios) -> str:
    r = await _reservar(app, escenario, token, inicio=_inicio(hhmm), **cambios)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _cancelar(app, escenario, token, turno, *, slug=None, tenant=None):
    return await http(app).post(
        _url(escenario, turno, "cancelar", slug),
        headers={**_encabezados(), **_cookie(token, tenant or escenario["a"])},
    )


async def _mover(app, escenario, token, turno, hhmm, *, slug=None, tenant=None):
    return await http(app).post(
        _url(escenario, turno, "mover", slug),
        json={"inicio": _inicio(hhmm)},
        headers={**_encabezados(), **_cookie(token, tenant or escenario["a"])},
    )


async def _avisos(db, tenant, turno):
    return [
        (f["destino"], f["template"], f["status"])
        for f in await db.fetch(
            "select destino, template, status from public.notification_outbox "
            "where tenant_id = $1 and params->>'booking_id' = $2 order by created_at, destino",
            tenant,
            turno,
        )
    ]


async def _auditoria(db, tenant, accion):
    return await db.fetch(
        "select actor_type, actor_id, metadata::text as metadata from public.audit_log "
        "where tenant_id = $1 and action = $2 order by chain_seq",
        tenant,
        accion,
    )


async def _ficha_id(db, tenant, email):
    return await db.fetchval(
        "select id from public.end_customers where tenant_id = $1 and lower(email) = $2", tenant, email
    )


async def _modo_aprobacion(db, tenant):
    await db.execute(
        "update public.professional_services set confirmation_mode = 'approval' where tenant_id = $1", tenant
    )


async def test_cancelar_cancela_el_turno_avisa_y_audita_con_el_actor_web(servicio, escenario, db_superuser):
    token = await _sesion(servicio, escenario)
    turno = await _reservar_turno(servicio, escenario, token)
    r = await _cancelar(servicio, escenario, token, turno)
    assert r.status_code == 200, r.text
    assert r.json()["estado"] == "cancelled"
    assert await db_superuser.fetchval("select status from public.bookings where id = $1::uuid", turno) == "cancelled"
    avisos = await _avisos(db_superuser, escenario["a"], turno)
    assert ("cliente", "turno_cancelado", "pending") in avisos
    assert ("negocio", "aviso_negocio_cancelacion", "pending") in avisos
    assert ("negocio", "sincronizacion_calendar", "pending") in avisos
    ficha = await _ficha_id(db_superuser, escenario["a"], EMAIL_ANA)
    (fila,) = await _auditoria(db_superuser, escenario["a"], "booking_cancelled_by_customer")
    assert (fila["actor_type"], fila["actor_id"]) == ("web", ficha)
    assert '"canal": "web"' in fila["metadata"]
    # Repetirlo no hace nada más.
    assert (await _cancelar(servicio, escenario, token, turno)).status_code == 409
    assert len(await _auditoria(db_superuser, escenario["a"], "booking_cancelled_by_customer")) == 1


async def test_un_turno_que_el_vencimiento_cancelo_figura_cancelado_y_ya_no_se_ofrece_ni_se_modifica(
    servicio, escenario, db_superuser, conectar_como
):
    token = await _sesion(servicio, escenario)
    turno = await _reservar_turno(servicio, escenario, token)
    # el horario original ya pasó y el cambio de horario pendiente venció: el job cancela el turno
    await db_superuser.execute(
        "update public.bookings set "
        "time_range = tstzrange(now() - interval '3 hours', now() - interval '150 minutes'), "
        "starts_at_propuesto = now() + interval '2 days', ends_at_propuesto = now() + interval '2 days 30 minutes', "
        "cambio_pendiente_expira_at = now() - interval '1 minute' where id = $1::uuid",
        turno,
    )
    job = await conectar_como("scheduler_job")
    await job.fetch("select * from public.revert_expired_booking_changes($1)", escenario["a"])
    assert await db_superuser.fetchval("select status from public.bookings where id = $1::uuid", turno) == "cancelled"
    (auditoria,) = await _auditoria(db_superuser, escenario["a"], "booking_change_expired")
    assert "cambio_horario_expirado_original_pasado" in auditoria["metadata"]

    mis = await http(servicio).get(
        f"/negocios/{escenario['slug_a']}/mis-turnos", headers=_cookie(token, escenario["a"])
    )
    assert mis.status_code == 200 and turno not in [t["id"] for t in mis.json()["turnos"]]
    for respuesta in (
        await _cancelar(servicio, escenario, token, turno),
        await _mover(servicio, escenario, token, turno, "11:00"),
    ):
        assert respuesta.status_code == 409, respuesta.text  # error de dominio, nunca un 500
        assert respuesta.json()["detail"]["codigo"]
    assert await _auditoria(db_superuser, escenario["a"], "booking_cancelled_by_customer") == []


async def test_cancelar_fuera_del_plazo_da_409_con_las_horas_y_no_deja_nada(servicio, escenario, db_superuser):
    token = await _sesion(servicio, escenario)
    turno = await _reservar_turno(servicio, escenario, token)
    await db_superuser.execute(
        "update public.tenants set settings = settings || '{\"cancelacion_plazo_horas\": 720}'::jsonb where id = $1",
        escenario["a"],
    )
    avisos = len(await _avisos(db_superuser, escenario["a"], turno))
    r = await _cancelar(servicio, escenario, token, turno)
    assert r.status_code == 409
    assert (r.json()["detail"]["codigo"], r.json()["detail"]["horas_plazo"]) == ("fuera_de_plazo", 720)
    assert await db_superuser.fetchval("select status from public.bookings where id = $1::uuid", turno) == "confirmed"
    assert len(await _avisos(db_superuser, escenario["a"], turno)) == avisos
    assert await _auditoria(db_superuser, escenario["a"], "booking_cancelled_by_customer") == []


async def test_mover_directo_cambia_el_horario_y_avisa(servicio, escenario, db_superuser):
    token = await _sesion(servicio, escenario)
    turno = await _reservar_turno(servicio, escenario, token)
    r = await _mover(servicio, escenario, token, turno, "11:00")
    assert r.status_code == 200, r.text
    assert (r.json()["resultado"], r.json()["inicio_propuesto"]) == ("movido", None)
    inicio = await db_superuser.fetchval("select lower(time_range) from public.bookings where id = $1::uuid", turno)
    assert inicio == _hora(_proximo_lunes(), "11:00")
    avisos = await _avisos(db_superuser, escenario["a"], turno)
    assert ("cliente", "turno_movido", "pending") in avisos
    assert ("negocio", "aviso_negocio_movimiento", "pending") in avisos
    assert ("negocio", "sincronizacion_calendar", "pending") in avisos
    assert len(await _auditoria(db_superuser, escenario["a"], "booking_moved_by_customer")) == 1


async def test_el_turno_se_mueve_hasta_el_tope_y_el_siguiente_da_409_sin_avisos_ni_cambios(
    servicio, escenario, db_superuser
):
    token = await _sesion(servicio, escenario)
    turno = await _reservar_turno(servicio, escenario, token)
    horas = ["11:00", "10:00", "11:00"]
    for hhmm in horas:
        assert (await _mover(servicio, escenario, token, turno, hhmm)).status_code == 200
    contador = "select movimientos_cliente from public.bookings where id = $1::uuid"
    assert await db_superuser.fetchval(contador, turno) == len(horas)
    avisos = await _avisos(db_superuser, escenario["a"], turno)
    r = await _mover(servicio, escenario, token, turno, "12:00")
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "demasiados_cambios"
    assert await db_superuser.fetchval(contador, turno) == len(horas)
    assert await _avisos(db_superuser, escenario["a"], turno) == avisos
    inicio = await db_superuser.fetchval("select lower(time_range) from public.bookings where id = $1::uuid", turno)
    assert inicio == _hora(_proximo_lunes(), "11:00")


async def test_mover_un_turno_de_un_servicio_con_aprobacion_deja_el_original_y_pide_el_cambio(
    servicio, escenario, db_superuser
):
    token = await _sesion(servicio, escenario)
    turno = await _reservar_turno(servicio, escenario, token)
    await _modo_aprobacion(db_superuser, escenario["a"])
    r = await _mover(servicio, escenario, token, turno, "11:00")
    assert r.status_code == 200, r.text
    assert r.json()["resultado"] == "pendiente_de_aprobacion" and r.json()["cambio_vence_en"] is not None
    fila = await db_superuser.fetchrow(
        "select status, lower(time_range) as inicio, starts_at_propuesto from public.bookings where id = $1::uuid",
        turno,
    )
    assert fila["status"] == "confirmed" and fila["inicio"] == _hora(_proximo_lunes(), "10:00")
    assert fila["starts_at_propuesto"] == _hora(_proximo_lunes(), "11:00")
    avisos = await _avisos(db_superuser, escenario["a"], turno)
    assert ("negocio", "aviso_negocio_aprobacion", "pending") in avisos
    assert ("cliente", "turno_movido", "pending") not in avisos
    # el turno ya traía la sincronización de su reserva: el pedido de cambio no suma otra (el evento no se mueve)
    assert avisos.count(("negocio", "sincronizacion_calendar", "pending")) == 1
    # Pedirlo dos veces no pisa el primer pedido.
    r = await _mover(servicio, escenario, token, turno, "11:30")
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "cambio_ya_pendiente"


async def test_mis_turnos_informa_el_cambio_pendiente_propio_y_no_el_vencido_ni_el_ajeno(
    servicio, escenario, db_superuser
):
    ana = await _sesion(servicio, escenario)
    beto = await _sesion(servicio, escenario, EMAIL_BETO)
    turno_ana = await _reservar_turno(servicio, escenario, ana)
    turno_beto = await _reservar_turno(servicio, escenario, beto, "09:00", nombre="Beto", telefono="11 4444-0001")
    await _modo_aprobacion(db_superuser, escenario["a"])
    assert (await _mover(servicio, escenario, ana, turno_ana, "11:00")).status_code == 200
    assert (await _mover(servicio, escenario, beto, turno_beto, "11:30")).status_code == 200

    async def _mis(token):
        r = await http(servicio).get(
            f"/negocios/{escenario['slug_a']}/mis-turnos", headers=_cookie(token, escenario["a"])
        )
        assert r.status_code == 200, r.text
        return r.json()["turnos"]

    [de_ana] = await _mis(ana)
    assert de_ana["inicio"][11:16] == "10:00" and de_ana["inicio_propuesto"][11:16] == "11:00"
    assert de_ana["fin_propuesto"][11:16] == "11:30" and de_ana["cambio_vence_en"] is not None
    assert turno_beto not in str(de_ana)
    # Vencido (y todavía sin revertir): ya no se informa como vigente.
    await db_superuser.execute(
        "update public.bookings set cambio_pendiente_expira_at = now() - interval '1 minute' where id = $1::uuid",
        turno_ana,
    )
    [de_ana] = await _mis(ana)
    assert de_ana["inicio"][11:16] == "10:00"
    assert (de_ana["inicio_propuesto"], de_ana["fin_propuesto"], de_ana["cambio_vence_en"]) == (None, None, None)
    [de_beto] = await _mis(beto)
    assert de_beto["inicio"][11:16] == "09:00" and de_beto["inicio_propuesto"][11:16] == "11:30"


async def test_mover_a_un_horario_ocupado_da_409_y_no_deja_avisos_ni_auditoria(servicio, escenario, db_superuser):
    ana = await _sesion(servicio, escenario)
    beto = await _sesion(servicio, escenario, EMAIL_BETO)
    turno = await _reservar_turno(servicio, escenario, ana)
    await _reservar_turno(servicio, escenario, beto, "11:00", nombre="Beto", telefono="11 4444-0001")
    avisos = len(await _avisos(db_superuser, escenario["a"], turno))
    r = await _mover(servicio, escenario, ana, turno, "11:00")
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "horario_ocupado"
    assert len(await _avisos(db_superuser, escenario["a"], turno)) == avisos
    assert await _auditoria(db_superuser, escenario["a"], "booking_moved_by_customer") == []
    inicio = await db_superuser.fetchval("select lower(time_range) from public.bookings where id = $1::uuid", turno)
    assert inicio == _hora(_proximo_lunes(), "10:00")


async def test_el_propio_turno_no_cuenta_como_ocupado_al_moverlo_y_al_pedir_horarios(servicio, escenario, db_superuser):
    token = await _sesion(servicio, escenario)
    turno = await _reservar_turno(servicio, escenario, token, "10:00")
    dia = _proximo_lunes()
    r = await http(servicio).get(
        _url(escenario, turno, "huecos"), params={"desde": dia, "hasta": dia}, headers=_cookie(token, escenario["a"])
    )
    assert r.status_code == 200, r.text
    horarios = [h["inicio"][11:16] for h in r.json()["huecos"]]
    assert "10:00" not in horarios and "10:30" in horarios and "09:30" in horarios
    assert (await _mover(servicio, escenario, token, turno, "10:30")).status_code == 200


async def test_dos_personas_que_mueven_al_mismo_horario_a_la_vez_terminan_en_un_solo_movimiento(
    conectar_como, escenario, db_superuser
):
    apps = await _apps_concurrentes(conectar_como, 2)
    ana = await _sesion(apps[0], escenario, EMAIL_ANA)
    beto = await _sesion(apps[0], escenario, EMAIL_BETO)
    t_ana = await _reservar_turno(apps[0], escenario, ana, "09:00")
    t_beto = await _reservar_turno(apps[0], escenario, beto, "10:00", nombre="Beto", telefono="11 4444-0001")
    respuestas = await asyncio.gather(
        _mover(apps[0], escenario, ana, t_ana, "11:00"), _mover(apps[1], escenario, beto, t_beto, "11:00")
    )
    assert sorted(r.status_code for r in respuestas) == [200, 409]
    en_las_11 = await db_superuser.fetchval(
        "select count(*) from public.bookings where tenant_id = $1 and lower(time_range) = $2",
        escenario["a"],
        _hora(_proximo_lunes(), "11:00"),
    )
    assert en_las_11 == 1
    assert len(await _auditoria(db_superuser, escenario["a"], "booking_moved_by_customer")) == 1


async def test_con_el_tope_agotado_el_listado_de_horarios_es_409_y_no_ofrece_nada(servicio, escenario, db_superuser):
    token = await _sesion(servicio, escenario)
    turno = await _reservar_turno(servicio, escenario, token)
    dia = _proximo_lunes()
    r = await http(servicio).get(
        _url(escenario, turno, "huecos"), params={"desde": dia, "hasta": dia}, headers=_cookie(token, escenario["a"])
    )
    assert r.status_code == 200 and r.json()["huecos"]
    await db_superuser.execute("update public.bookings set movimientos_cliente = 3 where id = $1::uuid", turno)
    r = await http(servicio).get(
        _url(escenario, turno, "huecos"), params={"desde": dia, "hasta": dia}, headers=_cookie(token, escenario["a"])
    )
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["codigo"] == "demasiados_cambios" and r.json()["detail"]["motivo"] == "turno"
    assert "huecos" not in r.json()


async def test_la_doble_cancelacion_simultanea_cancela_y_avisa_una_sola_vez(conectar_como, escenario, db_superuser):
    apps = await _apps_concurrentes(conectar_como, 2)
    token = await _sesion(apps[0], escenario)
    turno = await _reservar_turno(apps[0], escenario, token)
    respuestas = await asyncio.gather(
        _cancelar(apps[0], escenario, token, turno), _cancelar(apps[1], escenario, token, turno)
    )
    assert sorted(r.status_code for r in respuestas) == [200, 409]
    assert len(await _auditoria(db_superuser, escenario["a"], "booking_cancelled_by_customer")) == 1
    cancelaciones = [a for a in await _avisos(db_superuser, escenario["a"], turno) if a[1].endswith("cancelacion")]
    assert len(cancelaciones) == 1


async def test_otra_persona_del_mismo_negocio_o_de_otro_no_toca_mi_turno(servicio, escenario, db_superuser):
    ana = await _sesion(servicio, escenario)
    beto = await _sesion(servicio, escenario, EMAIL_BETO)
    ana_en_b = await _sesion(servicio, escenario, EMAIL_ANA, slug=escenario["slug_b"], tenant=escenario["b"])
    turno = await _reservar_turno(servicio, escenario, ana)
    inexistente = "00000000-0000-4000-8000-000000000000"
    ajeno = await _cancelar(servicio, escenario, beto, turno)
    vacio = await _cancelar(servicio, escenario, beto, inexistente)
    assert (ajeno.status_code, ajeno.text) == (vacio.status_code, vacio.text) and ajeno.status_code == 404
    assert (await _mover(servicio, escenario, beto, turno, "11:00")).status_code == 404
    huecos = await http(servicio).get(
        _url(escenario, turno, "huecos"),
        params={"desde": _proximo_lunes(), "hasta": _proximo_lunes()},
        headers=_cookie(beto, escenario["a"]),
    )
    assert huecos.status_code == 404
    # La sesión de B, con el slug de B: el turno de A no existe allí. Con el slug de A, no vale.
    en_b = await _cancelar(servicio, escenario, ana_en_b, turno, slug=escenario["slug_b"], tenant=escenario["b"])
    assert en_b.status_code == 404 and en_b.text == ajeno.text
    cruzada = await _cancelar(servicio, escenario, ana_en_b, turno, slug=escenario["slug_a"], tenant=escenario["b"])
    assert cruzada.status_code == 401
    assert await db_superuser.fetchval("select status from public.bookings where id = $1::uuid", turno) == "confirmed"
    assert await _contar(db_superuser, "bookings", escenario["b"]) == 0
    assert await _auditoria(db_superuser, escenario["a"], "booking_cancelled_by_customer") == []


async def test_sin_sesion_es_401_antes_de_mirar_el_cuerpo(servicio, escenario):
    r = await http(servicio).post(
        f"/negocios/{escenario['slug_a']}/reservas/no-es-un-id/mover", json={"x": 1}, headers=_encabezados()
    )
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
    r = await http(servicio).post(
        f"/negocios/{escenario['slug_a']}/reservas", json={"servicio_id": "no es un id"}, headers=_encabezados()
    )
    assert r.status_code == 401


# --- Un horario que el listado no ofrecería tampoco se acepta al confirmar -----------------------------------------


def _martes() -> str:
    return (date.fromisoformat(_proximo_lunes()) + timedelta(days=1)).isoformat()


async def _bloquear(db, escenario, *, desde, hasta, profesional):
    await db.execute(
        "insert into public.availability_blocks (tenant_id, professional_id, time_range) "
        "values ($1, $2, tstzrange($3, $4))",
        escenario["a"],
        escenario["profesional_a"] if profesional else None,
        _hora(_proximo_lunes(), desde),
        _hora(_proximo_lunes(), hasta),
    )


async def _bloqueo_profesional(db, escenario):
    await _bloquear(db, escenario, desde="11:00", hasta="11:30", profesional=True)


async def _bloqueo_local(db, escenario):
    await _bloquear(db, escenario, desde="11:00", hasta="11:30", profesional=False)


async def _profesional_inactivo(db, escenario):
    await db.execute("update public.professionals set is_active = false where id = $1", escenario["profesional_a"])


async def _servicio_inactivo(db, escenario):
    await db.execute("update public.services set is_active = false where id = $1", escenario["servicio_a"])


async def _nada(db, escenario):
    return None


FUERA_DE_AGENDA = [
    pytest.param(lambda: _hora(_martes(), "10:00"), _nada, id="dia_sin_agenda"),
    pytest.param(lambda: _hora(_proximo_lunes(), "08:00"), _nada, id="antes_del_horario"),
    pytest.param(lambda: _hora(_proximo_lunes(), "13:00"), _nada, id="despues_del_horario"),
    pytest.param(lambda: _hora(_proximo_lunes(), "11:00"), _bloqueo_profesional, id="bloqueo_del_profesional"),
    pytest.param(lambda: _hora(_proximo_lunes(), "11:00"), _bloqueo_local, id="bloqueo_de_todo_el_local"),
    pytest.param(lambda: _hora(_proximo_lunes(), "10:07"), _nada, id="fuera_de_la_grilla"),
    pytest.param(lambda: _hora(_proximo_lunes(), "10:00"), _profesional_inactivo, id="profesional_inactivo"),
    pytest.param(lambda: _hora(_proximo_lunes(), "10:00"), _servicio_inactivo, id="servicio_inactivo"),
]


@pytest.mark.parametrize("aprobacion", [False, True], ids=["directo", "con_aprobacion"])
@pytest.mark.parametrize(("instante", "preparar"), FUERA_DE_AGENDA)
async def test_mover_a_un_horario_que_el_listado_no_ofreceria_es_409_y_no_cambia_nada(
    servicio, escenario, db_superuser, instante, preparar, aprobacion
):
    token = await _sesion(servicio, escenario)
    turno = await _reservar_turno(servicio, escenario, token, "09:00")
    if aprobacion:
        await _modo_aprobacion(db_superuser, escenario["a"])
    await preparar(db_superuser, escenario)
    avisos = len(await _avisos(db_superuser, escenario["a"], turno))
    auditoria = await db_superuser.fetchval(
        "select count(*) from public.audit_log where tenant_id = $1 and entity = 'bookings'", escenario["a"]
    )
    r = await http(servicio).post(
        _url(escenario, turno, "mover"),
        json={"inicio": instante().astimezone(ZONA_HORARIA).isoformat()},
        headers={**_encabezados(), **_cookie(token, escenario["a"])},
    )
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "horario_ocupado", r.text
    fila = await db_superuser.fetchrow(
        "select lower(time_range) as inicio, starts_at_propuesto from public.bookings where id = $1::uuid", turno
    )
    assert (fila["inicio"], fila["starts_at_propuesto"]) == (_hora(_proximo_lunes(), "09:00"), None)
    assert len(await _avisos(db_superuser, escenario["a"], turno)) == avisos
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.audit_log where tenant_id = $1 and entity = 'bookings'", escenario["a"]
        )
        == auditoria
    )


# --- La duración del servicio cambió entre la reserva y el movimiento --------------------------------------------


async def _duracion_del_servicio(db, escenario, minutos):
    await db.execute("update public.services set duration_minutes = $2 where id = $1", escenario["servicio_a"], minutos)


async def _listado(servicio, escenario, token, turno):
    dia = _proximo_lunes()
    r = await http(servicio).get(
        _url(escenario, turno, "huecos"), params={"desde": dia, "hasta": dia}, headers=_cookie(token, escenario["a"])
    )
    assert r.status_code == 200, r.text
    return r.json()["huecos"]


def _hhmm(hueco) -> str:
    return hueco["inicio"][11:16]


async def test_si_el_servicio_ahora_dura_mas_se_ofrece_y_se_acepta_lo_que_dura_el_turno(
    servicio, escenario, db_superuser
):
    token = await _sesion(servicio, escenario)
    turno = await _reservar_turno(servicio, escenario, token, "09:00")  # 30 minutos
    await _duracion_del_servicio(db_superuser, escenario, 60)
    await _bloquear(db_superuser, escenario, desde="10:30", hasta="11:00", profesional=False)
    ofrecidos = await _listado(servicio, escenario, token, turno)
    horarios = [_hhmm(h) for h in ofrecidos]
    # Cada horario dura lo que dura el turno (30 minutos), no lo que dura ahora el servicio.
    assert all(_hora_de(h["fin"]) - _hora_de(h["inicio"]) == timedelta(minutes=30) for h in ofrecidos)
    assert "10:00" in horarios and "10:30" not in horarios and "11:30" in horarios  # 11:30 termina en el cierre
    assert (await _mover(servicio, escenario, token, turno, "10:30")).status_code == 409
    for ofrecido in ofrecidos:
        # El tope de movimientos no es lo que se prueba acá: cada movimiento parte de cero.
        await db_superuser.execute("update public.bookings set movimientos_cliente = 0 where id = $1::uuid", turno)
        r = await http(servicio).post(
            _url(escenario, turno, "mover"),
            json={"inicio": ofrecido["inicio"]},
            headers={**_encabezados(), **_cookie(token, escenario["a"])},
        )
        assert r.status_code == 200, (ofrecido, r.text)
        assert _hora_de(r.json()["fin"]) == _hora_de(ofrecido["fin"])


async def test_si_el_servicio_ahora_dura_menos_el_turno_largo_no_se_mueve_sobre_un_bloqueo_ni_pasado_el_cierre(
    servicio, escenario, db_superuser
):
    await _duracion_del_servicio(db_superuser, escenario, 60)
    token = await _sesion(servicio, escenario)
    turno = await _reservar_turno(servicio, escenario, token, "09:00")  # una hora
    await _duracion_del_servicio(db_superuser, escenario, 15)
    await _bloquear(db_superuser, escenario, desde="10:30", hasta="11:00", profesional=True)
    ofrecidos = await _listado(servicio, escenario, token, turno)
    horarios = [_hhmm(h) for h in ofrecidos]
    assert all(_hora_de(h["fin"]) - _hora_de(h["inicio"]) == timedelta(hours=1) for h in ofrecidos)
    assert "11:00" in horarios  # 11:00 a 12:00 entra justo en el cierre
    assert not {"10:00", "10:15", "10:30", "11:15", "11:30", "11:45"} & set(horarios)
    avisos = len(await _avisos(db_superuser, escenario["a"], turno))
    for hhmm in ("10:00", "10:30", "11:30"):  # sobre el bloqueo, y pasado el cierre
        r = await _mover(servicio, escenario, token, turno, hhmm)
        assert r.status_code == 409 and r.json()["detail"]["codigo"] == "horario_ocupado", hhmm
    fila = await db_superuser.fetchrow(
        "select lower(time_range) as inicio, upper(time_range) - lower(time_range) as duracion "
        "from public.bookings where id = $1::uuid",
        turno,
    )
    assert (fila["inicio"], fila["duracion"]) == (_hora(_proximo_lunes(), "09:00"), timedelta(hours=1))
    assert len(await _avisos(db_superuser, escenario["a"], turno)) == avisos
    for ofrecido in ofrecidos:
        # El tope de movimientos no es lo que se prueba acá: cada movimiento parte de cero.
        await db_superuser.execute("update public.bookings set movimientos_cliente = 0 where id = $1::uuid", turno)
        r = await http(servicio).post(
            _url(escenario, turno, "mover"),
            json={"inicio": ofrecido["inicio"]},
            headers={**_encabezados(), **_cookie(token, escenario["a"])},
        )
        assert r.status_code == 200, (ofrecido, r.text)
        assert _hora_de(r.json()["fin"]) == _hora_de(ofrecido["fin"])


def _hora_de(texto: str):
    return datetime.fromisoformat(texto)


# --- Qué pasó con el pedido de cambio: lo escribe la base y lo lee la web -------------------------------------


async def _mis(app, escenario, token, *, tenant=None, slug=None) -> list[dict]:
    r = await http(app).get(
        f"/negocios/{slug or escenario['slug_a']}/mis-turnos", headers=_cookie(token, tenant or escenario["a"])
    )
    assert r.status_code == 200, r.text
    return r.json()["turnos"]


async def _pedir_cambio(app, escenario, db, token, hhmm="10:00", nuevo="11:00", **cambios) -> str:
    turno = await _reservar_turno(app, escenario, token, hhmm, **cambios)
    await _modo_aprobacion(db, escenario["a"])
    r = await _mover(app, escenario, token, turno, nuevo)
    assert r.status_code == 200 and r.json()["resultado"] == "pendiente_de_aprobacion", r.text
    return turno


async def _resolver(db, tenant, turno, sentencia):
    # las mismas sentencias con las que el panel aprueba y rechaza
    assert await db.fetchrow(sentencia, tenant, uuid.UUID(turno)) is not None


@pytest.mark.parametrize(
    ("como", "resultado", "horario"),
    [("aprobar", "aprobado", "11:00"), ("rechazar", "rechazado", "10:00"), ("vencer", "vencido", "10:00")],
)
async def test_mis_turnos_informa_como_se_resolvio_el_pedido_de_cambio(
    servicio, escenario, db_superuser, como, resultado, horario
):
    ana = await _sesion(servicio, escenario)
    turno = await _pedir_cambio(servicio, escenario, db_superuser, ana)
    [antes] = await _mis(servicio, escenario, ana)
    assert antes["resultado_cambio"] is None
    if como == "aprobar":
        await _resolver(db_superuser, escenario["a"], turno, SQL_APLICAR_CAMBIO_PENDIENTE)
    elif como == "rechazar":
        await _resolver(db_superuser, escenario["a"], turno, SQL_DESCARTAR_CAMBIO)
    else:
        await db_superuser.execute(
            "update public.bookings set cambio_pendiente_expira_at = now() - interval '1 minute' where id = $1::uuid",
            turno,
        )
        await db_superuser.fetch("select * from public.revert_expired_booking_changes($1)", escenario["a"])
    [propio] = await _mis(servicio, escenario, ana)
    assert (propio["resultado_cambio"], propio["inicio"][11:16]) == (resultado, horario)


async def test_el_resultado_se_quita_con_otro_pedido_y_se_deja_de_ver_a_los_siete_dias(
    servicio, escenario, db_superuser
):
    ana = await _sesion(servicio, escenario)
    turno = await _pedir_cambio(servicio, escenario, db_superuser, ana)
    await _resolver(db_superuser, escenario["a"], turno, SQL_DESCARTAR_CAMBIO)
    # nadie puede fechar un resultado a mano: para envejecerlo hay que apagar los disparadores en esta transacción
    async with db_superuser.transaction():
        await db_superuser.execute("set local session_replication_role = replica")
        await db_superuser.execute(
            "update public.bookings set cambio_resuelto_at = now() - interval '7 days 1 minute' where id = $1::uuid",
            turno,
        )
    [propio] = await _mis(servicio, escenario, ana)
    assert propio["resultado_cambio"] is None

    assert (await _mover(servicio, escenario, ana, turno, "11:30")).status_code == 200
    assert (
        await db_superuser.fetchval("select cambio_resultado from public.bookings where id = $1::uuid", turno) is None
    )


async def test_el_resultado_solo_lo_ve_su_duenia_en_su_negocio(servicio, escenario, db_superuser):
    ana = await _sesion(servicio, escenario)
    beto = await _sesion(servicio, escenario, EMAIL_BETO)
    turno = await _pedir_cambio(servicio, escenario, db_superuser, ana)
    await _reservar_turno(servicio, escenario, beto, "09:00", nombre="Beto", telefono="11 4444-0001")
    await _resolver(db_superuser, escenario["a"], turno, SQL_DESCARTAR_CAMBIO)

    [de_beto] = await _mis(servicio, escenario, beto)
    assert de_beto["resultado_cambio"] is None and de_beto["id"] != turno
    ajena = await http(servicio).get(
        f"/negocios/{escenario['slug_b']}/mis-turnos", headers=_cookie(ana, escenario["a"])
    )
    assert ajena.status_code == 401


async def test_anonimizar_a_la_persona_borra_el_resultado_del_cambio(servicio, escenario, db_superuser):
    ana = await _sesion(servicio, escenario)
    turno = await _pedir_cambio(servicio, escenario, db_superuser, ana)
    await _resolver(db_superuser, escenario["a"], turno, SQL_DESCARTAR_CAMBIO)
    ficha = await _ficha_id(db_superuser, escenario["a"], EMAIL_ANA)
    async with db_superuser.transaction():
        await db_superuser.execute("select set_config('app.current_tenant_id', $1, true)", str(escenario["a"]))
        await db_superuser.execute("select public.anonymize_end_customer_core($1, 'system', null)", ficha)
    fila = await db_superuser.fetchrow(
        "select status, cambio_resultado, cambio_resuelto_at from public.bookings where id = $1::uuid", turno
    )
    assert (fila["status"], fila["cambio_resultado"], fila["cambio_resuelto_at"]) == ("confirmed", None, None)
