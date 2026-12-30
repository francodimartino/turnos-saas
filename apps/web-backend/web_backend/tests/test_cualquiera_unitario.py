"""Reservar y ver horarios sin elegir profesional, y los horarios cercanos cuando el elegido está ocupado, con el doble
en memoria de la base (el SQL real y la concurrencia están en la integración)."""

from datetime import datetime, time

import pytest
from turnos_negocio import ZONA_HORARIA

from web_backend.tests.soporte import PROFESIONAL_1, PROFESIONAL_2, SERVICIO_1, TENANT_A, http
from web_backend.tests.test_reservas_unitario import _encabezados, _entrar, _escenario, _reservar

ANA, BETO = PROFESIONAL_1, PROFESIONAL_2
# Un lunes, una semana después del reloj de prueba.
DIA = "2026-11-09"


def _a_las(hhmm: str, dia: str = DIA) -> datetime:
    return datetime.fromisoformat(f"{dia}T{hhmm}:00").replace(tzinfo=ZONA_HORARIA)


def _iso(hhmm: str, dia: str = DIA) -> str:
    return _a_las(hhmm, dia).isoformat()


def _dos_profesionales(**beto):
    """El servicio 1 de A lo hacen Ana y Beto, los dos los lunes de 9 a 18."""
    app, pool = _escenario()
    pool.conn.reservas.agregar_pareja(TENANT_A, BETO, SERVICIO_1, nombre_s="Corte", nombre_p="Beto", **beto)
    return app, pool


def _ocupar(pool, profesional, hhmm, *, dia=DIA, minutos=30):
    reservas = pool.conn.reservas
    ajena = reservas.crear_ficha_ajena(TENANT_A, nombre="Otra", telefono="+5491100000000")
    reservas.agregar_turno(TENANT_A, ajena, SERVICIO_1, profesional, _a_las(hhmm, dia), duracion=minutos)


async def _sin_elegir(app, cookie, hhmm="10:00", **cambios):
    return await _reservar(app, cookie, inicio=_iso(hhmm), profesional_id=..., **cambios)


def _de_otros(respuesta) -> bool:
    return respuesta.json()["detail"]["de_otros_profesionales"]


def _alternativas(respuesta) -> list[tuple[str, str]]:
    assert respuesta.status_code == 409, respuesta.text
    detalle = respuesta.json()["detail"]
    assert detalle["codigo"] == "horario_ocupado"
    return [(a["inicio"], a["profesional"]) for a in detalle["alternativas"]]


async def _huecos(app, *, profesional=None, desde=DIA, hasta=DIA):
    params = {"servicio_id": str(SERVICIO_1), "desde": desde, "hasta": hasta}
    if profesional is not None:
        params["profesional_id"] = str(profesional)
    return await http(app).get("/negocios/sol/huecos", params=params)


# --- Horarios libres ----------------------------------------------------------------------------------------------


async def test_los_horarios_sin_profesional_son_la_union_de_quienes_hacen_el_servicio_sin_repetir():
    app, pool = _dos_profesionales()
    _ocupar(pool, ANA, "10:00")
    _ocupar(pool, ANA, "11:00")
    _ocupar(pool, BETO, "11:00")
    r = await _huecos(app)
    assert r.status_code == 200, r.text
    inicios = [h["inicio"] for h in r.json()["huecos"]]
    assert _iso("10:00") in inicios and _iso("11:00") not in inicios
    assert inicios == sorted(set(inicios))
    de_ana = [h["inicio"] for h in (await _huecos(app, profesional=ANA)).json()["huecos"]]
    assert _iso("10:00") not in de_ana


async def test_quien_no_ofrece_el_servicio_en_un_modo_reservable_no_aporta_horarios_ni_recibe_turnos():
    app, pool = _dos_profesionales(modo="deposit")
    _ocupar(pool, ANA, "10:00")
    assert _iso("10:00") not in [h["inicio"] for h in (await _huecos(app)).json()["huecos"]]
    r = await _sin_elegir(app, await _entrar(app))
    assert r.status_code == 409


