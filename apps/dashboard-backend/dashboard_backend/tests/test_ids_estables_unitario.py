"""Con `pytest -n` todos los procesos tienen que recolectar los mismos ids de prueba."""

import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[4]
# Sus parámetros incluyen rutas con UUID al azar.
ARCHIVO = "apps/dashboard-backend/dashboard_backend/tests/test_clientes_unitario.py"


def _ids() -> list[str]:
    comando = [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", ARCHIVO]
    salida = subprocess.run(comando, cwd=RAIZ, capture_output=True, text=True, check=True, timeout=120).stdout  # noqa: S603 - comando fijo
    return [linea for linea in salida.splitlines() if "::" in linea]


def test_dos_recolecciones_dan_los_mismos_ids():
    primera = _ids()
    assert primera
    assert _ids() == primera
