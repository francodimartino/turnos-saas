"""Cancelar y mover un turno propio desde la web, y los horarios para moverlo: con el doble en memoria de la base.

El SQL, los grants del rol `web_reservas`, la RLS y los locks se prueban contra Postgres en
`test_integracion_cambios`.
"""

import copy
import uuid
from datetime import datetime, time, timedelta, timezone

import pytest
from turnos_dominio.cambios import MAX_MOVIMIENTOS_POR_CLIENTE, MAX_MOVIMIENTOS_POR_TURNO

from web_backend.tests.soporte import AHORA, PROFESIONAL_1, SERVICIO_1, TENANT_A, TENANT_B, http
from web_backend.tests.soporte_reservas import CONEXION_CAIDA
from web_backend.tests.test_reservas_unitario import EMAIL, OTRO_EMAIL, _encabezados, _entrar, _escenario

UTC = timezone.utc  # noqa: UP017 - datetime.UTC no existe en Python 3.10
LUNES_10 = datetime(2026, 11, 9, 13, 0, tzinfo=UTC)  # 10:00 en Buenos Aires, una semana después del reloj de prueba
LUNES_11 = LUNES_10 + timedelta(hours=1)
LUNES_12 = LUNES_10 + timedelta(hours=2)
UNA_HORA = timedelta(hours=1)


def _iso(instante: datetime) -> str:
    return instante.astimezone(timezone(timedelta(hours=-3))).isoformat()


def _ficha(pool, email=EMAIL, tenant=TENANT_A) -> uuid.UUID:
    return pool.conn.acceso.fichas[(tenant, email)]


def _booking(pool, turno_id) -> dict:
    """El turno tal como está ahora (el doble reemplaza las filas al deshacer una transacción)."""
    return next(b for b in pool.conn.reservas.bookings if b["id"] == turno_id)


async def _con_turno(*, modo="auto", estado="confirmed", inicio=LUNES_10, email=EMAIL):
    """La app con la sesión de Ana y un turno suyo ya guardado (sin avisos ni auditoría de la reserva)."""
    app, pool = _escenario()
    pool.conn.reservas.catalogo[(TENANT_A, PROFESIONAL_1, SERVICIO_1)]["modo"] = modo
    cookie = await _entrar(app, email=email)
    vence = AHORA + timedelta(hours=24) if estado == "pending" else None
    turno = pool.conn.reservas.agregar_turno(
        TENANT_A, _ficha(pool, email), SERVICIO_1, PROFESIONAL_1, inicio, status=estado, vence=vence
    )
    return app, pool, cookie, turno["id"]


def _enc(cookie) -> dict:
    return {**_encabezados(), **cookie}


async def _cancelar(app, cookie, turno_id, slug="sol", **enc):
    return await http(app).post(f"/negocios/{slug}/reservas/{turno_id}/cancelar", headers={**_enc(cookie), **enc})


async def _mover(app, cookie, turno_id, inicio=None, slug="sol", cuerpo=None, **kw):
    if cuerpo is None:
        cuerpo = {"inicio": _iso(inicio or LUNES_11)}
    return await http(app).post(f"/negocios/{slug}/reservas/{turno_id}/mover", json=cuerpo, headers=_enc(cookie), **kw)


async def _huecos(app, cookie, turno_id, desde="2026-11-09", hasta="2026-11-09", slug="sol"):
    return await http(app).get(
        f"/negocios/{slug}/reservas/{turno_id}/huecos", params={"desde": desde, "hasta": hasta}, headers=cookie
    )


def _instantanea(pool):
    reservas = pool.conn.reservas
    return copy.deepcopy(reservas.bookings), len(reservas.outbox), len(_de_turnos(pool))


def _sin_cambios(pool, antes):
    """Lo que había antes sigue igual: ni turnos modificados ni avisos ni auditoría."""
    assert _instantanea(pool) == antes


def _de_turnos(pool) -> list[dict]:
    """Las filas de auditoría de los turnos (la sesión de la prueba dejó las suyas al entrar)."""
    return [a for a in pool.conn.acceso.auditoria if a["entidad"] == "bookings"]


def _instante(aviso: dict) -> datetime:
    return datetime.fromisoformat(aviso["params"]["inicio"])


def _acciones(pool) -> list[str]:
    return [a["accion"] for a in _de_turnos(pool)]


# --- Cancelar ------------------------------------------------------------------------------------------------------


async def test_cancelar_cancela_el_turno_avisa_al_cliente_y_al_negocio_y_audita_con_la_persona_como_actor():
    app, pool, cookie, turno = await _con_turno()
    r = await _cancelar(app, cookie, turno)
    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert set(cuerpo) == {"id", "codigo", "estado", "inicio", "fin"}
    assert cuerpo["codigo"] == "K7M4"
    assert (cuerpo["id"], cuerpo["estado"]) == (str(turno), "cancelled")
    assert cuerpo["inicio"].startswith("2026-11-09T10:00:00") and cuerpo["fin"].startswith("2026-11-09T10:30:00")
    assert _booking(pool, turno)["status"] == "cancelled"
    avisos = [(f["destino"], f["template"], f["params"]["booking_id"]) for f in pool.conn.reservas.outbox]
    assert avisos == [
        ("cliente", "turno_cancelado", str(turno)),
        ("negocio", "aviso_negocio_cancelacion", str(turno)),
        ("negocio", "sincronizacion_calendar", str(turno)),
    ]
    assert pool.conn.reservas.outbox[0]["end_customer_id"] == _ficha(pool)
    sincronizacion = pool.conn.reservas.outbox[2]
    # Con margen, por si la creación del evento seguía en camino.
    assert sincronizacion["params"] == {"booking_id": str(turno)} and sincronizacion["demora"] == 60
    (auditoria,) = _de_turnos(pool)
    assert auditoria["accion"] == "booking_cancelled_by_customer" and auditoria["entidad"] == "bookings"
    assert auditoria["actor"] == str(_ficha(pool)) and auditoria["tenant"] == str(TENANT_A)
    assert auditoria["metadata"]["canal"] == "web"


async def test_se_puede_cancelar_un_pedido_pendiente_de_aprobacion():
    app, pool, cookie, turno = await _con_turno(modo="approval", estado="pending")
    assert (await _cancelar(app, cookie, turno)).status_code == 200
    assert _booking(pool, turno)["status"] == "cancelled"
    # un pendiente nunca estuvo en el calendario: no hay nada que sincronizar
    assert "sincronizacion_calendar" not in str(pool.conn.reservas.outbox)


async def test_si_falla_encolar_la_sincronizacion_se_deshace_la_cancelacion():
    app, pool, cookie, turno = await _con_turno()
    pool.conn.reservas.plantillas_que_fallan.add("sincronizacion_calendar")
    antes = _instantanea(pool)
    r = await _cancelar(app, cookie, turno)
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "base_no_disponible"
    _sin_cambios(pool, antes)
    assert _booking(pool, turno)["status"] == "confirmed"


async def test_cancelar_sin_sesion_es_401_y_borra_la_cookie_antes_de_mirar_el_id():
    app, pool, _, turno = await _con_turno()
    antes = _instantanea(pool)
    for id_ in (str(turno), "no-es-un-id", "x" * 300):
        r = await _cancelar(app, {}, id_)
        assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
        assert "Max-Age=0" in r.headers["set-cookie"]
    _sin_cambios(pool, antes)


