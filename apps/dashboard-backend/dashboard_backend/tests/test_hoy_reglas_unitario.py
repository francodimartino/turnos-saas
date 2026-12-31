"""Reglas puras de la pantalla Hoy (`hoy_reglas`): media hora a media hora y titular del día. Datos ficticios."""

from datetime import date, datetime, time, timedelta, timezone

import pytest
from turnos_dominio.huecos import ReglaSemanal, Ventana, espacios_libres
from turnos_negocio import ZONA_HORARIA

from dashboard_backend import hoy_reglas as r

LUNES = date(2030, 3, 4)
INICIO = datetime.combine(LUNES, time(0), tzinfo=ZONA_HORARIA)
UTC = timezone.utc  # noqa: UP017 (también corre con Python 3.10)


def a(hora, minuto=0):
    return INICIO + timedelta(hours=hora, minutes=minuto)


def t(desde, hasta):
    """(inicio, fin) del día, con horas como `10` o `(10, 30)`."""
    return tuple(a(*x) if isinstance(x, tuple) else a(x) for x in (desde, hasta))


def pro(atiende=((9, 18),), turnos=(), bloqueos=(), propuestos=()):
    """La jornada de un profesional, con sus libres calculados como los calcula la agenda."""
    reglas = [ReglaSemanal(1, time(d), time(h)) for d, h in atiende]
    rango = Ventana(INICIO, INICIO + timedelta(days=1))
    ocupados = [Ventana(*x) for x in (*[t(*v) for v in turnos], *[t(*v) for v in bloqueos])]
    ocupados += [Ventana(*t(*v)) for v in propuestos]
    ventanas = [(v.inicio, v.fin) for v in espacios_libres(reglas, [], rango)]
    libres = [(v.inicio, v.fin) for v in espacios_libres(reglas, ocupados, rango)]
    return r.jornada(
        INICIO, ventanas=ventanas, libres=libres, turnos=[t(*v) for v in turnos], propuestos=[t(*v) for v in propuestos]
    )


def titular(*jornadas, turnos=2):
    tit = r.titular(list(jornadas), turnos)
    return tit.situacion, tit.linea1, tit.linea2, tit.hora


# --- los siete textos -------------------------------------------------------------------------------------------------


def test_manana_floja_y_tarde_llena():
    assert titular(pro(turnos=[(10, 11), (14, 18)])) == (
        "tranqui_a_full",
        "Tranqui hasta las 2.",
        "Después, a full.",
        14 * 60,
    )


def test_manana_llena_y_tarde_floja_con_la_1_en_singular():
    assert titular(pro(turnos=[(9, 13)])) == ("a_full_a_tranqui", "A full hasta la 1.", "Después, aflojás.", 13 * 60)


def test_todo_lleno():
    assert titular(pro(turnos=[(9, 18)])) == ("todo_lleno", "Hoy no entra", "ni un alfiler.", None)


def test_todo_flojo():
    assert titular(pro(turnos=[(10, 11)])) == ("todo_flojo", "Día tranqui.", "Hay lugar para llenar.", None)


def test_parejo():
    assert titular(pro(turnos=[(9, 11), (14, 16)]), turnos=2) == (
        "parejo",
        "Hoy tenés 2 turnos.",
        "Vas bien.",
        None,
    )


def test_parejo_con_un_solo_turno():
    assert titular(pro(atiende=((9, 11),), turnos=[((9, 30), (10, 30))]), turnos=1)[1] == "Hoy tenés 1 turno."


def test_sin_turnos_gana_a_cualquier_otra_situacion():
    esperado = ("sin_turnos", "Agenda en blanco.", "Todavía no entró nadie.", None)
    assert titular(pro(), turnos=0) == esperado
    assert titular(turnos=0) == esperado


def test_cerrado_y_sin_turnos_tiene_su_titular():
    tit = r.titular([pro(bloqueos=[(9, 18)])], 0, cerrado=True)
    assert (tit.situacion, tit.linea1, tit.linea2, tit.hora) == ("cerrado", "Hoy no abrís.", "A descansar.", None)


