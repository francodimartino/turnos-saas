"""Las variables de entorno del job: las que lee el código son exactamente las declaradas, y las retiradas no quedan."""

import ast
import collections
import pathlib
import re

import jobs_vencimiento
from jobs_vencimiento.__main__ import VARIABLES_DE_ENTORNO

CARPETA = pathlib.Path(jobs_vencimiento.__file__).parent
RAIZ = next(p for p in CARPETA.parents if (p / "render.yaml").is_file())
NOMBRE_DE_VARIABLE = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+")
# Variables que el job leía cuando reclamaba y enviaba el outbox: hoy son del enviador (o ya no existen).
RETIRADAS = ("OUTBOX_LOTE", "OUTBOX_ARRIENDO_SEG", "OUTBOX_MAX_INTENTOS", "VENCIMIENTO_CONCURRENCIA",
             "VENCIMIENTO_PLAZO_SEG", "TELEGRAM_API_BASE_URL")  # fmt: skip


def _constantes_con_forma_de_variable(fuente: str) -> collections.Counter:
    """Cada texto con forma de variable de entorno (MAYUSCULAS_Y_GUIONES) que el código usa, sin contar docstrings."""
    arbol = ast.parse(fuente)
    docstrings = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and nodo.body:
            primero = nodo.body[0]
            if isinstance(primero, ast.Expr) and isinstance(primero.value, ast.Constant):
                docstrings.add(id(primero.value))
    return collections.Counter(
        nodo.value
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Constant)
        and isinstance(nodo.value, str)
        and id(nodo) not in docstrings
        and NOMBRE_DE_VARIABLE.fullmatch(nodo.value)
    )


def _usadas() -> collections.Counter:
    usadas: collections.Counter = collections.Counter()
    for ruta in CARPETA.glob("*.py"):
        usadas += _constantes_con_forma_de_variable(ruta.read_text(encoding="utf-8"))
    return usadas


def test_el_codigo_no_lee_ninguna_variable_que_no_este_declarada():
    sin_declarar = set(_usadas()) - VARIABLES_DE_ENTORNO
    assert not sin_declarar, f"el job lee variables que no figuran en VARIABLES_DE_ENTORNO: {sorted(sin_declarar)}"


def test_toda_variable_declarada_se_lee_en_alguna_parte():
    usadas = _usadas()
    # una vez en la declaración y al menos una más donde se lee
    sin_uso = {v for v in VARIABLES_DE_ENTORNO if usadas[v] < 2}
    assert not sin_uso, f"variables declaradas que el job no lee: {sorted(sin_uso)}"


def test_el_detector_encuentra_una_variable_no_declarada(tmp_path):
    fuente = 'import os\nx = os.environ.get("OUTBOX_LOTE")\ny = _entero("VENCIMIENTO_PLAZO_SEG", 1, 1, 2)\n'
    assert set(_constantes_con_forma_de_variable(fuente)) == {"OUTBOX_LOTE", "VENCIMIENTO_PLAZO_SEG"}
    doc = '"""Usa OUTBOX_LOTE."""\nz = 1\n'
    assert not _constantes_con_forma_de_variable(doc)


def test_las_variables_declaradas_figuran_en_el_ejemplo_de_entorno():
    ejemplo = (RAIZ / "apps/jobs/.env.example").read_text(encoding="utf-8")
    definidas = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", ejemplo, re.M))
    assert definidas >= VARIABLES_DE_ENTORNO, sorted(VARIABLES_DE_ENTORNO - definidas)


def test_las_variables_del_blueprint_y_de_la_guia_de_despliegue_son_las_declaradas():
    import yaml

    blueprint = yaml.safe_load((RAIZ / "render.yaml").read_text(encoding="utf-8"))
    (servicio,) = [s for s in blueprint["services"] if s["name"] == "turnos-job-vencimiento"]
    del_blueprint = {v["key"] for v in servicio["envVars"]} - {"PYTHON_VERSION"}
    assert del_blueprint <= VARIABLES_DE_ENTORNO, sorted(del_blueprint - VARIABLES_DE_ENTORNO)
    guia = (RAIZ / "docs/deploy.md").read_text(encoding="utf-8")
    seccion = guia.split("### turnos-job-vencimiento", 1)[1].split("\n### ", 1)[0]
    en_guia = set(re.findall(r"`([A-Z][A-Z0-9_]+)`", seccion))
    assert en_guia == VARIABLES_DE_ENTORNO, (
        sorted(en_guia - VARIABLES_DE_ENTORNO),
        sorted(VARIABLES_DE_ENTORNO - en_guia),
    )


def test_las_variables_retiradas_no_quedan_en_la_configuracion_del_job():
    ejemplo = (RAIZ / "apps/jobs/.env.example").read_text(encoding="utf-8")
    guia = (RAIZ / "docs/deploy.md").read_text(encoding="utf-8")
    seccion = guia.split("### turnos-job-vencimiento", 1)[1].split("\n### ", 1)[0]
    compose = (RAIZ / "local/docker-compose.yml").read_text(encoding="utf-8")
    job_local = compose.split("job-vencimiento:", 1)[1].split("\n\n", 1)[0]
    for variable in RETIRADAS:
        assert variable not in ejemplo, variable
        assert variable not in seccion, variable
        assert variable not in job_local, variable
