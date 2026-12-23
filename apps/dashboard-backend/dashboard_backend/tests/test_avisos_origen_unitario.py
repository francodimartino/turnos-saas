"""El aviso al cliente por una acción del panel se encola con origen `panel`."""

import uuid
from datetime import datetime, timezone

import pytest

from dashboard_backend.avisos_turnos import encolar_aviso_del_turno
from dashboard_backend.tests.soporte_turnos import ConnTurnos, ficha_de_canales

UTC = timezone.utc  # noqa: UP017
INICIO = datetime(2031, 3, 4, 13, 0, tzinfo=UTC)


def _encolados(conn: ConnTurnos) -> list[tuple]:
    return [args for sql, args in conn.ejecutado if "enqueue_notification" in sql]


@pytest.mark.parametrize("plantilla", ["turno_cancelado", "turno_movido", "reserva_confirmada"])
async def test_el_aviso_del_panel_lleva_origen_panel(plantilla):
    conn = ConnTurnos()
    cliente = uuid.uuid4()
    conn.fichas[cliente] = ficha_de_canales([("telegram", "111"), ("email", "a@example.test")])
    await encolar_aviso_del_turno(conn, {"end_customer_id": cliente, "id": uuid.uuid4()}, plantilla, INICIO)
    ((*_, origen),) = _encolados(conn)
    assert origen == "panel"


async def test_sin_plantilla_o_sin_ficha_no_se_encola_nada():
    conn = ConnTurnos()
    await encolar_aviso_del_turno(conn, {"end_customer_id": uuid.uuid4(), "id": uuid.uuid4()}, None, INICIO)
    await encolar_aviso_del_turno(conn, {"end_customer_id": None, "id": uuid.uuid4()}, "turno_cancelado", INICIO)
    assert _encolados(conn) == []