def test_cerrado_con_turnos_se_titula_como_cualquier_dia():
    assert r.titular([], 2, cerrado=True).situacion == "parejo"


# --- bordes de un tercio y dos tercios ------------------------------------------------------------------------------
# De 9 a 15 las mitades son de 180 minutos: dos tercios son 120 y un tercio del día, 120.


@pytest.mark.parametrize(
    ("manana", "tarde", "situacion"),
    [
        ((9, 11), (12, 14), "todo_lleno"),
        ((9, (10, 59)), (12, 14), "tranqui_a_full"),
        ((9, 11), (12, (13, 59)), "a_full_a_tranqui"),
    ],
)
def test_una_mitad_esta_llena_desde_dos_tercios_justos(manana, tarde, situacion):
    assert titular(pro(atiende=((9, 15),), turnos=[manana, tarde]))[0] == situacion


@pytest.mark.parametrize(("tarde", "situacion"), [((12, 13), "parejo"), ((12, (12, 59)), "todo_flojo")])
def test_el_dia_es_flojo_solo_por_debajo_de_un_tercio(tarde, situacion):
    assert titular(pro(atiende=((9, 15),), turnos=[(9, 10), tarde]))[0] == situacion


def test_todo_flojo_se_evalua_antes_que_mitades_distintas():
    # La tarde (14 a 15) está llena, pero el día entero queda en un cuarto.
    assert titular(pro(atiende=((9, 12), (14, 15)), turnos=[(14, 15)]))[0] == "todo_flojo"


# --- mitades, disponibles y bloqueos ---------------------------------------------------------------------------------


def test_las_mitades_salen_de_la_apertura_y_el_cierre_del_local():
    # Abre de 8 a 12 (Ana) y hasta las 20 (Beto): la mitad es a las 14, no a las 12 ni a las 13:30.
    ana = pro(atiende=((8, 12),), turnos=[(8, 12)])
    beto = pro(atiende=((12, 20),), turnos=[(12, 14)])
    assert titular(ana, beto)[:2] == ("a_full_a_tranqui", "A full hasta las 2.")


def test_lo_bloqueado_no_cuenta_como_disponible():
    assert titular(pro(turnos=[(9, (13, 30))], bloqueos=[((13, 30), 18)]))[0] == "todo_lleno"
    assert titular(pro(turnos=[(9, (13, 30))]))[0] == "a_full_a_tranqui"


def test_cada_profesional_suma_sus_horas():
    lleno, vacio = pro(turnos=[(9, 18)]), pro()
    assert titular(lleno, vacio)[0] == "parejo"
    assert titular(lleno, lleno, vacio)[0] == "todo_lleno"


def test_un_turno_fuera_de_horario_no_cuenta_en_la_ocupacion():
    assert titular(pro(turnos=[(10, 11), (19, 23)]))[0] == "todo_flojo"


def test_sin_horas_disponibles_pero_con_turnos_es_parejo():
    assert titular(pro(atiende=(), turnos=[(10, 11)]), turnos=1)[:2] == ("parejo", "Hoy tenés 1 turno.")


def test_el_horario_propuesto_de_un_cambio_cuenta_como_disponible_y_no_como_reservado():
    assert titular(pro(atiende=((9, 15),), turnos=[(9, 11), (12, 14)], propuestos=[(11, 12), (14, 15)]))[0] == (
        "todo_lleno"
    )
    assert titular(pro(atiende=((9, 15),), turnos=[(9, 10)], propuestos=[(12, 15)]))[0] == "todo_flojo"


# --- la hora del titular ----------------------------------------------------------------------------------------


def test_la_hora_es_donde_empieza_el_tramo_no_un_turno_suelto_de_la_manana():
    assert titular(pro(atiende=((9, 17),), turnos=[(10, 11), (14, 17)]))[1] == "Tranqui hasta las 2."