async def test_un_servicio_que_nadie_ofrece_es_404():
    app, pool = _escenario()
    pool.conn.reservas.catalogo.clear()
    assert (await _huecos(app)).status_code == 404
    r = await _sin_elegir(app, await _entrar(app))
    assert r.status_code == 404 and r.json()["detail"]["codigo"] == "no_encontrado"


# --- A quién se le asigna -----------------------------------------------------------------------------------------


async def test_se_asigna_a_quien_tiene_menos_turnos_ese_dia_y_se_dice_quien_es():
    app, pool = _dos_profesionales()
    _ocupar(pool, ANA, "15:00")
    _ocupar(pool, ANA, "16:00")
    _ocupar(pool, BETO, "15:00")
    r = await _sin_elegir(app, await _entrar(app))
    assert r.status_code == 201, r.text
    assert r.json()["profesional"] == "Beto"
    assert pool.conn.reservas.bookings[-1]["professional_id"] == BETO


async def test_con_la_misma_carga_el_empate_se_resuelve_siempre_igual():
    for _ in range(2):
        app, _pool = _dos_profesionales()
        r = await _sin_elegir(app, await _entrar(app))
        assert r.status_code == 201 and r.json()["profesional"] == "Ana"


async def test_null_es_lo_mismo_que_no_mandar_el_profesional():
    app, _ = _dos_profesionales()
    r = await _reservar(app, await _entrar(app), profesional_id=None)
    assert r.status_code == 201, r.text


async def test_si_solo_uno_esta_libre_va_para_el_aunque_tenga_mas_turnos():
    app, pool = _dos_profesionales()
    _ocupar(pool, BETO, "10:00")
    _ocupar(pool, ANA, "15:00")
    r = await _sin_elegir(app, await _entrar(app))
    assert r.status_code == 201 and r.json()["profesional"] == "Ana"


async def test_el_estado_del_turno_sale_del_modo_de_quien_lo_recibe():
    app, pool = _dos_profesionales(modo="approval")
    _ocupar(pool, ANA, "15:00")
    r = await _sin_elegir(app, await _entrar(app))
    assert r.status_code == 201, r.text
    assert (r.json()["profesional"], r.json()["estado"]) == ("Beto", "pending")


async def test_si_otro_gano_el_horario_del_elegido_por_la_regla_se_intenta_con_el_siguiente():
    app, pool = _dos_profesionales()
    cookie = await _entrar(app)
    pool.conn.reservas.fallas_una_vez["insert into public.bookings"] = "23P01"
    r = await _sin_elegir(app, cookie)
    assert r.status_code == 201, r.text
    assert r.json()["profesional"] == "Beto"
    assert len(pool.conn.reservas.bookings) == 1


async def test_el_reintento_con_la_misma_clave_devuelve_el_mismo_profesional():
    app, pool = _dos_profesionales()
    cookie = await _entrar(app)
    clave = {"Idempotency-Key": "0b5f3a52-7c1e-4d0a-9a41-6e2f8d3c9b17"}
    primera = await _sin_elegir(app, {**cookie, **clave})
    repetida = await _sin_elegir(app, {**cookie, **clave})
    assert primera.status_code == repetida.status_code == 201
    assert primera.json() == repetida.json()
    assert len(pool.conn.reservas.bookings) == 1


# --- Horarios cercanos cuando está ocupado ------------------------------------------------------------------------


async def test_sin_ningun_horario_libre_la_lista_viene_vacia():
    app, pool = _escenario()
    pool.conn.reservas.reglas[ANA] = [(1, time(10, 0), time(10, 30))]
    pool.conn.reservas.settings[TENANT_A] = {"booking_max_advance_days": "7"}
    _ocupar(pool, ANA, "10:00")
    assert _alternativas(await _reservar(app, await _entrar(app), inicio=_iso("10:00"))) == []


