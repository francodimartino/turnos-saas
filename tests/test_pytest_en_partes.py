"""El CI reparte la suite en varios procesos: ninguna prueba puede quedar afuera ni un fallo perderse."""

import os
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[1]
BASH = shutil.which("bash")
GUION = RAIZ / ".github" / "scripts" / "pytest-en-partes.sh"


def _parte(conftest, pedida: str, ids: list[str]) -> tuple[list[str], list[str]]:
    """Lo que queda y lo que se descarta al pedir una parte."""
    descartados: list = []
    config = SimpleNamespace(
        getoption=lambda _nombre: pedida,
        hook=SimpleNamespace(pytest_deselected=lambda items: descartados.extend(items)),
    )
    items = [SimpleNamespace(nodeid=i) for i in ids]
    conftest._dejar_solo_la_parte(config, items)
    return [i.nodeid for i in items], [i.nodeid for i in descartados]


def test_las_partes_juntas_son_toda_la_suite_sin_repetir(request):
    conftest = request.config.pluginmanager.get_plugin(str(RAIZ / "conftest.py"))
    ids = [f"tests/test_{archivo}.py::test_{n}" for archivo in range(40) for n in range(3)]

    partes = [_parte(conftest, f"{i}/4", ids) for i in range(1, 5)]

    assert all(propios for propios, _ in partes)
    assert sorted(x for propios, _ in partes for x in propios) == sorted(ids)
    for propios, ajenos in partes:
        assert sorted(propios + ajenos) == sorted(ids)
        # Un archivo no se parte entre dos procesos.
        assert not {x.split("::")[0] for x in propios} & {x.split("::")[0] for x in ajenos}
    with pytest.raises(pytest.UsageError):
        _parte(conftest, "5/4", ids)


@pytest.mark.skipif(not BASH or os.name == "nt", reason="requiere bash y timeout de Linux")
@pytest.mark.parametrize(
    ("falso", "codigo", "aviso"),
    [
        ("exit 0", 0, ""),
        ('[ "$2" != 2/3 ]', 1, "parte 2 (código 1)"),
        ("sleep 30", 1, "parte 1 (código 124)"),
    ],
    ids=["todo bien", "falla una parte", "una se cuelga"],
)
def test_un_fallo_en_cualquier_parte_hace_fallar_el_paso(tmp_path, falso, codigo, aviso):
    (tmp_path / "pytest").write_text(f"#!/usr/bin/env bash\n{falso}\n", encoding="utf-8")
    (tmp_path / "pytest").chmod(0o755)
    shutil.copy(GUION, tmp_path / "partes.sh")
    entorno = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}", "TOPE_SEG": "2"}

    # Todos los argumentos son texto fijo: el análisis de seguridad no necesita una excepción para este archivo.
    resultado = subprocess.run(
        ["bash", "partes.sh", "3"],  # noqa: S607 - el bash del PATH
        cwd=tmp_path,
        env=entorno,
        capture_output=True,
        text=True,
        check=False,
    )

    assert resultado.returncode == codigo, resultado.stdout
    assert resultado.stdout.count("::group::") == 3
    assert aviso in resultado.stdout


def test_el_ci_corre_la_suite_en_partes():
    job = yaml.safe_load((RAIZ / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))["jobs"]["python"]
    assert any(p.get("run") == "bash .github/scripts/pytest-en-partes.sh 4" for p in job["steps"])
    (tope,) = re.findall(r"TOPE_SEG:-(\d+)", GUION.read_text(encoding="utf-8"))
    # Queda al menos un minuto y medio para instalar, el lint y los contratos.
    assert int(tope) <= job["timeout-minutes"] * 60 - 90