def test_el_tramo_lleno_puede_empezar_antes_de_la_mitad():
    assert titular(pro(atiende=((9, 17),), turnos=[((11, 30), 17)]))[1] == "Tranqui hasta las 11:30."


def test_el_tramo_flojo_puede_empezar_despues_de_la_mitad():
    assert titular(pro(atiende=((9, 17),), turnos=[(9, (14, 30))]))[1] == "A full hasta las 2:30."


def test_el_corte_del_mediodia_no_cuenta_como_cambio_de_nivel():
    jornada = pro(atiende=((9, 12), (14, 18)), turnos=[(14, 18)])
    assert titular(jornada)[1] == "Tranqui hasta las 2."


@pytest.mark.parametrize(
    ("minutos", "texto"),
    [
        (0, "las 12"),
        (60, "la 1"),
        (90, "la 1:30"),
        (600, "las 10"),
        (720, "las 12"),
        (750, "las 12:30"),
        (840, "las 2"),
    ],
)
def test_la_hora_va_en_formato_de_12(minutos, texto):
    assert r.hora_de_12(minutos) == texto


# --- media hora a media hora -------------------------------------------------------------------------------------


def _resumen(medias):
    return [(m.inicio, m.ocupados, m.activos, m.nivel) for m in medias]


def test_hay_una_media_hora_por_tramo_redondeando_apertura_y_cierre():
    medias = r.medias_horas([], 9 * 60 + 15, 10 * 60 + 45)
    assert [(m.inicio, m.fin) for m in medias] == [(540, 570), (570, 600), (600, 630), (630, 660)]


def test_el_nivel_es_alto_desde_dos_tercios():
    uno, dos, tres = pro(turnos=[(9, 10)]), pro(turnos=[(9, (9, 30))]), pro()
    medias = r.medias_horas([uno, dos, tres], 9 * 60, 10 * 60)
    assert _resumen(medias) == [(540, 2, 3, "alta"), (570, 1, 3, "baja")]


def test_quien_esta_bloqueado_o_no_atiende_no_es_activo_y_sin_nadie_no_hay_nivel():
    ana = pro(atiende=((9, 10),), bloqueos=[((9, 30), 10)])
    beto = pro(atiende=((9, 10),), turnos=[((9, 30), 10)], bloqueos=[(9, (9, 30))])
    medias = r.medias_horas([ana, beto], 9 * 60, 11 * 60)
    assert _resumen(medias) == [(540, 0, 1, "baja"), (570, 1, 1, "alta"), (600, 0, 0, None), (630, 0, 0, None)]


def test_un_turno_fuera_de_horario_suma_un_activo():
    medias = r.medias_horas([pro(turnos=[(19, (19, 30))]), pro()], 19 * 60, 19 * 60 + 30)
    assert _resumen(medias) == [(1140, 1, 1, "alta")]


def test_un_turno_que_empieza_a_mitad_ocupa_las_dos_medias_horas():
    medias = r.medias_horas([pro(turnos=[((9, 15), (9, 45))])], 9 * 60, 10 * 60)
    assert [m.ocupados for m in medias] == [1, 1]


def test_los_instantes_en_utc_se_leen_en_la_zona_del_negocio_y_se_recortan_al_dia():
    turno = (a(23, 30).astimezone(UTC), (a(23, 30) + timedelta(hours=1)).astimezone(UTC))
    de_ayer = ((a(0) - timedelta(minutes=30)).astimezone(UTC), a(0, 30).astimezone(UTC))
    jornada = r.jornada(INICIO, ventanas=[], libres=[], turnos=[turno, de_ayer], propuestos=[])
    assert jornada.ocupado == set(range(0, 30)) | set(range(23 * 60 + 30, 24 * 60))
    medias = r.medias_horas([jornada], 23 * 60, 24 * 60)
    assert [m.ocupados for m in medias] == [0, 1]
