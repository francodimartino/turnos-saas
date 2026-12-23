"""El tope por test de los tests de integración corta un test colgado en vez de esperar al límite del CI."""

import os
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]

TEST_COLGADO = """
import time

import pytest

pytestmark = pytest.mark.integracion


def test_que_no_termina():
    time.sleep(60)
"""


def test_un_test_de_integracion_colgado_se_corta_con_la_traza(tmp_path):
    (tmp_path / "test_colgado.py").write_text(TEST_COLGADO, encoding="utf-8")
    traza = tmp_path / "traza.txt"
    entorno = {
        **os.environ,
        "DATABASE_URL": "postgresql://sin-uso",  # solo para que el test no se salte
        "INTEGRACION_TIMEOUT_TEST": "2",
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
            "-c",
            str(RAIZ / "pyproject.toml"),
            "--rootdir",
            str(tmp_path),
            "-p",
            "no:cacheprovider",
        ],
        cwd=tmp_path,
        env=entorno,
        capture_output=True,
        text=True,
        timeout=40,
        check=False,
    )
    assert time.monotonic() - inicio < 30
    assert resultado.returncode != 0
    # La traza se lee de un archivo y no del stderr del hijo: en Windows con la máquina cargada el stderr podía llegar
    # vacío aunque el watchdog hubiera cortado (el proceso termina de golpe y el pipe no es una vía confiable).
    contenido = traza.read_text(encoding="utf-8")
    assert "Timeout (0:00:02)" in contenido
    assert "test_que_no_termina" in contenido
