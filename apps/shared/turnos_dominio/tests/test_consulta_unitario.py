"""`calcular_huecos` con una conexión en memoria: qué parámetros le pasa a la consulta de ocupados."""

import uuid
from datetime import datetime, time, timedelta, timezone

import pytest

from turnos_dominio import Ventana
from turnos_dominio.consulta import (
    SQL_OCUPADOS,
    SQL_PROFESIONALES_DEL_SERVICIO,
    calcular_huecos,
    horario_libre,
)

UTC = timezone.utc  # noqa: UP017
RANGO = Ventana(datetime(2026, 10, 5, 12, tzinfo=UTC), datetime(2026, 10, 5, 15, tzinfo=UTC))


class ConnFalsa:
    def __init__(self) -> None:
        self.pedidos: list[tuple] = []

    async def fetch(self, sql, *args):
        if sql == SQL_PROFESIONALES_DEL_SERVICIO:
            return [{"profesional_id": p, "duration_minutes": 30} for p in args[1]]
        if sql == SQL_OCUPADOS:
            self.pedidos.append(args)
            return []
        return []  # sin reglas semanales: ningún hueco


async def test_sin_excluir_turno_la_consulta_recibe_none_y_los_demas_llamadores_no_cambian():
    conn = ConnFalsa()
    await calcular_huecos(conn, uuid.uuid4(), uuid.uuid4(), RANGO)
    ((*_, excluido),) = conn.pedidos
    assert excluido is None


async def test_excluir_turno_viaja_a_la_consulta_de_ocupados():
    conn = ConnFalsa()
    turno = uuid.uuid4()
    await calcular_huecos(conn, uuid.uuid4(), uuid.uuid4(), RANGO, excluir_turno=turno)
    ((*_, excluido),) = conn.pedidos
    assert excluido == turno


def test_las_dos_ramas_de_turnos_de_la_consulta_excluyen_el_turno_propio():
    assert SQL_OCUPADOS.count("$4::uuid is null or id <> $4::uuid") == 2


class ConnConAgenda(ConnFalsa):
    """Un profesional que atiende los lunes de 12 a 15 UTC y un servicio de 30 minutos."""

    async def fetch(self, sql, *args):
        if sql in (SQL_OCUPADOS, SQL_PROFESIONALES_DEL_SERVICIO):
            return await super().fetch(sql, *args)
        return [{"professional_id": args[0][0], "day_of_week": 1, "start_time": time(9, 0), "end_time": time(12, 0)}]


def _duraciones(huecos) -> set[timedelta]:
    return {h.fin - h.inicio for h in huecos}


async def test_sin_duracion_los_huecos_duran_lo_que_el_servicio_y_los_demas_llamadores_no_cambian():
    huecos = await calcular_huecos(ConnConAgenda(), uuid.uuid4(), uuid.uuid4(), RANGO)
    assert huecos and _duraciones(huecos) == {timedelta(minutes=30)}


async def test_con_duracion_los_huecos_duran_eso_y_el_ultimo_tiene_que_caber_en_la_agenda():
    conn = ConnConAgenda()
    largos = await calcular_huecos(conn, uuid.uuid4(), uuid.uuid4(), RANGO, duracion_minutos=60)
    assert _duraciones(largos) == {timedelta(minutes=60)}
    cortos = await calcular_huecos(conn, uuid.uuid4(), uuid.uuid4(), RANGO, duracion_minutos=15)
    assert _duraciones(cortos) == {timedelta(minutes=15)}
    assert len(cortos) > len(largos)
    # La agenda cierra a las 12 locales (15 UTC): un hueco de 60 minutos no puede empezar a las 14:30 UTC.
    assert max(h.fin for h in largos) <= RANGO.fin and max(h.inicio for h in largos) <= RANGO.fin - timedelta(hours=1)


async def test_con_duracion_igual_se_sigue_exigiendo_servicio_y_profesional_activos():
    class SinServicio(ConnConAgenda):
        async def fetch(self, sql, *args):
            if sql == SQL_PROFESIONALES_DEL_SERVICIO:
                return []
            return await super().fetch(sql, *args)

    assert await calcular_huecos(SinServicio(), uuid.uuid4(), uuid.uuid4(), RANGO, duracion_minutos=30) == []


async def test_una_duracion_que_no_es_positiva_es_un_error():
    for invalida in (0, -15):
        with pytest.raises(ValueError, match="duracion_minutos"):
            await calcular_huecos(ConnConAgenda(), uuid.uuid4(), uuid.uuid4(), RANGO, duracion_minutos=invalida)


async def test_horario_libre_dice_si_el_inicio_es_uno_de_los_que_se_ofrecen_con_la_duracion_dada():
    conn = ConnConAgenda()
    p, s_ = uuid.uuid4(), uuid.uuid4()
    primero = RANGO.inicio
    ultimo = RANGO.fin - timedelta(hours=1)
    assert await horario_libre(conn, profesional_id=p, servicio_id=s_, inicio=primero, duracion_minutos=60)
    assert await horario_libre(conn, profesional_id=p, servicio_id=s_, inicio=ultimo, duracion_minutos=60)
    # Una hora que empieza media hora antes del cierre lo pasa; uno fuera de la grilla de 15 minutos no es hueco.
    tarde = RANGO.fin - timedelta(minutes=30)
    assert not await horario_libre(conn, profesional_id=p, servicio_id=s_, inicio=tarde, duracion_minutos=60)
    corrido = primero + timedelta(minutes=7)
    assert not await horario_libre(conn, profesional_id=p, servicio_id=s_, inicio=corrido, duracion_minutos=30)
    # Con 30 minutos el mismo horario tardío sí entra: la duración es la que se pasa.
    assert await horario_libre(conn, profesional_id=p, servicio_id=s_, inicio=tarde, duracion_minutos=30)


async def test_horario_libre_respeta_no_antes_de_y_excluye_el_turno_pedido():
    conn = ConnConAgenda()
    p, s_ = uuid.uuid4(), uuid.uuid4()
    turno = uuid.uuid4()
    inicio = RANGO.inicio + timedelta(hours=1)
    antes = inicio + timedelta(minutes=1)
    assert not await horario_libre(
        conn, profesional_id=p, servicio_id=s_, inicio=inicio, duracion_minutos=30, no_antes_de=antes
    )
    await horario_libre(conn, profesional_id=p, servicio_id=s_, inicio=inicio, duracion_minutos=30, excluir_turno=turno)
    assert conn.pedidos[-1][-1] == turno
