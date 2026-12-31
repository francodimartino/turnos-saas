"""Quién puede tomar un turno y el cambio de persona (sin base)."""

import asyncio
import uuid
from datetime import datetime, time, timedelta

from turnos_negocio import ZONA_HORARIA

from turnos_dominio import reasignar as r
from turnos_dominio.consulta import SQL_OCUPADOS, SQL_PROFESIONALES_DEL_SERVICIO, SQL_REGLAS

ANA, BETO, CARO, DANI = (uuid.UUID(int=n) for n in range(1, 5))
# martes 5 de enero de 2038, a las 15:10: fuera de la grilla de 15 minutos a propósito
INICIO = datetime(2038, 1, 5, 15, 10, tzinfo=ZONA_HORARIA)
AHORA = datetime(2038, 1, 1, tzinfo=ZONA_HORARIA)
MARTES = 2


def turno(**cambios):
    return {
        "id": uuid.UUID(int=100),
        "service_id": uuid.UUID(int=200),
        "start_at": INICIO,
        "end_at": INICIO + timedelta(minutes=30),
        "starts_at_propuesto": None,
        "ends_at_propuesto": None,
        "cambio_pendiente_expira_at": None,
        **cambios,
    }


class Conn:
    """`hacen`: quiénes hacen el servicio; `reglas`: horario del martes; `ocupados`: (quién, inicio, fin)."""

    def __init__(self, hacen, reglas, ocupados=(), error_al_guardar=None):
        self.hacen, self.reglas, self.ocupados, self.error = hacen, reglas, ocupados, error_al_guardar
        self.sql: list[str] = []

    async def fetch(self, sql, *args):
        if sql == SQL_PROFESIONALES_DEL_SERVICIO:
            return [{"profesional_id": p} for p in args[1] if p in self.hacen]
        if sql == SQL_REGLAS:
            return [
                {"professional_id": p, "day_of_week": MARTES, "start_time": desde, "end_time": hasta}
                for p, (desde, hasta) in self.reglas.items()
                if p in args[0]
            ]
        if sql == SQL_OCUPADOS:
            assert args[3] == turno()["id"]  # el propio turno no cuenta como ocupado
            return [
                {"professional_id": p, "inicio": i, "fin": f}
                for p, i, f in self.ocupados
                if i < args[2] and f > args[1]
            ]
        return []

    async def execute(self, sql, *args):
        self.sql.append(sql)

    async def fetchrow(self, sql, *args):
        self.sql.append(sql)
        if self.error:
            raise self.error
        return {"id": args[1]}


TODO_EL_DIA = (time(9), time(18))


def test_dice_por_que_no_puede_cada_uno():
    conn = Conn(
        hacen={ANA, BETO, CARO},
        reglas={ANA: TODO_EL_DIA, BETO: (time(9), time(15, 30)), CARO: TODO_EL_DIA},
        ocupados=[(CARO, INICIO + timedelta(minutes=20), INICIO + timedelta(minutes=50))],
    )

    motivos = asyncio.run(r.motivos_para_no_tomar(conn, turno(), [ANA, BETO, CARO, DANI], ahora=AHORA))

    assert motivos == {ANA: None, BETO: r.FUERA_DE_HORARIO, CARO: r.OCUPADO, DANI: r.NO_HACE_EL_SERVICIO}


def test_un_cambio_de_horario_vigente_tambien_tiene_que_estar_libre():
    propuesto = INICIO + timedelta(hours=1)
    conn = Conn(
        hacen={ANA},
        reglas={ANA: TODO_EL_DIA},
        ocupados=[(ANA, propuesto, propuesto + timedelta(minutes=30))],
    )
    con_pedido = turno(
        starts_at_propuesto=propuesto,
        ends_at_propuesto=propuesto + timedelta(minutes=30),
        cambio_pendiente_expira_at=AHORA + timedelta(days=1),
    )

    motivos = asyncio.run(r.motivos_para_no_tomar(conn, con_pedido, [ANA], ahora=AHORA))
    vencido = asyncio.run(
        r.motivos_para_no_tomar(conn, {**con_pedido, "cambio_pendiente_expira_at": AHORA}, [ANA], ahora=AHORA)
    )

    assert motivos == {ANA: r.CAMBIO_PENDIENTE_OCUPADO}
    assert vencido == {ANA: None}


class Choque(Exception):
    sqlstate = "23P01"


def _pasar(conn):
    return asyncio.run(r.pasar_turno(conn, tenant_id=uuid.UUID(int=9), turno=turno(), destino=ANA))


def test_pasa_con_el_candado_tomado_antes_de_revalidar_y_guardar():
    conn = Conn(hacen={ANA}, reglas={ANA: TODO_EL_DIA})

    assert _pasar(conn) == (None, ())
    candado = next(i for i, s in enumerate(conn.sql) if "pg_advisory_xact_lock" in s)
    assert candado < conn.sql.index(r.SQL_PASAR)
    assert not any("rollback" in s for s in conn.sql)


def test_si_ya_no_esta_libre_no_escribe():
    conn = Conn(hacen={ANA}, reglas={ANA: (time(9), time(10))})

    assert _pasar(conn) == (r.FUERA_DE_HORARIO, ())
    assert r.SQL_PASAR not in conn.sql
    assert "rollback to savepoint pasar_turno" in conn.sql


def test_un_choque_de_la_base_vuelve_atras_y_se_informa_como_ocupado():
    conn = Conn(hacen={ANA}, reglas={ANA: TODO_EL_DIA}, error_al_guardar=Choque())

    assert _pasar(conn) == (r.OCUPADO, ())
    assert "rollback to savepoint pasar_turno" in conn.sql