async def test_una_sesion_revocada_no_cancela():
    app, pool, cookie, turno = await _con_turno()
    assert (await http(app).post("/negocios/sol/sesion/cerrar", headers=_enc(cookie))).status_code == 200
    antes = _instantanea(pool)
    assert (await _cancelar(app, cookie, turno)).status_code == 401
    _sin_cambios(pool, antes)


async def test_cancelar_exige_el_origen_propio():
    app, pool, cookie, turno = await _con_turno()
    r = await http(app).post(f"/negocios/sol/reservas/{turno}/cancelar", headers=cookie)
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "origen_no_permitido"
    assert _booking(pool, turno)["status"] == "confirmed"


async def test_un_turno_ajeno_inexistente_o_con_id_invalido_dan_la_misma_respuesta_y_no_se_toca_nada():
    app, pool, cookie, _ = await _con_turno()
    otra_ficha = pool.conn.reservas.crear_ficha_ajena(TENANT_A, nombre="Beto", telefono="+5491100000000")
    ajeno = pool.conn.reservas.agregar_turno(TENANT_A, otra_ficha, SERVICIO_1, PROFESIONAL_1, LUNES_12)["id"]
    en_otro_negocio = pool.conn.reservas.agregar_turno(TENANT_B, otra_ficha, SERVICIO_1, PROFESIONAL_1, LUNES_12)["id"]
    antes = _instantanea(pool)
    respuestas = [
        await _cancelar(app, cookie, id_)
        for id_ in (ajeno, en_otro_negocio, uuid.uuid4(), "no-es-un-id", str(uuid.uuid4()).upper(), "x" * 300)
    ]
    assert {r.status_code for r in respuestas} == {404}
    assert len({r.text for r in respuestas}) == 1
    assert respuestas[0].json()["detail"]["codigo"] == "no_encontrado"
    assert str(ajeno) not in respuestas[0].text
    _sin_cambios(pool, antes)


async def test_la_sesion_de_otra_persona_del_mismo_negocio_no_cancela_mi_turno():
    app, pool, cookie_ana, turno = await _con_turno()
    cookie_beto = await _entrar(app, email=OTRO_EMAIL)
    antes = _instantanea(pool)
    r = await _cancelar(app, cookie_beto, turno)
    assert r.status_code == 404 and r.json()["detail"]["codigo"] == "no_encontrado"
    _sin_cambios(pool, antes)
    assert (await _cancelar(app, cookie_ana, turno)).status_code == 200


async def test_la_sesion_de_otro_negocio_no_cancela_el_turno_de_este():
    app, pool, _, turno = await _con_turno()
    cookie_b = await _entrar(app, slug="luna", tenant=TENANT_B, email=OTRO_EMAIL)
    antes = _instantanea(pool)
    # Con el negocio de la sesión: el turno de A no existe en B.
    r = await _cancelar(app, cookie_b, turno, slug="luna")
    assert r.status_code == 404 and r.json()["detail"]["codigo"] == "no_encontrado"
    # Con el negocio del turno: la sesión de B no vale en A.
    r = await _cancelar(app, cookie_b, turno, slug="sol")
    assert r.status_code == 401
    _sin_cambios(pool, antes)


async def test_pasado_el_plazo_es_409_fuera_de_plazo_con_las_horas_y_no_se_toca_nada():
    app, pool, cookie, turno = await _con_turno(inicio=AHORA + timedelta(hours=1))
    antes = _instantanea(pool)
    r = await _cancelar(app, cookie, turno)
    assert r.status_code == 409
    detalle = r.json()["detail"]
    assert (detalle["codigo"], detalle["horas_plazo"]) == ("fuera_de_plazo", 2)
    _sin_cambios(pool, antes)


async def test_justo_en_el_plazo_todavia_se_puede_cancelar_y_el_plazo_sale_de_los_ajustes_del_negocio():
    app, pool, cookie, turno = await _con_turno(inicio=AHORA + timedelta(hours=2))
    assert (await _cancelar(app, cookie, turno)).status_code == 200
    app, pool, cookie, turno = await _con_turno(inicio=AHORA + timedelta(hours=30))
    pool.conn.reservas.settings[TENANT_A] = {"cancelacion_plazo_horas": "48"}
    r = await _cancelar(app, cookie, turno)
    assert r.status_code == 409 and r.json()["detail"]["horas_plazo"] == 48


async def test_un_turno_que_ya_paso_no_se_cancela():
    app, pool, cookie, turno = await _con_turno(inicio=AHORA - timedelta(hours=2))
    antes = _instantanea(pool)
    r = await _cancelar(app, cookie, turno)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "fuera_de_plazo"
    _sin_cambios(pool, antes)


@pytest.mark.parametrize("estado", ["cancelled", "completed", "no_show"])
async def test_un_turno_que_no_esta_vigente_no_se_cancela(estado):
    app, pool, cookie, turno = await _con_turno(estado=estado)
    antes = _instantanea(pool)
    r = await _cancelar(app, cookie, turno)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "turno_no_modificable"
    _sin_cambios(pool, antes)


async def test_un_pedido_pendiente_ya_vencido_no_se_cancela():
    app, pool, cookie, turno = await _con_turno(modo="approval", estado="pending")
    _booking(pool, turno)["pending_expires_at"] = AHORA - UNA_HORA
    r = await _cancelar(app, cookie, turno)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "turno_no_modificable"


async def test_el_doble_clic_en_cancelar_cancela_una_sola_vez_y_avisa_una_sola_vez():
    app, pool, cookie, turno = await _con_turno()
    primera = await _cancelar(app, cookie, turno)
    segunda = await _cancelar(app, cookie, turno)
    assert (primera.status_code, segunda.status_code) == (200, 409)
    assert segunda.json()["detail"]["codigo"] == "turno_no_modificable"
    assert len(pool.conn.reservas.outbox) == 3 and _acciones(pool) == ["booking_cancelled_by_customer"]


async def test_un_deadlock_que_persiste_es_503_para_reintentar_y_no_deja_nada():
    app, pool, cookie, turno = await _con_turno()
    pool.conn.reservas.fallas[" set status = 'cancelled'"] = "40P01"
    antes = _instantanea(pool)
    r = await _cancelar(app, cookie, turno)
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "operacion_para_reintentar"
    assert r.headers["retry-after"] == "1"
    _sin_cambios(pool, antes)


async def test_si_falla_el_aviso_se_deshace_la_cancelacion_con_su_auditoria():
    app, pool, cookie, turno = await _con_turno()
    pool.conn.reservas.fallas["encolar_aviso_negocio"] = CONEXION_CAIDA
    antes = _instantanea(pool)
    r = await _cancelar(app, cookie, turno)
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "base_no_disponible"
    _sin_cambios(pool, antes)
    assert _booking(pool, turno)["status"] == "confirmed"


# --- Mover ---------------------------------------------------------------------------------------------------------


