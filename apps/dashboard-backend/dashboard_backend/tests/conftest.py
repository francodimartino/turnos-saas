"""Fixtures comunes de los tests del backend del panel."""

import pytest

from dashboard_backend import staff


@pytest.fixture(autouse=True)
def _sin_espera_minima_de_invitaciones(monkeypatch: pytest.MonkeyPatch) -> None:
    """La duración mínima de una invitación (1,5 s) enlentecería toda la suite: los tests que la verifican la fijan."""
    monkeypatch.setattr(staff, "DURACION_MINIMA_INVITACION_SEG", 0.0)
