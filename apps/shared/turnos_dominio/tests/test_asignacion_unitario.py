"""Reparto de turnos cuando no se pidió un profesional y horarios cercanos a uno ocupado, con una conexión en memoria.

El SQL de verdad (ocupados de varios profesionales, carga del día en la zona del negocio) se prueba contra Postgres en
los tests de integración de la web.
"""

import uuid
from datetime import date, datetime, time, timedelta

from turnos_negocio import ZONA_HORARIA

from turnos_dominio import asignacion, consulta
from turnos_dominio.asignacion import (
    Alternativa,
    buscar_alternativas,
    candidatos_para_asignar,
    ordenar_por_carga,
)

ANA = uuid.UUID("22222222-0000-4000-8000-000000000001")
BETO = uuid.UUID("22222222-0000-4000-8000-000000000002")
CARO = uuid.UUID("22222222-0000-4000-8000-000000000003")
TENANT = uuid.UUID("aaaaaaaa-0000-4000-8000-000000000001")
SERVICIO = uuid.UUID("11111111-0000-4000-8000-000000000001")
LUNES = date(2026, 11, 2)
AHORA = datetime(2026, 11, 2, 7, 0, tzinfo=ZONA_HORARIA)


def _a_las(hhmm: str, dia: date = LUNES) -> datetime:
    return datetime.combine(dia, time.fromisoformat(hhmm), tzinfo=ZONA_HORARIA)


class Agenda:
    """Lo que la base devolvería: reglas, turnos y la carga por día."""

    def __init__(self, reglas: dict[uuid.UUID, list[tuple[int, str, str]]], turnos=()) -> None:
        self.reglas = reglas
        self.turnos = list(turnos)  # (profesional, inicio, fin)
        self.consultas: list[str] = []
        self.locks: list[tuple] = []

    async def execute(self, sql, *args):
        self.locks.append((sql, args))

    async def fetch(self, sql, *args):
        self.consultas.append(sql)
        if sql == consulta.SQL_PROFESIONALES_DEL_SERVICIO:
            return [{"profesional_id": p, "duration_minutes": 30} for p in args[1] if p in self.reglas]
        if sql == consulta.SQL_REGLAS:
            return [
                {
                    "professional_id": p,
                    "day_of_week": d,
                    "start_time": time.fromisoformat(a),
                    "end_time": time.fromisoformat(b),
                }
                for p in args[0]
                for d, a, b in self.reglas.get(p, [])
            ]
        if sql == consulta.SQL_OCUPADOS:
            profesionales, desde, hasta, _ = args
            return [
                {"professional_id": p, "inicio": i, "fin": f}
                for p, i, f in self.turnos
                if p in profesionales and i < hasta and desde < f
            ]
        if sql == asignacion.SQL_CARGA:
            _, profesionales, desde, hasta, _ = args
            cuenta: dict[tuple, int] = {}
            for p, inicio, _fin in self.turnos:
                if p in profesionales and desde <= inicio < hasta:
                    clave = (p, inicio.astimezone(ZONA_HORARIA).date())
                    cuenta[clave] = cuenta.get(clave, 0) + 1
            return [{"professional_id": p, "dia": d, "turnos": n} for (p, d), n in cuenta.items()]
        raise AssertionError(sql)


LUNES_DE_9_A_12 = [(1, "09:00", "12:00")]


def _turno(profesional, hhmm, dia=LUNES, minutos=30):
    inicio = _a_las(hhmm, dia)
    return (profesional, inicio, inicio + timedelta(minutes=minutos))


# --- Regla de reparto ---------------------------------------------------------------------------------------------


def test_va_primero_quien_tiene_menos_turnos_ese_dia():
    assert ordenar_por_carga([ANA, BETO, CARO], {ANA: 3, BETO: 1, CARO: 2}) == [BETO, CARO, ANA]


def test_el_empate_se_resuelve_siempre_igual_sin_importar_el_orden_de_llegada():
    assert ordenar_por_carga([BETO, ANA], {}) == [ANA, BETO]
    assert ordenar_por_carga([ANA, BETO], {ANA: 2, BETO: 2}) == [ANA, BETO]
    assert ordenar_por_carga([CARO, BETO, ANA], {ANA: 1}) == [BETO, CARO, ANA]


async def _candidatos(agenda, hhmm="10:00", profesionales=(ANA, BETO)):
    return await candidatos_para_asignar(
        agenda,
        tenant_id=TENANT,
        servicio_id=SERVICIO,
        profesionales=list(profesionales),
        inicio=_a_las(hhmm),
        duracion_minutos=30,
        no_antes_de=AHORA,
    )