async def test_mover_sin_aprobacion_mueve_directo_avisa_y_audita():
    app, pool, cookie, turno = await _con_turno()
    r = await _mover(app, cookie, turno, LUNES_12)
    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert set(cuerpo) == {
        "id",
        "codigo",
        "resultado",
        "inicio",
        "fin",
        "inicio_propuesto",
        "fin_propuesto",
        "cambio_vence_en",
    }
    assert cuerpo["codigo"] == "K7M4"
    assert (cuerpo["id"], cuerpo["resultado"]) == (str(turno), "movido")
    assert cuerpo["inicio"].startswith("2026-11-09T12:00:00") and cuerpo["fin"].startswith("2026-11-09T12:30:00")
    assert cuerpo["inicio_propuesto"] is None and cuerpo["cambio_vence_en"] is None
    movido = _booking(pool, turno)
    assert (movido["inicio"], movido["fin"]) == (LUNES_12, LUNES_12 + timedelta(minutes=30))
    avisos = [(f["destino"], f["template"]) for f in pool.conn.reservas.outbox]
    assert avisos == [
        ("cliente", "turno_movido"),
        ("negocio", "aviso_negocio_movimiento"),
        ("negocio", "sincronizacion_calendar"),
    ]
    assert [_instante(f) for f in pool.conn.reservas.outbox[:2]] == [LUNES_12, LUNES_12]
    assert pool.conn.reservas.outbox[2]["params"] == {"booking_id": str(turno)}
    (auditoria,) = _de_turnos(pool)
    assert auditoria["accion"] == "booking_moved_by_customer" and auditoria["actor"] == str(_ficha(pool))
    assert auditoria["metadata"]["canal"] == "web"


async def test_mover_un_turno_confirmado_de_un_servicio_con_aprobacion_deja_el_original_y_pide_el_cambio():
    app, pool, cookie, turno = await _con_turno(modo="approval")
    r = await _mover(app, cookie, turno, LUNES_12)
    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert cuerpo["resultado"] == "pendiente_de_aprobacion"
    assert cuerpo["inicio"].startswith("2026-11-09T10:00:00")  # el horario vigente sigue siendo el original
    assert cuerpo["inicio_propuesto"].startswith("2026-11-09T12:00:00")
    assert cuerpo["fin_propuesto"].startswith("2026-11-09T12:30:00")
    assert cuerpo["cambio_vence_en"] is not None
    reservado = _booking(pool, turno)
    assert (reservado["status"], reservado["inicio"]) == ("confirmed", LUNES_10)
    assert reservado["starts_at_propuesto"] == LUNES_12 and reservado["cambio_pendiente_expira_at"] is not None
    # Solo el negocio tiene algo que decidir: el cliente ya lo ve en la respuesta.
    assert [(f["destino"], f["template"], _instante(f)) for f in pool.conn.reservas.outbox] == [
        ("negocio", "aviso_negocio_aprobacion", LUNES_12)
    ]
    assert _acciones(pool) == ["booking_move_requested"]


async def test_un_pedido_pendiente_se_mueve_directo_aunque_el_servicio_pida_aprobacion():
    app, pool, cookie, turno = await _con_turno(modo="approval", estado="pending")
    r = await _mover(app, cookie, turno, LUNES_12)
    assert r.status_code == 200 and r.json()["resultado"] == "movido"
    assert _booking(pool, turno)["inicio"] == LUNES_12
    # un pendiente nunca estuvo en el calendario: moverlo no encola nada para Calendar
    assert "sincronizacion_calendar" not in str(pool.conn.reservas.outbox)


async def test_si_falla_encolar_la_sincronizacion_se_deshace_el_movimiento():
    app, pool, cookie, turno = await _con_turno()
    pool.conn.reservas.plantillas_que_fallan.add("sincronizacion_calendar")
    antes = _instantanea(pool)
    r = await _mover(app, cookie, turno, LUNES_12)
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "base_no_disponible"
    _sin_cambios(pool, antes)
    assert _booking(pool, turno)["inicio"] == LUNES_10


async def test_mover_a_un_horario_ocupado_es_409_y_no_deja_avisos_ni_auditoria():
    app, pool, cookie, turno = await _con_turno()
    otra = pool.conn.reservas.crear_ficha_ajena(TENANT_A, nombre="Beto", telefono="+5491100000000")
    pool.conn.reservas.agregar_turno(TENANT_A, otra, SERVICIO_1, PROFESIONAL_1, LUNES_12)
    antes = _instantanea(pool)
    r = await _mover(app, cookie, turno, LUNES_12)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "horario_ocupado"
    _sin_cambios(pool, antes)
    assert _booking(pool, turno)["inicio"] == LUNES_10


async def test_mover_a_un_horario_que_otro_pidio_cambiar_tambien_es_horario_ocupado():
    app, pool, cookie, turno = await _con_turno(modo="approval")
    otra = pool.conn.reservas.crear_ficha_ajena(TENANT_A, nombre="Beto", telefono="+5491100000000")
    ajeno = pool.conn.reservas.agregar_turno(TENANT_A, otra, SERVICIO_1, PROFESIONAL_1, LUNES_11 + UNA_HORA * 3)
    ajeno["starts_at_propuesto"], ajeno["ends_at_propuesto"] = LUNES_12, LUNES_12 + timedelta(minutes=30)
    ajeno["cambio_pendiente_expira_at"] = AHORA + UNA_HORA
    r = await _mover(app, cookie, turno, LUNES_12)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "horario_ocupado"


async def test_el_propio_turno_no_cuenta_como_ocupado_al_moverlo_a_un_horario_que_se_solapa_con_el_actual():
    app, pool, cookie, turno = await _con_turno()
    r = await _mover(app, cookie, turno, LUNES_10 + timedelta(minutes=15))
    assert r.status_code == 200 and r.json()["resultado"] == "movido"
    assert _booking(pool, turno)["inicio"] == LUNES_10 + timedelta(minutes=15)


async def test_mover_libera_un_pendiente_vencido_que_estorba_y_le_avisa_a_su_dueno():
    app, pool, cookie, turno = await _con_turno()
    dueno = pool.conn.reservas.crear_ficha_ajena(TENANT_A, nombre="Beto", telefono="+5491100000000")
    vencido = pool.conn.reservas.agregar_turno(
        TENANT_A, dueno, SERVICIO_1, PROFESIONAL_1, LUNES_12, status="pending", vence=AHORA - UNA_HORA
    )
    pool.conn.reservas.canales_extra[dueno] = ["email"]
    r = await _mover(app, cookie, turno, LUNES_12)
    assert r.status_code == 200, r.text
    assert _booking(pool, vencido["id"])["status"] == "cancelled"
    plantillas = {(f["destino"], f["template"], f["end_customer_id"]) for f in pool.conn.reservas.outbox}
    assert ("cliente", "turno_vencido", dueno) in plantillas
    assert "booking_pending_released_on_move" in _acciones(pool)


async def test_mover_al_mismo_horario_es_422_sin_cambios():
    app, pool, cookie, turno = await _con_turno()
    antes = _instantanea(pool)
    r = await _mover(app, cookie, turno, LUNES_10)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "horario_sin_cambios"
    _sin_cambios(pool, antes)


async def test_mover_un_turno_de_ida_y_vuelta_tiene_un_tope_y_lo_rechazado_no_deja_avisos():
    app, pool, cookie, turno = await _con_turno(modo="auto")
    tope = MAX_MOVIMIENTOS_POR_TURNO
    for i in range(tope):
        assert (await _mover(app, cookie, turno, LUNES_11 if i % 2 == 0 else LUNES_10)).status_code == 200
    avisos, auditoria = len(pool.conn.reservas.outbox), len(_de_turnos(pool))
    antes = _instantanea(pool)
    for _ in range(5):  # insistir no cambia nada
        r = await _mover(app, cookie, turno, LUNES_12)
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["codigo"] == "demasiados_cambios"
        assert r.json()["detail"]["motivo"] == "turno"
        assert "este turno ya se movió" in r.json()["detail"]["mensaje"].lower()
        assert "Retry-After" not in r.headers and "retry-after" not in r.headers
    assert (len(pool.conn.reservas.outbox), len(_de_turnos(pool))) == (avisos, auditoria)
    _sin_cambios(pool, antes)
    assert not any(f["template"] == "sincronizacion_calendar" for f in pool.conn.reservas.outbox[avisos:])


