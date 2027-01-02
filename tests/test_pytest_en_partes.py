"""El CI reparte la suite en varios procesos: ninguna prueba puede quedar afuera ni un fallo perderse."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("pytest_en_partes", RAIZ / ".github" / "scripts" / "pytest_en_partes.py")
assert _SPEC and _SPEC.loader
en_partes = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(en_partes)

# Archivos de sobra como para que con 4 partes ninguna quede vacía.
PRUEBAS = {
    f"test_{letra}.py": f"def test_{letra}():\n    pass\n\ndef test_{letra}_2():\n    pass\n"
    for letra in "abcdefghijklmnop"
}


def _recolectadas(carpeta: Path, *opciones: str) -> list[str]:
    salida = subprocess.run(  # noqa: S603 - comando fijo del propio test
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *opciones],
        cwd=carpeta,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [linea for linea in salida.splitlines() if "::" in linea]


@pytest.fixture
def carpeta(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "conftest.py").write_bytes((RAIZ / "conftest.py").read_bytes())
    for nombre, texto in PRUEBAS.items():
        (tmp_path / nombre).write_text(texto, encoding="utf-8")
    return tmp_path


def test_las_partes_juntas_son_toda_la_suite_sin_repetir(carpeta):
    todas = _recolectadas(carpeta)
    partes = [_recolectadas(carpeta, "--parte", f"{i}/4") for i in range(1, 5)]

    assert len(todas) == 2 * len(PRUEBAS)
    assert all(partes)
    assert sorted(x for parte in partes for x in parte) == sorted(todas)


@pytest.mark.parametrize("roto", [None, "test_k.py"])
def test_un_fallo_en_cualquier_parte_hace_fallar_el_paso(carpeta, monkeypatch, capsys, roto):
    if roto:
        (carpeta / roto).write_text("def test_roto():\n    assert False\n", encoding="utf-8")
    monkeypatch.chdir(carpeta)

    assert en_partes.correr(4, [], [sys.executable, "-m", "pytest"]) == (1 if roto else 0)
    assert capsys.readouterr().out.count("::group::") == 4


def test_una_parte_colgada_se_corta_y_falla(capsys):
    colgado = [sys.executable, "-c", "import time; time.sleep(60)"]

    assert en_partes.correr(2, [], colgado, tope_seg=1) == 1
    assert "cortada a los 1 s" in capsys.readouterr().out


def test_el_ci_corre_la_suite_en_partes_dentro_de_su_tope():
    job = yaml.safe_load((RAIZ / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))["jobs"]["python"]
    assert any(p.get("run") == "python .github/scripts/pytest_en_partes.py 4" for p in job["steps"])
    assert job["timeout-minutes"] * 60 > en_partes.TOPE_SEG