async def test_con_un_solo_horario_libre_viene_uno_con_su_profesional():
    app, pool = _escenario()
    pool.conn.reservas.reglas[ANA] = [(1, time(10, 0), time(11, 0))]
    pool.conn.reservas.settings[TENANT_A] = {"booking_max_advance_days": "7"}
    _ocupar(pool, ANA, "10:00")
    r = await _reservar(app, await _entrar(app), inicio=_iso("10:00"))
    assert _alternativas(r) == [(_iso("10:30"), "Ana")]
    (alternativa,) = r.json()["detail"]["alternativas"]
    assert alternativa == {
        "inicio": _iso("10:30"),
        "fin": _iso("11:00"),
        "profesional_id": str(ANA),
        "profesional": "Ana",
    }


async def test_con_muchos_horarios_libres_vienen_tres_los_mas_cercanos_del_mismo_dia():
    app, pool = _escenario()
    _ocupar(pool, ANA, "10:00")
    r = await _reservar(app, await _entrar(app), inicio=_iso("10:00"))
    assert _alternativas(r) == [(_iso("09:30"), "Ana"), (_iso("10:30"), "Ana"), (_iso("09:15"), "Ana")]


async def test_cuando_el_dia_no_alcanza_siguen_los_dias_siguientes():
    app, pool = _escenario()
    pool.conn.reservas.reglas[ANA] = [(1, time(10, 0), time(11, 0))]
    _ocupar(pool, ANA, "10:00")
    r = await _reservar(app, await _entrar(app), inicio=_iso("10:00"))
    siguiente = "2026-11-16"
    assert _alternativas(r) == [
        (_iso("10:30"), "Ana"),
        (_iso("10:00", siguiente), "Ana"),
        (_iso("10:15", siguiente), "Ana"),
    ]


async def test_con_profesional_elegido_solo_vienen_sus_horarios_aunque_otro_este_libre_a_la_hora():
    app, pool = _dos_profesionales()
    _ocupar(pool, ANA, "10:00")
    r = await _reservar(app, await _entrar(app), inicio=_iso("10:00"))
    assert _alternativas(r) == [(_iso("09:30"), "Ana"), (_iso("10:30"), "Ana"), (_iso("09:15"), "Ana")]
    assert _de_otros(r) is False


async def test_si_al_elegido_le_queda_un_solo_horario_no_se_completa_con_otros():
    app, pool = _dos_profesionales()
    pool.conn.reservas.reglas[ANA] = [(1, time(10, 0), time(11, 0))]
    pool.conn.reservas.settings[TENANT_A] = {"booking_max_advance_days": "7"}
    _ocupar(pool, ANA, "10:00")
    r = await _reservar(app, await _entrar(app), inicio=_iso("10:00"))
    assert _alternativas(r) == [(_iso("10:30"), "Ana")]
    assert _de_otros(r) is False


async def test_si_el_elegido_no_tiene_nada_libre_vienen_los_de_otros_y_la_respuesta_lo_dice():
    app, pool = _dos_profesionales()
    pool.conn.reservas.reglas[ANA] = [(1, time(10, 0), time(10, 30))]
    pool.conn.reservas.settings[TENANT_A] = {"booking_max_advance_days": "7"}
    _ocupar(pool, ANA, "10:00")
    r = await _reservar(app, await _entrar(app), inicio=_iso("10:00"))
    assert _alternativas(r) == [(_iso("10:00"), "Beto"), (_iso("09:45"), "Beto"), (_iso("10:15"), "Beto")]
    assert _de_otros(r) is True