async def test_el_tope_de_movimientos_tambien_corta_los_pedidos_de_cambio_a_aprobacion():
    app, pool, cookie, turno = await _con_turno(modo="approval")
    _booking(pool, turno)["movimientos_cliente"] = MAX_MOVIMIENTOS_POR_TURNO
    antes = _instantanea(pool)
    r = await _mover(app, cookie, turno, LUNES_12)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "demasiados_cambios"
    assert r.json()["detail"]["motivo"] == "turno"
    _sin_cambios(pool, antes)


async def test_cada_movimiento_exitoso_cuenta_y_uno_rechazado_por_otro_motivo_no():
    app, pool, cookie, turno = await _con_turno(modo="auto")
    assert (await _mover(app, cookie, turno, LUNES_11)).status_code == 200
    assert _booking(pool, turno)["movimientos_cliente"] == 1
    assert (await _mover(app, cookie, turno, LUNES_11)).status_code == 422  # el mismo horario
    assert _booking(pool, turno)["movimientos_cliente"] == 1


async def test_el_tope_por_cliente_suma_sus_turnos_y_no_alcanza_a_otros_clientes():
    app, pool, cookie, turno = await _con_turno(modo="auto")
    ficha = _ficha(pool)
    reservas = pool.conn.reservas
    for dia in range(3):  # tres turnos más del mismo cliente, cada uno ya con el máximo de movimientos del turno
        otro = reservas.agregar_turno(
            TENANT_A, ficha, SERVICIO_1, PROFESIONAL_1, LUNES_10 + timedelta(days=dia + 1), status="confirmed"
        )
        otro["movimientos_cliente"] = MAX_MOVIMIENTOS_POR_TURNO
    ya_hechos = 3 * MAX_MOVIMIENTOS_POR_TURNO
    _booking(pool, turno)["movimientos_cliente"] = MAX_MOVIMIENTOS_POR_CLIENTE - ya_hechos - 1
    assert (await _mover(app, cookie, turno, LUNES_11)).status_code == 200  # el último permitido
    antes = _instantanea(pool)
    r = await _mover(app, cookie, turno, LUNES_12)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "demasiados_cambios"
    assert r.json()["detail"]["motivo"] == "cliente"
    assert "para tus turnos" in r.json()["detail"]["mensaje"]
    _sin_cambios(pool, antes)
    # otra persona, en el mismo negocio, sigue pudiendo mover
    app_b, pool_b, cookie_b, turno_b = await _con_turno(modo="auto", email=OTRO_EMAIL)
    assert (await _mover(app_b, cookie_b, turno_b, LUNES_11)).status_code == 200


async def test_los_movimientos_de_turnos_ya_pasados_no_gastan_el_tope_del_cliente():
    app, pool, cookie, turno = await _con_turno(modo="auto")
    pasado = pool.conn.reservas.agregar_turno(
        TENANT_A, _ficha(pool), SERVICIO_1, PROFESIONAL_1, AHORA - timedelta(days=30), status="confirmed"
    )
    pasado["movimientos_cliente"] = MAX_MOVIMIENTOS_POR_CLIENTE  # un cliente habitual con mucho historial
    assert (await _mover(app, cookie, turno, LUNES_11)).status_code == 200


async def test_los_movimientos_de_turnos_cancelados_no_gastan_el_tope_del_cliente():
    app, pool, cookie, turno = await _con_turno(modo="auto")
    cancelado = pool.conn.reservas.agregar_turno(
        TENANT_A, _ficha(pool), SERVICIO_1, PROFESIONAL_1, LUNES_10 + timedelta(days=1), status="cancelled"
    )
    cancelado["movimientos_cliente"] = MAX_MOVIMIENTOS_POR_CLIENTE
    assert (await _mover(app, cookie, turno, LUNES_11)).status_code == 200


async def test_el_doble_clic_en_mover_mueve_una_sola_vez():
    app, pool, cookie, turno = await _con_turno()
    primera = await _mover(app, cookie, turno, LUNES_12)
    segunda = await _mover(app, cookie, turno, LUNES_12)
    assert (primera.status_code, segunda.status_code) == (200, 422)
    assert segunda.json()["detail"]["codigo"] == "horario_sin_cambios"
    assert len(pool.conn.reservas.outbox) == 3 and _acciones(pool) == ["booking_moved_by_customer"]


async def test_pedir_dos_veces_el_cambio_a_aprobar_es_409_cambio_ya_pendiente():
    app, pool, cookie, turno = await _con_turno(modo="approval")
    assert (await _mover(app, cookie, turno, LUNES_12)).status_code == 200
    r = await _mover(app, cookie, turno, LUNES_11)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "cambio_ya_pendiente"
    assert len(pool.conn.reservas.outbox) == 1 and _acciones(pool) == ["booking_move_requested"]
    assert _booking(pool, turno)["starts_at_propuesto"] == LUNES_12


async def test_mover_un_turno_que_esta_fuera_del_plazo_es_409_con_las_horas():
    app, pool, cookie, turno = await _con_turno(inicio=AHORA + timedelta(hours=1))
    antes = _instantanea(pool)
    r = await _mover(app, cookie, turno, LUNES_12)
    assert r.status_code == 409
    assert (r.json()["detail"]["codigo"], r.json()["detail"]["horas_plazo"]) == ("fuera_de_plazo", 2)
    _sin_cambios(pool, antes)


async def test_mover_un_turno_cancelado_es_409():
    app, pool, cookie, turno = await _con_turno(estado="cancelled")
    r = await _mover(app, cookie, turno, LUNES_12)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "turno_no_modificable"


async def test_mover_al_pasado_o_sin_la_anticipacion_del_negocio_es_422():
    app, pool, cookie, turno = await _con_turno()
    antes = _instantanea(pool)
    r = await _mover(app, cookie, turno, AHORA - UNA_HORA)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "horario_pasado"
    r = await _mover(app, cookie, turno, AHORA + timedelta(minutes=10))
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "anticipacion_insuficiente"
    pool.conn.reservas.settings[TENANT_A] = {"booking_min_notice_minutes": "0"}
    _sin_cambios(pool, antes)


async def test_mover_mas_alla_de_lo_que_el_negocio_deja_reservar_es_422_sin_tocar_la_base():
    app, pool, cookie, turno = await _con_turno()
    antes = _instantanea(pool)
    r = await _mover(app, cookie, turno, AHORA + timedelta(days=200))
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "fecha_fuera_de_rango"
    _sin_cambios(pool, antes)


@pytest.mark.parametrize(
    "inicio",
    [
        "mañana a las diez",
        "2026-11-09T12:00:00",  # sin zona horaria
        "9999-12-31T23:59:59-03:00",  # su equivalente local no existe
        "0001-01-01T00:00:00+03:00",
        "2026-13-45T99:00:00-03:00",
    ],
)
async def test_un_inicio_invalido_es_422_y_no_se_repite_en_la_respuesta(inicio):
    app, pool, cookie, turno = await _con_turno()
    antes = _instantanea(pool)
    r = await _mover(app, cookie, turno, cuerpo={"inicio": inicio})
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "inicio_invalido"
    assert inicio not in r.text
    _sin_cambios(pool, antes)


