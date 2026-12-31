"""Espacios libres de un profesional e inicios posibles dentro de uno (la base de la agenda y de los huecos)."""

from datetime import date, datetime, time, timedelta

from turnos_negocio import ZONA_HORARIA

from turnos_dominio.huecos import ReglaSemanal, Ventana, espacios_libres, inicios_en

LUNES = date(2030, 3, 4)


def _a(hora, minuto=0, dia=LUNES):
    return datetime.combine(dia, time(hora, minuto), tzinfo=ZONA_HORARIA)


def _dia_entero():
    return Ventana(_a(0), _a(0) + timedelta(days=1))


def _pares(ventanas):
    return [(v.inicio, v.fin) for v in ventanas]


def test_dos_ventanas_en_el_dia_menos_un_turno_y_un_bloqueo():
    reglas = [ReglaSemanal(1, time(9), time(12)), ReglaSemanal(1, time(14), time(18))]
    ocupados = [Ventana(_a(10), _a(10, 30)), Ventana(_a(17), _a(23))]

    libres = espacios_libres(reglas, ocupados, _dia_entero())

    assert _pares(libres) == [(_a(9), _a(10)), (_a(10, 30), _a(12)), (_a(14), _a(17))]
    assert all(v.inicio.utcoffset() == timedelta(hours=-3) for v in libres)


def test_un_bloqueo_que_cruza_dias_deja_el_dia_sin_espacios():
    reglas = [ReglaSemanal(1, time(9), time(18))]
    bloqueo = Ventana(_a(8, dia=LUNES - timedelta(days=1)), _a(8, dia=LUNES + timedelta(days=1)))
    assert espacios_libres(reglas, [bloqueo], _dia_entero()) == []


def test_sin_reglas_del_dia_no_hay_espacios():
    assert espacios_libres([ReglaSemanal(2, time(9), time(18))], [], _dia_entero()) == []


def test_los_inicios_caen_en_la_grilla_y_respetan_el_primer_instante_admitido():
    libre = Ventana(_a(10, 10), _a(11, 30))

    assert inicios_en(libre, 45) == [_a(10, 15), _a(10, 30), _a(10, 45)]
    assert inicios_en(libre, 45, no_antes_de=_a(10, 31)) == [_a(10, 45)]
    assert inicios_en(libre, 90) == []
