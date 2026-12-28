"""El tope por test de los tests de integración corta un test colgado en vez de esperar al límite del CI."""

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]

CONFIG_PYTEST = """[pytest]
asyncio_mode = auto
markers =
    integracion: necesita Supabase local levantado
"""

TEST_COLGADO = """
import time

import pytest

pytestmark = pytest.mark.integracion


def test_que_no_termina():
    time.sleep(60)
"""


@pytest.fixture
def directorio_aislado():
    """Proyecto hijo dentro de una carpeta contenedora propia, sin vecinos.

    Si el archivo de configuración queda fuera de la carpeta del proyecto, el pytest hijo recorre al colectar los
    hermanos de esa carpeta. En `%TEMP%` esos hermanos son de otros procesos que los crean y borran a la vez: el hijo
    moría en la colección con FileNotFoundError, sin llegar a armar el watchdog, y la traza quedaba vacía. El
    contenedor propio, más el `pytest.ini` dentro del proyecto (ver el test), elimina esa carrera.
    """
    contenedor = Path(tempfile.mkdtemp(prefix="tope_integracion_"))
    proyecto = contenedor / "proyecto"
    proyecto.mkdir()
    try:
        yield proyecto
    finally:
        shutil.rmtree(contenedor, ignore_errors=True)


def test_un_test_de_integracion_colgado_se_corta_con_la_traza(directorio_aislado):
    tmp_path = directorio_aislado
    (tmp_path / "pytest.ini").write_text(CONFIG_PYTEST, encoding="utf-8")
    (tmp_path / "test_colgado.py").write_text(TEST_COLGADO, encoding="utf-8")
    traza = tmp_path / "traza.txt"
    entorno = {
        **os.environ,
        "DATABASE_URL": "postgresql://sin-uso",  # solo para que el test no se salte
        "INTEGRACION_TIMEOUT_TEST": "5",
        "INTEGRACION_TRAZA_ARCHIVO": str(traza),
        "PYTHONPATH": str(RAIZ),
    }
    inicio = time.monotonic()
    resultado = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-m",
            "pytest",
            str(tmp_path / "test_colgado.py"),
            "-p",
            "conftest",
            "-p",
            "no:cacheprovider",
        ],
        cwd=tmp_path,
        env=entorno,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert time.monotonic() - inicio < 60
    assert resultado.returncode != 0
    # La traza se lee de un archivo y no del stderr del hijo: en Windows con la máquina cargada el stderr podía llegar
    # vacío aunque el watchdog hubiera cortado (el proceso termina de golpe y el pipe no es una vía confiable).
    contenido = traza.read_text(encoding="utf-8")
    diagnostico = f"traza={contenido!r} rc={resultado.returncode} stdout={resultado.stdout[-1500:]!r}"
    assert "Timeout (0:00:05)" in contenido, diagnostico
    assert "test_que_no_termina" in contenido, diagnostico