@pytest.mark.parametrize(
    "cuerpo",
    [
        {},
        {"inicio": 5},
        {"inicio": None},
        {"inicio": "x" * 100},
        {"inicio": "2026-11-09T12:00:00-03:00", "otro": 1},
        [],
    ],
)
async def test_un_cuerpo_invalido_es_422_parametros_invalidos_y_no_se_repite(cuerpo):
    app, pool, cookie, turno = await _con_turno()
    antes = _instantanea(pool)
    r = await _mover(app, cookie, turno, cuerpo=cuerpo)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "parametros_invalidos"
    assert "x" * 100 not in r.text
    _sin_cambios(pool, antes)


async def test_un_cuerpo_que_no_es_json_es_422_y_sin_sesion_igual_es_401():
    app, pool, cookie, turno = await _con_turno()
    url = f"/negocios/sol/reservas/{turno}/mover"
    r = await http(app).post(url, content=b"{no es json", headers=_enc(cookie))
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "parametros_invalidos"
    r = await http(app).post(url, content=b"{no es json", headers=_encabezados())
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
    r = await _mover(app, {}, turno, cuerpo={"inicio": 5})
    assert r.status_code == 401


async def test_mover_sin_sesion_o_con_otra_sesion_no_toca_el_turno():
    app, pool, cookie_ana, turno = await _con_turno()
    cookie_beto = await _entrar(app, email=OTRO_EMAIL)
    cookie_b = await _entrar(app, slug="luna", tenant=TENANT_B, email="otra@ejemplo.test")
    antes = _instantanea(pool)
    assert (await _mover(app, {}, turno)).status_code == 401
    assert (await _mover(app, cookie_beto, turno)).status_code == 404
    assert (await _mover(app, cookie_b, turno, slug="luna")).status_code == 404
    assert (await _mover(app, cookie_b, turno, slug="sol")).status_code == 401
    assert (await _mover(app, cookie_ana, uuid.uuid4())).status_code == 404
    assert (await _mover(app, cookie_ana, "no-es-un-id")).status_code == 404
    _sin_cambios(pool, antes)


async def test_mover_exige_el_origen_propio():
    app, pool, cookie, turno = await _con_turno()
    r = await http(app).post(f"/negocios/sol/reservas/{turno}/mover", json={"inicio": _iso(LUNES_12)}, headers=cookie)
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "origen_no_permitido"


async def test_un_choque_de_serializacion_que_persiste_es_503_y_no_deja_nada():
    app, pool, cookie, turno = await _con_turno()
    pool.conn.reservas.fallas["set time_range"] = "40001"
    antes = _instantanea(pool)
    r = await _mover(app, cookie, turno, LUNES_12)
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "operacion_para_reintentar"
    _sin_cambios(pool, antes)


async def test_si_falla_el_aviso_se_deshace_el_movimiento_con_su_auditoria():
    app, pool, cookie, turno = await _con_turno()
    pool.conn.reservas.fallas["public.enqueue_notification"] = CONEXION_CAIDA
    antes = _instantanea(pool)
    r = await _mover(app, cookie, turno, LUNES_12)
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "base_no_disponible"
    _sin_cambios(pool, antes)
    assert _booking(pool, turno)["inicio"] == LUNES_10


# --- Horarios para mover -------------------------------------------------------------------------------------------


def _inicios(r) -> list[str]:
    return [h["inicio"][11:16] for h in r.json()["huecos"]]


async def test_los_horarios_para_mover_no_cuentan_el_propio_turno_y_no_ofrecen_el_actual():
    app, pool, cookie, turno = await _con_turno()
    otra = pool.conn.reservas.crear_ficha_ajena(TENANT_A, nombre="Beto", telefono="+5491100000000")
    pool.conn.reservas.agregar_turno(TENANT_A, otra, SERVICIO_1, PROFESIONAL_1, LUNES_12)
    r = await _huecos(app, cookie, turno)
    assert r.status_code == 200, r.text
    horarios = _inicios(r)
    assert "10:00" not in horarios  # el horario actual no es un cambio
    assert "10:30" in horarios and "09:45" in horarios  # solapados con el actual: el propio turno no ocupa
    assert "12:00" not in horarios and "11:45" not in horarios  # el de otra persona sí ocupa
    assert set(r.json()) == {"zona_horaria", "huecos", "limite_alcanzado", "ultima_fecha"} and "Beto" not in r.text
    assert r.json()["limite_alcanzado"] is False and r.json()["ultima_fecha"] == "2027-01-31"


async def test_con_el_tope_del_turno_agotado_no_se_ofrece_ningun_horario():
    app, pool, cookie, turno = await _con_turno()
    _booking(pool, turno)["movimientos_cliente"] = MAX_MOVIMIENTOS_POR_TURNO
    r = await _huecos(app, cookie, turno)
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["codigo"] == "demasiados_cambios" and r.json()["detail"]["motivo"] == "turno"
    assert "huecos" not in r.json()


async def test_con_el_tope_del_cliente_agotado_no_se_ofrece_ningun_horario():
    app, pool, cookie, turno = await _con_turno()
    ficha = _ficha(pool)
    otro = pool.conn.reservas.agregar_turno(TENANT_A, ficha, SERVICIO_1, PROFESIONAL_1, LUNES_12, status="confirmed")
    otro["movimientos_cliente"] = MAX_MOVIMIENTOS_POR_CLIENTE
    r = await _huecos(app, cookie, turno)
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["codigo"] == "demasiados_cambios" and r.json()["detail"]["motivo"] == "cliente"


async def test_con_movimientos_por_debajo_del_tope_se_siguen_ofreciendo_horarios():
    app, pool, cookie, turno = await _con_turno()
    _booking(pool, turno)["movimientos_cliente"] = MAX_MOVIMIENTOS_POR_TURNO - 1
    r = await _huecos(app, cookie, turno)
    assert r.status_code == 200 and _inicios(r)


async def test_los_horarios_para_mover_exigen_sesion_y_que_el_turno_sea_propio():
    app, pool, cookie, turno = await _con_turno()
    cookie_beto = await _entrar(app, email=OTRO_EMAIL)
    sin = await _huecos(app, {}, turno)
    assert sin.status_code == 401 and "Max-Age=0" in sin.headers["set-cookie"]
    ajeno = await _huecos(app, cookie_beto, turno)
    inexistente = await _huecos(app, cookie_beto, uuid.uuid4())
    invalido = await _huecos(app, cookie_beto, "no-es-un-id")
    assert {ajeno.status_code, inexistente.status_code, invalido.status_code} == {404}
    assert len({ajeno.text, inexistente.text, invalido.text}) == 1
    cookie_b = await _entrar(app, slug="luna", tenant=TENANT_B, email="otra@ejemplo.test")
    assert (await _huecos(app, cookie_b, turno, slug="luna")).status_code == 404
    assert (await _huecos(app, cookie_b, turno, slug="sol")).status_code == 401


# El último día consultable es hoy + 90 días: con el reloj de prueba, el 31 de enero de 2027.


async def test_los_horarios_para_mover_que_empiezan_despues_del_limite_son_vacios_con_limite_alcanzado():
    app, _, cookie, turno = await _con_turno()
    for dia in ("2027-02-01", "9999-12-31"):
        r = await _huecos(app, cookie, turno, desde=dia, hasta=dia)
        assert r.status_code == 200, r.text
        assert r.json()["huecos"] == []
        assert r.json()["limite_alcanzado"] is True and r.json()["ultima_fecha"] == "2027-01-31"


