"""La regla de visitas: qué cuenta como visita, el intervalo habitual y cuándo un cliente es para recuperar."""

from datetime import date, datetime, timedelta, timezone  # noqa: UP017 (el entorno local puede ser 3.10)

import pytest

from turnos_dominio.visitas import resumir_visitas

UTC = timezone.utc  # noqa: UP017
AHORA = datetime(2026, 6, 30, 15, 0, tzinfo=UTC)


def turno(hace_dias, status="confirmed", vence_en=None):
    """Un turno de una hora que empezó hace `hace_dias` días (negativo = en el futuro)."""
    inicio = AHORA - timedelta(days=hace_dias)
    return {
        "inicio": inicio,
        "fin": inicio + timedelta(hours=1),
        "status": status,
        "pending_expires_at": None if vence_en is None else AHORA + vence_en,
    }


def test_sin_turnos_no_hay_nada():
    r = resumir_visitas([], AHORA)
    assert (r.visitas, r.ultima_visita, r.proximo_turno, r.intervalo_dias, r.para_recuperar) == (
        0,
        None,
        None,
        None,
        False,
    )


@pytest.mark.parametrize("status", ["confirmed", "completed"])
def test_un_turno_confirmado_o_completado_que_termino_es_visita(status):
    r = resumir_visitas([turno(3, status)], AHORA)
    assert (r.visitas, r.ultima_visita, r.proximo_turno) == (1, date(2026, 6, 27), None)


@pytest.mark.parametrize("status", ["pending", "cancelled"])
def test_un_pendiente_o_cancelado_que_ya_paso_no_es_visita(status):
    vence = timedelta(hours=1) if status == "pending" else None
    r = resumir_visitas([turno(3, status, vence)], AHORA)
    assert (r.visitas, r.ultima_visita, r.proximo_turno) == (0, None, None)


def test_un_turno_futuro_no_es_visita_y_es_el_proximo():
    r = resumir_visitas([turno(-10), turno(-2)], AHORA)
    assert (r.visitas, r.ultima_visita) == (0, None)
    assert r.proximo_turno == AHORA + timedelta(days=2)


def test_un_turno_en_curso_todavia_no_es_visita_y_cuenta_como_proximo():
    en_curso = {**turno(0), "inicio": AHORA - timedelta(minutes=10), "fin": AHORA + timedelta(minutes=50)}
    r = resumir_visitas([en_curso], AHORA)
    assert (r.visitas, r.proximo_turno) == (0, en_curso["inicio"])


def test_un_pendiente_vigente_es_proximo_y_uno_vencido_o_un_cancelado_no():
    assert resumir_visitas([turno(-2, "pending", timedelta(hours=1))], AHORA).proximo_turno is not None
    assert resumir_visitas([turno(-2, "pending", timedelta(hours=-1))], AHORA).proximo_turno is None
    assert resumir_visitas([turno(-2, "cancelled")], AHORA).proximo_turno is None


def test_con_dos_visitas_no_hay_intervalo():
    r = resumir_visitas([turno(40), turno(10)], AHORA)
    assert (r.visitas, r.intervalo_dias, r.para_recuperar) == (2, None, False)


def test_con_tres_visitas_el_intervalo_es_la_mediana_de_dos_distancias():
    # Distancias 10 y 30 días: la mediana de una cantidad par es el promedio de las dos del medio.
    r = resumir_visitas([turno(5), turno(45), turno(15)], AHORA)
    assert (r.visitas, r.intervalo_dias) == (3, 20)


def test_con_cantidad_impar_de_distancias_la_mediana_es_la_del_medio():
    # Distancias 7, 100 y 10: la del medio es 10 (el promedio daría 39).
    r = resumir_visitas([turno(120), turno(113), turno(13), turno(3)], AHORA)
    assert r.intervalo_dias == 10


def test_el_intervalo_con_medio_dia_se_redondea_hacia_arriba():
    # Distancias 10 y 11: mediana 10,5.
    assert resumir_visitas([turno(30), turno(20), turno(9)], AHORA).intervalo_dias == 11


@pytest.mark.parametrize(("hace", "esperado"), [(30, False), (31, True)])
def test_para_recuperar_pide_mas_de_una_vez_y_media_el_intervalo(hace, esperado):
    r = resumir_visitas([turno(hace + 40), turno(hace + 20), turno(hace)], AHORA)
    assert (r.intervalo_dias, r.para_recuperar) == (20, esperado)


def test_con_turno_futuro_no_es_para_recuperar():
    r = resumir_visitas([turno(140), turno(120), turno(100), turno(-5)], AHORA)
    assert r.para_recuperar is False


def test_una_ficha_anonimizada_no_es_para_recuperar():
    turnos = [turno(140), turno(120), turno(100)]
    assert resumir_visitas(turnos, AHORA).para_recuperar is True
    assert resumir_visitas(turnos, AHORA, anonimizado=True).para_recuperar is False


def test_las_fechas_se_cuentan_en_la_zona_del_negocio():
    # 01:00 UTC del 1 de marzo todavía es 28 de febrero en Buenos Aires.
    inicio = datetime(2026, 3, 1, 1, 0, tzinfo=UTC)
    fila = {"inicio": inicio, "fin": inicio + timedelta(hours=1), "status": "completed", "pending_expires_at": None}
    assert resumir_visitas([fila], AHORA).ultima_visita == date(2026, 2, 28)


def turno_a_las(*fecha_utc):
    inicio = datetime(*fecha_utc, tzinfo=UTC)
    return {"inicio": inicio, "fin": inicio + timedelta(minutes=30), "status": "completed", "pending_expires_at": None}


def test_dos_turnos_el_mismo_dia_son_una_sola_visita():
    r = resumir_visitas([turno_a_las(2026, 6, 1, 13, 0), turno_a_las(2026, 6, 1, 14, 0)], AHORA)
    assert (r.visitas, r.ultima_visita) == (1, date(2026, 6, 1))


def test_cerca_de_la_medianoche_el_dia_es_el_de_la_zona_del_negocio():
    # 23:00 y 00:30 de Buenos Aires: dos días distintos, aunque en UTC caigan el mismo.
    distintos = [turno_a_las(2026, 6, 2, 2, 0), turno_a_las(2026, 6, 2, 3, 30)]
    assert resumir_visitas(distintos, AHORA).visitas == 2
    # 20:30 y 21:30 de Buenos Aires: el mismo día, aunque en UTC sean dos.
    mismo = [turno_a_las(2026, 6, 1, 23, 30), turno_a_las(2026, 6, 2, 0, 30)]
    assert resumir_visitas(mismo, AHORA).visitas == 1


def test_los_turnos_repetidos_del_dia_no_suman_para_el_minimo_de_visitas():
    r = resumir_visitas([turno(40), turno(40), turno(10), turno(10)], AHORA)
    assert (r.visitas, r.intervalo_dias, r.para_recuperar) == (2, None, False)


def test_dos_servicios_el_mismo_dia_no_bajan_el_intervalo_ni_mandan_a_recuperar():
    turnos = [turno(dias) for dias in (45, 25, 5) for _ in range(2)]
    r = resumir_visitas(turnos, AHORA)
    assert (r.visitas, r.intervalo_dias, r.para_recuperar) == (3, 20, False)
