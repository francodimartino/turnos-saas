"""Qué datos de una ficha ve quien no puede ver turnos: la regla vive con las de clientes, sin FastAPI."""

import pytest

from dashboard_backend import gestion_clientes as g

FICHA = {
    "id": "0b6f6c1e-0000-4000-8000-000000000001",
    "name": "Ana Prueba",
    "phone": "+5491155500101",
    "email": "ana@ejemplo.test",
    "notas": "alérgica",
    "extra_data": {"alergias": "latex"},
    "telefono_sin_comprobar": True,
}


def test_quien_ve_turnos_recibe_la_ficha_entera():
    assert g.ficha_visible(FICHA, puede_ver=True) == FICHA


@pytest.mark.parametrize("campo", ["phone", "email", "notas", "extra_data"])
def test_sin_ver_turnos_el_dato_privado_va_en_null(campo):
    assert g.ficha_visible(FICHA, puede_ver=False)[campo] is None


def test_sin_ver_turnos_el_resto_queda_igual_y_la_ficha_original_no_se_toca():
    original = dict(FICHA)

    visible = g.ficha_visible(FICHA, puede_ver=False)

    assert original == FICHA
    assert visible == original | dict.fromkeys(("phone", "email", "notas", "extra_data"))