async def test_los_horarios_para_mover_fuera_del_limite_siguen_exigiendo_un_turno_propio():
    app, _, cookie, turno = await _con_turno()
    cookie_beto = await _entrar(app, email=OTRO_EMAIL)
    r = await _huecos(app, cookie_beto, turno, desde="2027-02-01", hasta="2027-02-01")
    assert r.status_code == 404 and r.json()["detail"]["codigo"] == "no_encontrado"
    r = await _huecos(app, {}, turno, desde="2027-02-01", hasta="2027-02-01")
    assert r.status_code == 401


async def test_los_horarios_para_mover_que_empiezan_dentro_y_terminan_fuera_se_recortan_al_limite():
    app, _, cookie, turno = await _con_turno()
    r = await _huecos(app, cookie, turno, desde="2027-01-30", hasta="2027-02-05")
    assert r.status_code == 200, r.text
    assert all(h["inicio"][:10] <= "2027-01-31" for h in r.json()["huecos"])
    assert r.json()["limite_alcanzado"] is True and r.json()["ultima_fecha"] == "2027-01-31"


async def test_los_horarios_para_mover_justo_en_el_limite_se_aceptan_y_avisan_el_limite():
    app, _, cookie, turno = await _con_turno()
    r = await _huecos(app, cookie, turno, desde="2027-01-31", hasta="2027-01-31")
    assert r.status_code == 200, r.text
    assert r.json()["limite_alcanzado"] is True and r.json()["ultima_fecha"] == "2027-01-31"


async def test_los_horarios_para_mover_un_dia_antes_del_limite_no_lo_alcanzan():
    app, _, cookie, turno = await _con_turno()
    r = await _huecos(app, cookie, turno, desde="2027-01-30", hasta="2027-01-30")
    assert r.status_code == 200, r.text
    assert r.json()["limite_alcanzado"] is False and r.json()["ultima_fecha"] == "2027-01-31"


async def test_sin_sesion_los_parametros_invalidos_tambien_son_401():
    app, _, _, turno = await _con_turno()
    r = await http(app).get(f"/negocios/sol/reservas/{turno}/huecos", params={"desde": "x" * 80})
    assert r.status_code == 401


@pytest.mark.parametrize(
    ("desde", "hasta", "codigo"),
    [
        ("mañana", "2026-11-09", "fecha_invalida"),
        ("2026-11-09", "2026-02-30", "fecha_invalida"),
        ("2026-11-09", "2026-11-08", "rango_invalido"),
        ("2026-11-01", "2026-11-09", "fecha_fuera_de_rango"),
        ("2026-11-09", "2027-03-01", "rango_demasiado_grande"),
        ("2026-11-09", "x" * 80, "fecha_invalida"),
    ],
)
async def test_los_horarios_para_mover_acotan_las_fechas(desde, hasta, codigo):
    app, _, cookie, turno = await _con_turno()
    r = await _huecos(app, cookie, turno, desde=desde, hasta=hasta)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == codigo
    assert "x" * 80 not in r.text and "mañana" not in r.text


async def test_los_horarios_para_mover_sin_fechas_son_422():
    app, _, cookie, turno = await _con_turno()
    r = await http(app).get(f"/negocios/sol/reservas/{turno}/huecos", headers=cookie)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "fecha_invalida"


async def test_no_se_ofrecen_horarios_para_un_turno_fuera_de_plazo_cancelado_o_con_un_cambio_pendiente():
    app, pool, cookie, turno = await _con_turno(inicio=AHORA + timedelta(hours=1))
    r = await _huecos(app, cookie, turno, desde="2026-11-02", hasta="2026-11-09")
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "fuera_de_plazo"
    app, pool, cookie, turno = await _con_turno(estado="cancelled")
    assert (await _huecos(app, cookie, turno)).json()["detail"]["codigo"] == "turno_no_modificable"
    app, pool, cookie, turno = await _con_turno(modo="approval")
    assert (await _mover(app, cookie, turno, LUNES_12)).status_code == 200
    r = await _huecos(app, cookie, turno)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "cambio_ya_pendiente"


# --- Un horario que el listado no ofrecería tampoco se acepta al confirmar -----------------------------------------

MARTES_10 = LUNES_10 + timedelta(days=1)  # el profesional de la prueba solo atiende los lunes


def _sin_agenda(pool):
    pass


def _bloqueo_del_profesional(pool):
    pool.conn.reservas.bloqueos.append((PROFESIONAL_1, LUNES_12, LUNES_12 + UNA_HORA))


def _bloqueo_del_local(pool):
    pool.conn.reservas.bloqueos.append((None, LUNES_12, LUNES_12 + UNA_HORA))


def _profesional_inactivo(pool):
    pool.conn.reservas.catalogo[(TENANT_A, PROFESIONAL_1, SERVICIO_1)]["profesional_activo"] = False


def _servicio_inactivo(pool):
    pool.conn.reservas.catalogo[(TENANT_A, PROFESIONAL_1, SERVICIO_1)]["activo"] = False


CASOS_FUERA_DE_AGENDA = [
    pytest.param(MARTES_10, _sin_agenda, id="dia_sin_agenda"),
    pytest.param(LUNES_10 - timedelta(hours=2), _sin_agenda, id="antes_del_horario_de_atencion"),
    pytest.param(LUNES_10 + timedelta(hours=8), _sin_agenda, id="despues_del_horario_de_atencion"),
    pytest.param(LUNES_12 + timedelta(minutes=30), _bloqueo_del_profesional, id="sobre_un_bloqueo_del_profesional"),
    pytest.param(LUNES_12, _bloqueo_del_local, id="sobre_un_bloqueo_de_todo_el_local"),
    pytest.param(LUNES_12 + timedelta(minutes=7), _sin_agenda, id="fuera_de_la_grilla"),
    pytest.param(LUNES_12, _profesional_inactivo, id="profesional_inactivo"),
    pytest.param(LUNES_12, _servicio_inactivo, id="servicio_inactivo"),
]


@pytest.mark.parametrize("modo", ["auto", "approval"])
@pytest.mark.parametrize(("inicio", "preparar"), CASOS_FUERA_DE_AGENDA)
async def test_mover_a_un_horario_que_el_listado_no_ofreceria_es_409_y_no_cambia_nada(modo, inicio, preparar):
    app, pool, cookie, turno = await _con_turno(modo=modo)
    preparar(pool)
    antes = _instantanea(pool)
    r = await _mover(app, cookie, turno, inicio)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "horario_ocupado"
    _sin_cambios(pool, antes)
    assert pool.conn.reservas.outbox == []
    reservado = _booking(pool, turno)
    assert (reservado["inicio"], reservado["starts_at_propuesto"]) == (LUNES_10, None)


@pytest.mark.parametrize("modo", ["auto", "approval"])
async def test_lo_que_el_listado_ofrece_se_acepta_al_confirmar(modo):
    app, pool, cookie, turno = await _con_turno(modo=modo)
    ofrecidos = (await _huecos(app, cookie, turno)).json()["huecos"]
    assert ofrecidos
    r = await _mover(app, cookie, turno, cuerpo={"inicio": ofrecidos[-1]["inicio"]})
    assert r.status_code == 200, r.text