async def test_los_candidatos_son_los_libres_ordenados_por_carga_del_dia():
    agenda = Agenda(
        {ANA: LUNES_DE_9_A_12, BETO: LUNES_DE_9_A_12, CARO: LUNES_DE_9_A_12},
        [_turno(ANA, "09:00"), _turno(ANA, "09:30"), _turno(BETO, "09:00"), _turno(CARO, "10:00")],
    )
    assert await _candidatos(agenda, profesionales=(ANA, BETO, CARO)) == [BETO, ANA]


async def test_la_carga_cuenta_solo_el_dia_pedido():
    otro_lunes = LUNES + timedelta(days=7)
    agenda = Agenda(
        {ANA: LUNES_DE_9_A_12, BETO: LUNES_DE_9_A_12},
        [_turno(BETO, "09:00"), _turno(ANA, "09:00", otro_lunes), _turno(ANA, "09:30", otro_lunes)],
    )
    assert await _candidatos(agenda) == [ANA, BETO]


async def test_sin_nadie_libre_no_hay_candidatos():
    agenda = Agenda({ANA: LUNES_DE_9_A_12}, [_turno(ANA, "10:00")])
    assert await _candidatos(agenda, profesionales=(ANA,)) == []


async def test_el_reparto_toma_un_lock_del_dia_antes_de_leer_la_agenda():
    agenda = Agenda({ANA: LUNES_DE_9_A_12})
    await _candidatos(agenda, profesionales=(ANA,))
    ((sql, args),) = agenda.locks
    assert sql == asignacion.SQL_BLOQUEAR_DIA and args == (str(TENANT), LUNES.isoformat())


async def test_la_cantidad_de_consultas_no_depende_de_la_cantidad_de_profesionales():
    uno = Agenda({ANA: LUNES_DE_9_A_12})
    tres = Agenda({ANA: LUNES_DE_9_A_12, BETO: LUNES_DE_9_A_12, CARO: LUNES_DE_9_A_12})
    await _candidatos(uno, profesionales=(ANA,))
    await _candidatos(tres, profesionales=(ANA, BETO, CARO))
    assert len(tres.consultas) == len(uno.consultas)


# --- Horarios cercanos --------------------------------------------------------------------------------------------


async def _buscar(agenda, hhmm="10:00", *, profesionales=(ANA,), preferido=None, ultimo=LUNES + timedelta(30), **kw):
    return await buscar_alternativas(
        agenda,
        tenant_id=TENANT,
        servicio_id=SERVICIO,
        profesionales=list(profesionales),
        deseado=_a_las(hhmm),
        no_antes_de=kw.pop("no_antes_de", AHORA),
        ultimo_dia=ultimo,
        preferido=preferido,
        **kw,
    )


async def _alternativas(agenda, *args, **kwargs):
    return (await _buscar(agenda, *args, **kwargs)).horarios


def _inicios(alternativas: list[Alternativa]):
    return [a.inicio for a in alternativas]


async def test_sin_agenda_no_hay_alternativas():
    assert await _alternativas(Agenda({ANA: []})) == ()


async def test_con_un_solo_hueco_libre_se_ofrece_uno():
    agenda = Agenda({ANA: [(1, "11:00", "11:30")]})
    assert _inicios(await _alternativas(agenda, ultimo=LUNES)) == [_a_las("11:00")]


async def test_con_mas_de_tres_huecos_se_ofrecen_los_tres_mas_cercanos_del_dia():
    agenda = Agenda({ANA: LUNES_DE_9_A_12}, [_turno(ANA, "10:00")])
    # A 30 minutos de las 10:00 están 09:30 y 10:30; a 45, 09:15 y 10:45: en el empate va antes el más temprano.
    assert _inicios(await _alternativas(agenda)) == [_a_las("09:30"), _a_las("10:30"), _a_las("09:15")]


async def test_primero_las_del_mismo_dia_y_despues_las_de_dias_siguientes():
    agenda = Agenda({ANA: [(1, "09:00", "09:30"), (2, "09:00", "10:00")]})
    martes = LUNES + timedelta(days=1)
    assert _inicios(await _alternativas(agenda)) == [_a_las("09:00"), _a_las("09:00", martes), _a_las("09:15", martes)]


