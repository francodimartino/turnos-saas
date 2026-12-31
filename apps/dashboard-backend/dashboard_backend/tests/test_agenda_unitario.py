"""`GET /agenda`: horario del día, espacios libres por profesional y huecos ofrecibles, sobre la conexión falsa."""

import uuid
from datetime import datetime, time, timedelta

from turnos_negocio import ZONA_HORARIA

from dashboard_backend import agenda as a
from dashboard_backend.tests.soporte import http
from dashboard_backend.tests.soporte_agenda import LUNES, ConnAgenda, armar, hora

AHORA = datetime(2030, 3, 1, 12, tzinfo=ZONA_HORARIA)  # viernes anterior: todo el lunes está por delante


async def _ver(conn, ahora=AHORA, dia=LUNES):
    return await a.ver_agenda(conn, conn.tenant, dia, ahora)


def _pares(intervalos):
    return [(i["start_at"], i["end_at"]) for i in intervalos]


async def test_dos_ventanas_menos_turno_y_bloqueo_dan_los_espacios_libres():
    conn = ConnAgenda()
    ana = conn.profesional("Ana", (9, 12), (14, 18))
    conn.turno(ana, hora(10), hora(10, 30))
    conn.bloqueo(ana, hora(17), hora(19))

    agenda = await _ver(conn)

    assert agenda["sin_horarios"] is False
    assert (agenda["apertura"], agenda["cierre"]) == (hora(9), hora(18))
    (profesional,) = agenda["profesionales"]
    assert (profesional["professional_id"], profesional["professional_name"]) == (ana, "Ana")
    assert _pares(profesional["ventanas"]) == [(hora(9), hora(12)), (hora(14), hora(18))]
    assert _pares(profesional["libres"]) == [(hora(9), hora(10)), (hora(10, 30), hora(12)), (hora(14), hora(17))]


async def test_la_apertura_y_el_cierre_son_el_minimo_y_el_maximo_de_los_profesionales():
    conn = ConnAgenda()
    conn.profesional("Ana", (10, 13))
    conn.profesional("Beto", (8, 11), (15, 20))

    agenda = await _ver(conn)

    assert (agenda["apertura"], agenda["cierre"]) == (hora(8), hora(20))


async def test_un_turno_fuera_de_horario_amplia_la_apertura_y_el_cierre():
    conn = ConnAgenda()
    ana = conn.profesional("Ana", (9, 18))
    conn.turno(ana, hora(7, 30), hora(8))
    conn.turno(ana, hora(20), hora(21))

    agenda = await _ver(conn)

    assert (agenda["apertura"], agenda["cierre"]) == (hora(7, 30), hora(21))
    assert _pares(agenda["profesionales"][0]["libres"]) == [(hora(9), hora(18))]


async def test_dia_sin_horarios_es_explicito_y_un_turno_igual_fija_apertura_y_cierre():
    conn = ConnAgenda()
    ana = conn.profesional("Ana", (9, 18), dia_semana=2)

    vacia = await _ver(conn)
    assert (vacia["sin_horarios"], vacia["apertura"], vacia["cierre"]) == (True, None, None)
    assert vacia["profesionales"][0]["ventanas"] == vacia["profesionales"][0]["libres"] == []

    conn.turno(ana, hora(10), hora(11))
    con_turno = await _ver(conn)
    assert (con_turno["sin_horarios"], con_turno["apertura"], con_turno["cierre"]) == (True, hora(10), hora(11))


async def test_el_dia_es_el_de_la_zona_del_negocio_en_el_borde_de_medianoche():
    conn = ConnAgenda()
    ana = conn.profesional("Ana", (9, 23))
    conn.turno(ana, hora(23, 30), hora(0, 30, LUNES + timedelta(days=1)))
    conn.turno(ana, hora(23, 0, LUNES - timedelta(days=1)), hora(0, 0))

    agenda = await _ver(conn)

    (_, args) = next(e for e in conn.ejecutado if e[0] == a.SQL_TURNOS_DEL_DIA)
    assert args[1:] == (hora(0), hora(0, 0, LUNES + timedelta(days=1)))
    # El turno que sigue después de medianoche se recorta al final del día; el que termina a las 00:00 no entra.
    assert (agenda["apertura"], agenda["cierre"]) == (hora(9), hora(0, 0, LUNES + timedelta(days=1)))


async def test_un_bloqueo_de_todo_el_local_que_cruza_dias_no_deja_espacios():
    conn = ConnAgenda()
    conn.profesional("Ana", (9, 18))
    conn.profesional("Beto", (9, 18))
    conn.bloqueo(None, hora(8, 0, LUNES - timedelta(days=2)), hora(8, 0, LUNES + timedelta(days=2)))

    agenda = await _ver(conn)

    assert [p["libres"] for p in agenda["profesionales"]] == [[], []]
    assert agenda["sin_horarios"] is False
    assert all(p["ventanas"] for p in agenda["profesionales"])


# --- huecos ofrecibles --------------------------------------------------------------------------------------------


async def _libre(conn, ahora=AHORA):
    ((libre, *_),) = [p["libres"] for p in (await _ver(conn, ahora))["profesionales"][:1]]
    return libre


def _con_hueco(minutos):
    """Un profesional con un único espacio libre desde las 10:00 de `minutos` de largo."""
    conn = ConnAgenda()
    ana = conn.profesional("Ana", (10, 14))
    conn.bloqueo(ana, hora(10) + timedelta(minutes=minutos), hora(14))
    return conn, ana