async def test_los_errores_de_la_politica_no_quedan_tapados_por_el_horario_no_ofrecido():
    # Todos con un horario nuevo que el listado no ofrecería (un martes): manda el error de la política.
    app, pool, cookie, turno = await _con_turno(inicio=AHORA + timedelta(hours=1))
    assert (await _mover(app, cookie, turno, MARTES_10)).json()["detail"]["codigo"] == "fuera_de_plazo"
    app, pool, cookie, turno = await _con_turno(estado="cancelled")
    assert (await _mover(app, cookie, turno, MARTES_10)).json()["detail"]["codigo"] == "turno_no_modificable"
    app, pool, cookie, turno = await _con_turno(modo="approval")
    assert (await _mover(app, cookie, turno, LUNES_12)).status_code == 200
    assert (await _mover(app, cookie, turno, MARTES_10)).json()["detail"]["codigo"] == "cambio_ya_pendiente"
    app, pool, cookie, turno = await _con_turno()
    assert (await _mover(app, cookie, turno, LUNES_10)).json()["detail"]["codigo"] == "horario_sin_cambios"
    assert (await _mover(app, cookie, turno, AHORA - UNA_HORA)).json()["detail"]["codigo"] == "horario_pasado"
    r = await _mover(app, cookie, turno, AHORA + timedelta(minutes=10))
    assert r.json()["detail"]["codigo"] == "anticipacion_insuficiente"
    # Y un turno ajeno sigue siendo un 404.
    cookie_beto = await _entrar(app, email=OTRO_EMAIL)
    assert (await _mover(app, cookie_beto, turno, MARTES_10)).status_code == 404


# --- Lo que cambia entre la reserva y el movimiento: el listado y la confirmación coinciden -------------------------

MEDIA_HORA = timedelta(minutes=30)
UNA_HORA_DE_TURNO = 60
LUNES_17_30 = LUNES_10 + timedelta(hours=7, minutes=30)  # 17:30 en Buenos Aires: la agenda cierra a las 18:00
LUNES_17 = LUNES_10 + timedelta(hours=7)


def _duracion_del_servicio(pool, minutos):
    pool.conn.reservas.catalogo[(TENANT_A, PROFESIONAL_1, SERVICIO_1)]["duracion"] = minutos


async def _turno_de(duracion_turno, *, modo="auto", inicio=LUNES_10):
    """Un turno ya guardado con `duracion_turno` minutos (la que tenía el servicio al reservar)."""
    app, pool = _escenario()
    pool.conn.reservas.catalogo[(TENANT_A, PROFESIONAL_1, SERVICIO_1)]["modo"] = modo
    cookie = await _entrar(app)
    turno = pool.conn.reservas.agregar_turno(
        TENANT_A, _ficha(pool), SERVICIO_1, PROFESIONAL_1, inicio, duracion=duracion_turno
    )
    return app, pool, cookie, turno["id"]


def _como_instante(texto: str) -> datetime:
    return datetime.fromisoformat(texto)


async def _ofrecidos(app, cookie, turno) -> list[dict]:
    r = await _huecos(app, cookie, turno)
    assert r.status_code == 200, r.text
    return r.json()["huecos"]