async def test_no_se_ofrecen_dias_anteriores_al_pedido():
    agenda = Agenda({ANA: [(0, "09:00", "10:00")]})  # solo domingos: el anterior es ayer
    proximo = LUNES + timedelta(days=6)
    assert {a.inicio.date() for a in await _alternativas(agenda, ultimo=proximo)} == {proximo}


async def test_respeta_la_anticipacion_minima_y_la_maxima():
    agenda = Agenda({ANA: LUNES_DE_9_A_12})
    assert await _alternativas(agenda, ultimo=LUNES, no_antes_de=_a_las("11:30")) == (
        Alternativa(_a_las("11:30"), _a_las("12:00"), ANA),
    )
    agenda = Agenda({ANA: [(3, "09:00", "09:30")]})  # solo miércoles
    assert await _alternativas(agenda, ultimo=LUNES + timedelta(days=1)) == ()


async def test_busca_lejos_cuando_los_dias_cercanos_estan_completos():
    agenda = Agenda({ANA: LUNES_DE_9_A_12})
    lejos = LUNES + timedelta(days=70)
    agenda.turnos = [(ANA, _a_las("00:00"), _a_las("00:00", lejos))]
    assert _inicios(await _alternativas(agenda, ultimo=LUNES + timedelta(days=365)))[0] == _a_las("09:00", lejos)


async def test_con_profesional_elegido_solo_se_ofrecen_sus_horarios_aunque_otro_este_libre_a_la_hora():
    agenda = Agenda({ANA: [(1, "16:00", "17:00")], BETO: LUNES_DE_9_A_12})
    encontradas = await _buscar(agenda, profesionales=(ANA, BETO), preferido=ANA, ultimo=LUNES)
    assert [(a.inicio, a.profesional_id) for a in encontradas.horarios] == [
        (_a_las("16:00"), ANA),
        (_a_las("16:15"), ANA),
        (_a_las("16:30"), ANA),
    ]
    assert encontradas.de_otros is False


async def test_si_el_elegido_tiene_un_solo_horario_no_se_completa_con_otros():
    agenda = Agenda({ANA: [(1, "16:00", "16:30")], BETO: LUNES_DE_9_A_12})
    encontradas = await _buscar(agenda, profesionales=(ANA, BETO), preferido=ANA, ultimo=LUNES)
    assert [(a.inicio, a.profesional_id) for a in encontradas.horarios] == [(_a_las("16:00"), ANA)]
    assert encontradas.de_otros is False


async def test_solo_si_el_elegido_no_tiene_nada_se_ofrecen_los_de_otros_y_se_avisa():
    agenda = Agenda({ANA: [], BETO: LUNES_DE_9_A_12, CARO: LUNES_DE_9_A_12})
    encontradas = await _buscar(agenda, profesionales=(ANA, BETO, CARO), preferido=ANA, ultimo=LUNES)
    assert [(a.inicio, a.profesional_id) for a in encontradas.horarios] == [
        (_a_las("10:00"), BETO),
        (_a_las("09:45"), BETO),
        (_a_las("10:15"), BETO),
    ]
    assert encontradas.de_otros is True


async def test_sin_nadie_libre_no_se_avisa_que_son_de_otros():
    encontradas = await _buscar(Agenda({ANA: [], BETO: []}), profesionales=(ANA, BETO), preferido=ANA)
    assert (encontradas.horarios, encontradas.de_otros) == ((), False)


async def test_sin_profesional_elegido_se_combinan_todos_por_cercania():
    agenda = Agenda({ANA: [(1, "09:30", "10:00")], BETO: [(1, "10:15", "10:45")]})
    encontradas = await _buscar(agenda, profesionales=(ANA, BETO), ultimo=LUNES)
    assert [(a.inicio, a.profesional_id) for a in encontradas.horarios] == [
        (_a_las("10:15"), BETO),
        (_a_las("09:30"), ANA),
    ]
    assert encontradas.de_otros is False


async def test_sin_preferido_cada_alternativa_va_a_quien_tiene_menos_turnos_ese_dia():
    agenda = Agenda({ANA: LUNES_DE_9_A_12, BETO: LUNES_DE_9_A_12}, [_turno(ANA, "09:00")])
    encontradas = await _alternativas(agenda, "11:00", profesionales=(ANA, BETO))
    assert {a.profesional_id for a in encontradas} == {BETO}


async def test_el_horario_actual_del_turno_no_se_ofrece_como_alternativa():
    agenda = Agenda({ANA: LUNES_DE_9_A_12})
    encontradas = await _alternativas(agenda, excluir_inicio=_a_las("10:00"))
    assert _a_las("10:00") not in _inicios(encontradas)