async def test_un_hueco_es_ofrecible_desde_45_minutos_y_con_gente_en_espera():
    conn, _ = _con_hueco(45)
    conn.pedido()
    assert await _libre(conn) == {
        "start_at": hora(10),
        "end_at": hora(10, 45),
        "ofrecible": True,
        "personas_en_espera": 1,
    }


async def test_con_menos_de_45_minutos_o_sin_nadie_no_es_ofrecible():
    corto, _ = _con_hueco(44)
    corto.pedido()
    libre = await _libre(corto)
    assert (libre["ofrecible"], libre["personas_en_espera"]) == (False, 1)

    nadie, _ = _con_hueco(120)
    libre = await _libre(nadie)
    assert (libre["ofrecible"], libre["personas_en_espera"]) == (False, 0)


async def test_una_persona_con_varios_pedidos_cuenta_una_vez():
    conn, _ = _con_hueco(120)
    ficha = uuid.uuid4()
    conn.pedido(ficha=ficha)
    conn.pedido(ficha=ficha, franja=(time(0), time(12)))
    conn.pedido()
    assert (await _libre(conn))["personas_en_espera"] == 2


async def test_compatible_en_servicio_profesional_y_franja():
    conn, ana = _con_hueco(120)
    conn.pedido(profesional=ana)
    conn.pedido(profesional=uuid.uuid4())  # eligió a otro profesional
    conn.pedido(profesionales=[])  # el profesional no hace ese servicio
    conn.pedido(duracion=150)  # no entra en el hueco
    conn.pedido(franja=(time(12), time(23, 59, 59)))  # pidió a la tarde
    assert (await _libre(conn))["personas_en_espera"] == 1


async def test_la_franja_se_compara_con_el_comienzo_del_turno():
    conn = ConnAgenda()
    conn.profesional("Ana", (11, 13))
    conn.pedido(franja=(time(12), time(23, 59, 59)), duracion=60)
    conn.pedido(franja=(time(0), time(12)), duracion=120)
    assert (await _libre(conn))["personas_en_espera"] == 2


async def test_solo_cuenta_lo_que_todavia_se_puede_reservar():
    conn, _ = _con_hueco(120)  # 10:00 a 12:00
    conn.pedido()
    # A las 10:50 con 30 minutos de anticipación se puede desde las 11:20: quedan 40 minutos.
    libre = await _libre(conn, hora(10, 50))
    assert (libre["ofrecible"], libre["personas_en_espera"]) == (False, 1)
    pasado = await _libre(conn, hora(13))
    assert (pasado["ofrecible"], pasado["personas_en_espera"]) == (False, 0)
    # La anticipación mínima del negocio manda.
    conn.ajustes = {"anticipacion": "0", "maxima": "365"}
    assert (await _libre(conn, hora(10, 50)))["ofrecible"] is True


async def test_un_dia_mas_alla_de_la_anticipacion_maxima_no_se_ofrece():
    conn, _ = _con_hueco(120)
    conn.pedido()
    conn.ajustes = {"anticipacion": None, "maxima": "2"}  # AHORA es tres días antes
    libre = await _libre(conn)
    assert (libre["ofrecible"], libre["personas_en_espera"]) == (False, 0)


async def test_la_cantidad_de_consultas_no_depende_de_profesionales_turnos_ni_pedidos():
    def _cargado(cantidad):
        conn = ConnAgenda()
        for n in range(cantidad):
            profesional = conn.profesional(f"P{n}", (9, 18))
            conn.turno(profesional, hora(10), hora(11))
            conn.pedido()
        return conn

    uno, muchos = _cargado(1), _cargado(12)
    await _ver(uno)
    await _ver(muchos)
    assert len(muchos.ejecutado) == len(uno.ejecutado) == 6


# --- HTTP ---------------------------------------------------------------------------------------------------------


async def test_el_endpoint_devuelve_la_agenda_en_la_zona_del_negocio():
    conn = ConnAgenda()
    conn.profesional("Ana", (9, 18))
    app, headers = armar(conn, permisos=("view_bookings",))

    r = await http(app).get("/agenda", params={"dia": "2030-03-04"}, headers=headers)

    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert cuerpo["dia"] == "2030-03-04"
    assert cuerpo["zona_horaria"] == "America/Argentina/Buenos_Aires"
    assert cuerpo["apertura"] == "2030-03-04T09:00:00-03:00"
    assert cuerpo["cierre"] == "2030-03-04T18:00:00-03:00"


async def test_sin_view_bookings_es_403_y_no_se_consulta_nada():
    conn = ConnAgenda()
    app, headers = armar(conn, permisos=("approve_bookings",))
    r = await http(app).get("/agenda", params={"dia": "2030-03-04"}, headers=headers)
    assert r.status_code == 403
    assert a.SQL_PROFESIONALES not in conn.sentencias()


async def test_el_dia_es_obligatorio_y_con_tope():
    conn = ConnAgenda()
    app, headers = armar(conn)
    for params in ({}, {"dia": "ayer"}, {"dia": "1999-12-31"}, {"dia": "9999-12-31"}):
        r = await http(app).get("/agenda", params=params, headers=headers)
        assert r.status_code == 422, params
    assert a.SQL_PROFESIONALES not in conn.sentencias()