async def _verificar_que_lo_ofrecido_se_acepta(duracion_turno, cambiar, *, modo="auto", muestras=6):
    """Para cada horario ofrecido (una muestra espaciada): se acepta al confirmar y el fin escrito es el ofrecido."""
    app, pool, cookie, turno = await _turno_de(duracion_turno, modo=modo)
    cambiar(pool)
    ofrecidos = await _ofrecidos(app, cookie, turno)
    assert ofrecidos
    paso = max(1, len(ofrecidos) // muestras)
    elegidos = ofrecidos[::paso] + [ofrecidos[-1]]
    for ofrecido in elegidos:
        app, pool, cookie, turno = await _turno_de(duracion_turno, modo=modo)
        cambiar(pool)
        r = await _mover(app, cookie, turno, cuerpo={"inicio": ofrecido["inicio"]})
        assert r.status_code == 200, (ofrecido, r.text)
        cuerpo = r.json()
        fin = cuerpo["fin"] if cuerpo["resultado"] == "movido" else cuerpo["fin_propuesto"]
        assert _como_instante(fin) == _como_instante(ofrecido["fin"])
        assert _como_instante(ofrecido["fin"]) - _como_instante(ofrecido["inicio"]) == timedelta(minutes=duracion_turno)
    return pool


async def test_si_la_duracion_del_servicio_aumento_se_ofrece_y_se_acepta_lo_que_dura_el_turno():
    pool = await _verificar_que_lo_ofrecido_se_acepta(30, lambda p: _duracion_del_servicio(p, 60))
    assert pool.conn.reservas.bookings  # el último movimiento quedó escrito


async def test_si_la_duracion_del_servicio_disminuyo_se_ofrece_y_se_acepta_lo_que_dura_el_turno():
    await _verificar_que_lo_ofrecido_se_acepta(UNA_HORA_DE_TURNO, lambda p: _duracion_del_servicio(p, 15))


@pytest.mark.parametrize("modo", ["approval", "deposit"])
async def test_si_cambio_el_modo_de_confirmacion_se_ofrece_y_se_acepta_igual_y_el_cambio_queda_pendiente(modo):
    def cambiar(pool):
        pool.conn.reservas.catalogo[(TENANT_A, PROFESIONAL_1, SERVICIO_1)]["modo"] = modo

    await _verificar_que_lo_ofrecido_se_acepta(30, cambiar, muestras=2)


async def test_si_el_servicio_aumento_el_turno_no_se_mueve_sobre_un_bloqueo_ni_pasado_el_cierre():
    app, pool, cookie, turno = await _turno_de(30)
    _duracion_del_servicio(pool, 60)
    pool.conn.reservas.bloqueos.append((None, LUNES_12 + MEDIA_HORA, LUNES_12 + UNA_HORA))
    horarios = {_como_instante(h["inicio"]) for h in await _ofrecidos(app, cookie, turno)}
    assert LUNES_12 in horarios and LUNES_12 + MEDIA_HORA not in horarios
    assert LUNES_17_30 in horarios  # termina a las 18:00 justo
    assert (await _mover(app, cookie, turno, LUNES_12 + MEDIA_HORA)).status_code == 409


async def test_si_el_servicio_disminuyo_el_turno_largo_no_se_mueve_sobre_un_bloqueo():
    app, pool, cookie, turno = await _turno_de(UNA_HORA_DE_TURNO)
    _duracion_del_servicio(pool, 15)
    pool.conn.reservas.bloqueos.append((PROFESIONAL_1, LUNES_12 + MEDIA_HORA, LUNES_12 + UNA_HORA))
    horarios = {_como_instante(h["inicio"]) for h in await _ofrecidos(app, cookie, turno)}
    # Un turno de una hora que empieza a las 12:00 pisaría el bloqueo de las 12:30: ni se ofrece ni se acepta.
    quince = timedelta(minutes=15)
    assert LUNES_12 not in horarios and LUNES_12 - quince not in horarios
    assert LUNES_12 - MEDIA_HORA in horarios  # termina justo cuando empieza el bloqueo
    antes = _instantanea(pool)
    for inicio in (LUNES_12, LUNES_12 - quince, LUNES_12 + MEDIA_HORA):
        r = await _mover(app, cookie, turno, inicio)
        assert r.status_code == 409 and r.json()["detail"]["codigo"] == "horario_ocupado", inicio
    _sin_cambios(pool, antes)


@pytest.mark.parametrize("modo", ["auto", "approval"])
async def test_si_el_servicio_disminuyo_el_turno_largo_no_se_mueve_pasado_el_cierre_de_la_agenda(modo):
    app, pool, cookie, turno = await _turno_de(UNA_HORA_DE_TURNO, modo=modo)
    _duracion_del_servicio(pool, 15)
    horarios = {_como_instante(h["inicio"]) for h in await _ofrecidos(app, cookie, turno)}
    assert LUNES_17 in horarios and LUNES_17_30 not in horarios  # 17:30 + 1 hora termina a las 18:30
    antes = _instantanea(pool)
    r = await _mover(app, cookie, turno, LUNES_17_30)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "horario_ocupado"
    _sin_cambios(pool, antes)
    assert (await _mover(app, cookie, turno, LUNES_17)).status_code == 200


async def test_si_el_profesional_dejo_de_dar_el_servicio_no_se_ofrece_nada_y_no_se_acepta_nada():
    app, pool, cookie, turno = await _turno_de(30)
    del pool.conn.reservas.catalogo[(TENANT_A, PROFESIONAL_1, SERVICIO_1)]
    assert await _ofrecidos(app, cookie, turno) == []
    r = await _mover(app, cookie, turno, LUNES_12)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "horario_ocupado"


async def test_con_reglas_de_agenda_nuevas_el_listado_y_la_confirmacion_siguen_a_las_reglas_de_hoy():

    def abrir_los_martes(pool):
        pool.conn.reservas.reglas[PROFESIONAL_1].append((2, time(9, 0), time(12, 0)))

    app, pool, cookie, turno = await _turno_de(30)
    abrir_los_martes(pool)
    martes = await _huecos(app, cookie, turno, desde="2026-11-10", hasta="2026-11-10")
    assert martes.json()["huecos"]
    r = await _mover(app, cookie, turno, cuerpo={"inicio": martes.json()["huecos"][0]["inicio"]})
    assert r.status_code == 200
    # Y si el profesional deja de atender los lunes, ni se ofrece ni se acepta.
    app, pool, cookie, turno = await _turno_de(30)
    pool.conn.reservas.reglas[PROFESIONAL_1].clear()
    assert await _ofrecidos(app, cookie, turno) == []
    assert (await _mover(app, cookie, turno, LUNES_12)).status_code == 409


async def test_con_otra_anticipacion_minima_el_listado_y_la_confirmacion_coinciden():
    app, pool, cookie, turno = await _turno_de(30)
    hoy = await _huecos(app, cookie, turno, desde="2026-11-02", hasta="2026-11-02")
    assert hoy.json()["huecos"]  # el lunes de hoy todavía tiene horarios por la tarde
    primero = hoy.json()["huecos"][0]["inicio"]
    pool.conn.reservas.settings[TENANT_A] = {"booking_min_notice_minutes": "1440"}
    assert (await _huecos(app, cookie, turno, desde="2026-11-02", hasta="2026-11-02")).json()["huecos"] == []
    r = await _mover(app, cookie, turno, cuerpo={"inicio": primero})
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "anticipacion_insuficiente"


# --- El cambio de horario pendiente, en el listado de los turnos propios ---------------------------------------------


async def _mis_turnos(app, cookie) -> list[dict]:
    r = await http(app).get("/negocios/sol/mis-turnos", headers=cookie)
    assert r.status_code == 200, r.text
    return r.json()["turnos"]


async def test_mis_turnos_informa_el_cambio_que_espera_la_aprobacion_del_negocio():
    app, pool, cookie, turno = await _con_turno(modo="approval")
    assert (await _mover(app, cookie, turno, LUNES_12)).status_code == 200
    [propio] = await _mis_turnos(app, cookie)
    assert propio["inicio"].startswith("2026-11-09T10:00:00") and propio["fin"].startswith("2026-11-09T10:30:00")
    assert propio["inicio_propuesto"].startswith("2026-11-09T12:00:00")
    assert propio["fin_propuesto"].startswith("2026-11-09T12:30:00")
    assert datetime.fromisoformat(propio["cambio_vence_en"]) == _booking(pool, turno)["cambio_pendiente_expira_at"]


async def test_mis_turnos_sin_cambio_pendiente_informa_los_tres_datos_nulos():
    app, _, cookie, _ = await _con_turno()
    [propio] = await _mis_turnos(app, cookie)
    assert (propio["inicio_propuesto"], propio["fin_propuesto"], propio["cambio_vence_en"]) == (None, None, None)


async def test_un_cambio_ya_vencido_no_se_informa_como_vigente():
    app, pool, cookie, turno = await _con_turno(modo="approval")
    assert (await _mover(app, cookie, turno, LUNES_12)).status_code == 200
    _booking(pool, turno)["cambio_pendiente_expira_at"] = AHORA - timedelta(seconds=1)
    [propio] = await _mis_turnos(app, cookie)
    assert (propio["inicio_propuesto"], propio["fin_propuesto"], propio["cambio_vence_en"]) == (None, None, None)
    assert propio["inicio"].startswith("2026-11-09T10:00:00")


async def test_mis_turnos_no_muestra_el_cambio_pendiente_de_otra_persona():
    app, pool, cookie, turno = await _con_turno(modo="approval")
    beto = await _entrar(app, email=OTRO_EMAIL)
    ajeno = pool.conn.reservas.agregar_turno(
        TENANT_A, _ficha(pool, OTRO_EMAIL), SERVICIO_1, PROFESIONAL_1, LUNES_12 + UNA_HORA * 3
    )
    ajeno["starts_at_propuesto"] = LUNES_12 + UNA_HORA * 5
    ajeno["ends_at_propuesto"] = LUNES_12 + UNA_HORA * 5 + timedelta(minutes=30)
    ajeno["cambio_pendiente_expira_at"] = AHORA + UNA_HORA
    [propio] = await _mis_turnos(app, cookie)
    assert propio["id"] == str(turno)
    assert (propio["inicio_propuesto"], propio["fin_propuesto"], propio["cambio_vence_en"]) == (None, None, None)
    [de_beto] = await _mis_turnos(app, beto)
    assert de_beto["inicio_propuesto"] is not None
    assert de_beto["id"] not in str(await _mis_turnos(app, cookie))


async def test_los_avisos_al_cliente_de_cancelar_y_mover_desde_la_web_llevan_origen_web():
    app, pool, cookie, turno = await _con_turno()
    assert (await _mover(app, cookie, turno, LUNES_12)).status_code == 200
    assert (await _cancelar(app, cookie, turno)).status_code == 200
    de_la_persona = [f for f in pool.conn.reservas.outbox if f["destino"] == "cliente"]
    assert [(f["template"], f["origen"]) for f in de_la_persona] == [
        ("turno_movido", "web"),
        ("turno_cancelado", "web"),
    ]


# --- Qué pasó con el último pedido de cambio --------------------------------------------------------------------------


@pytest.mark.parametrize("resultado", ["aprobado", "rechazado", "vencido"])
async def test_mis_turnos_informa_el_resultado_del_ultimo_pedido_de_cambio(resultado):
    app, pool, cookie, turno = await _con_turno()
    _booking(pool, turno).update(cambio_resultado=resultado, cambio_resuelto_at=AHORA - timedelta(days=6, hours=23))
    [propio] = await _mis_turnos(app, cookie)
    assert propio["resultado_cambio"] == resultado


async def test_el_resultado_del_cambio_deja_de_informarse_a_los_siete_dias():
    app, pool, cookie, turno = await _con_turno()
    _booking(pool, turno).update(cambio_resultado="aprobado", cambio_resuelto_at=AHORA - timedelta(days=7))
    [propio] = await _mis_turnos(app, cookie)
    assert propio["resultado_cambio"] is None


async def test_mis_turnos_sin_resultado_lo_informa_nulo():
    app, _, cookie, _ = await _con_turno()
    [propio] = await _mis_turnos(app, cookie)
    assert propio["resultado_cambio"] is None
