"""Fixtures comunes de los tests de integración que arman apps FastAPI en proceso."""

import pytest


@pytest.fixture(autouse=True)
def _origen_sin_verificar_en_los_tests(monkeypatch):
    """Las apps se arman sin Cloudflare por delante: la excepción de desarrollo desactiva la cabecera de origen.

    El bot (como los demás servicios) exige `ORIGEN_CABECERA_NOMBRE` y `ORIGEN_CABECERA_SECRETO` al armarse; la
    verificación de producción no se toca, solo se declara aquí que los tests corren fuera de ella."""
    monkeypatch.setenv("ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO", "1")
