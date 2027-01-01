"""Con `pytest -n` todos los procesos tienen que recolectar los mismos ids de prueba."""

import uuid

from dashboard_backend.tests.conftest import pytest_make_parametrize_id


def test_dos_rutas_con_uuid_al_azar_dan_el_mismo_id():
    primera, segunda = (pytest_make_parametrize_id(f"/clientes/{uuid.uuid4()}/unir") for _ in range(2))
    assert primera == segunda == "/clientes/uuid/unir"


def test_lo_que_no_lleva_uuid_queda_con_el_id_de_pytest():
    assert pytest_make_parametrize_id("/clientes") is None
    assert pytest_make_parametrize_id(7) is None
    # Sin escapar no sirve como id: lo resuelve pytest.
    assert pytest_make_parametrize_id(f"\ud800{uuid.uuid4()}") is None
