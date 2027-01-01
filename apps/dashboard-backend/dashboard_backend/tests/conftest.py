"""Fixtures comunes de los tests del backend del panel."""

import re

import pytest

from dashboard_backend import staff


@pytest.fixture(autouse=True)
def _sin_espera_minima_de_invitaciones(monkeypatch: pytest.MonkeyPatch) -> None:
    """La duración mínima de una invitación (1,5 s) enlentecería toda la suite: los tests que la verifican la fijan."""
    monkeypatch.setattr(staff, "DURACION_MINIMA_INVITACION_SEG", 0.0)


_UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")


def pytest_make_parametrize_id(val: object) -> str | None:
    """Un UUID al azar dentro de un parámetro de texto no entra en el id de la prueba: con `pytest -n` cada proceso
    recolectaría ids distintos. Solo para texto imprimible: lo que devuelve esta función pytest no lo escapa."""
    if isinstance(val, str) and val.isascii() and val.isprintable() and _UUID.search(val):
        return _UUID.sub("uuid", val)
    return None