@pytest.mark.parametrize("perdido_al_escribir", [False, True])
async def test_nunca_se_reserva_con_otro_profesional_que_el_elegido(perdido_al_escribir):
    app, pool = _dos_profesionales()
    cookie = await _entrar(app)
    if perdido_al_escribir:  # otra reserva toma el horario entre el chequeo y el alta
        pool.conn.reservas.fallas_una_vez["insert into public.bookings"] = "23P01"
    else:
        _ocupar(pool, ANA, "10:00")
    antes = len(pool.conn.reservas.bookings)
    r = await _reservar(app, cookie, inicio=_iso("10:00"))
    assert r.status_code == 409, r.text
    assert len(pool.conn.reservas.bookings) == antes
    assert not [b for b in pool.conn.reservas.bookings if b["professional_id"] == BETO]


async def test_sin_elegir_y_con_todos_ocupados_tambien_hay_alternativas():
    app, pool = _dos_profesionales()
    _ocupar(pool, ANA, "10:00")
    _ocupar(pool, BETO, "10:00")
    r = await _sin_elegir(app, await _entrar(app))
    encontradas = _alternativas(r)
    assert [i for i, _ in encontradas] == [_iso("09:30"), _iso("10:30"), _iso("09:15")]
    assert _de_otros(r) is False


async def test_las_alternativas_respetan_la_anticipacion_minima():
    app, pool = _escenario()
    hoy = "2026-11-02"  # el reloj de prueba: lunes 12:00
    pool.conn.reservas.settings[TENANT_A] = {"booking_min_notice_minutes": "60"}
    _ocupar(pool, ANA, "13:00", dia=hoy)
    r = await _reservar(app, await _entrar(app), inicio=_iso("13:00", hoy))
    # Antes de las 13:00 no se puede (faltaría menos de una hora).
    assert [i for i, _ in _alternativas(r)] == [_iso("13:30", hoy), _iso("13:45", hoy), _iso("14:00", hoy)]


async def test_si_el_horario_se_pierde_justo_al_escribir_tambien_vienen_alternativas():
    app, pool = _escenario()
    cookie = await _entrar(app)
    pool.conn.reservas.fallas_una_vez["insert into public.bookings"] = "23P01"
    r = await _reservar(app, cookie, inicio=_iso("10:00"))
    assert len(_alternativas(r)) == 3
    assert pool.conn.reservas.bookings == []


# --- Al mover -----------------------------------------------------------------------------------------------------


async def test_al_mover_a_un_horario_ocupado_vienen_alternativas_del_mismo_profesional():
    app, pool = _dos_profesionales()
    cookie = await _entrar(app)
    turno = await _reservar(app, cookie, inicio=_iso("15:00"))
    assert turno.status_code == 201, turno.text
    _ocupar(pool, ANA, "10:00")
    r = await http(app).post(
        f"/negocios/sol/reservas/{turno.json()['id']}/mover",
        json={"inicio": _iso("10:00")},
        headers={**_encabezados(), **cookie},
    )
    # Beto está libre a las 10:00, pero mover conserva el profesional.
    assert _alternativas(r) == [(_iso("09:30"), "Ana"), (_iso("10:30"), "Ana"), (_iso("09:15"), "Ana")]
    assert pool.conn.reservas.bookings[0]["inicio"] == _a_las("15:00")


async def test_al_mover_las_alternativas_no_cuentan_el_propio_turno_ni_ofrecen_su_horario_actual():
    app, pool = _escenario()
    cookie = await _entrar(app)
    turno = await _reservar(app, cookie, inicio=_iso("10:30"))
    pool.conn.reservas.reglas[ANA] = [(1, time(10, 0), time(11, 30))]
    pool.conn.reservas.settings[TENANT_A] = {"booking_max_advance_days": "7"}
    _ocupar(pool, ANA, "10:00")
    r = await http(app).post(
        f"/negocios/sol/reservas/{turno.json()['id']}/mover",
        json={"inicio": _iso("10:00")},
        headers={**_encabezados(), **cookie},
    )
    # 10:45 y 11:00 solapan con el turno que se mueve, que no cuenta; 10:30 es su horario actual.
    assert [i for i, _ in _alternativas(r)] == [_iso("10:45"), _iso("11:00")]
