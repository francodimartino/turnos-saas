"""Los tests y los scripts filtran archivos por su ruta relativa a la raíz, nunca por la absoluta.

Con la ruta absoluta, el nombre de las carpetas donde está clonado el proyecto entra en el filtro: en una carpeta con
"test" o "admin" en el nombre (o llamada `tests`, `node_modules`, `web_backend`...) se saltea de más o de menos, y el
test falla o, peor, pasa sin mirar nada.

La regla que se verifica es la que se puede leer en el código: `.parts` sale de `relative_to(...)` o de una variable
llamada `relativa`, y lo mismo vale para buscar un texto dentro de una ruta.
"""

import ast
from pathlib import Path

import pytest
from git_aislado import run_git

RAIZ = Path(__file__).resolve().parents[1]
NOMBRES_DE_RUTA = {"p", "ruta", "archivo", "path", "carpeta", "fichero", "dockerfile"}


def _es_relativa(nodo: ast.expr) -> bool:
    if isinstance(nodo, ast.Name):
        return nodo.id == "relativa"
    return isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute) and nodo.func.attr == "relative_to"


def _texto_de_ruta(nodo: ast.expr) -> ast.expr | None:
    """La ruta que `nodo` convierte en texto (`x.as_posix()` o `str(ruta)`), si es eso."""
    if not isinstance(nodo, ast.Call):
        return None
    if isinstance(nodo.func, ast.Attribute) and nodo.func.attr == "as_posix":
        return nodo.func.value
    if isinstance(nodo.func, ast.Name) and nodo.func.id == "str" and len(nodo.args) == 1:
        ruta = nodo.args[0]
        return ruta if isinstance(ruta, ast.Name) and ruta.id in NOMBRES_DE_RUTA else None
    return None


def filtros_por_ruta_absoluta(codigo: str) -> list[int]:
    """Líneas de `codigo` que miran las partes o el texto de una ruta que no es relativa."""
    lineas = set()
    for nodo in ast.walk(ast.parse(codigo)):
        if isinstance(nodo, ast.Attribute) and nodo.attr == "parts" and not _es_relativa(nodo.value):
            lineas.add(nodo.lineno)
        if isinstance(nodo, ast.Compare) and isinstance(nodo.left, ast.Constant):
            for operador, derecha in zip(nodo.ops, nodo.comparators, strict=True):
                ruta = _texto_de_ruta(derecha)
                if isinstance(operador, (ast.In, ast.NotIn)) and ruta is not None and not _es_relativa(ruta):
                    lineas.add(nodo.lineno)
    return sorted(lineas)


@pytest.mark.parametrize(
    "codigo",
    [
        '"tests" not in ruta.parts',
        '{"tests", "node_modules"} & set(ruta.parts)',
        "IGNORADAS.intersection(p.parts)",
        '"admin" in p.as_posix()',
        '"test" not in str(ruta)',
    ],
)
def test_reconoce_un_filtro_sobre_la_ruta_absoluta(codigo):
    assert filtros_por_ruta_absoluta(codigo) == [1]


@pytest.mark.parametrize(
    "codigo",
    [
        '"tests" not in ruta.relative_to(RAIZ).parts',
        '{"tests"} & set(relativa.parts)',
        '"admin" in p.relative_to(RAIZ).as_posix()',
        '"passwd" not in str(pedido.url)',
    ],
)
def test_deja_pasar_un_filtro_sobre_la_ruta_relativa(codigo):
    assert filtros_por_ruta_absoluta(codigo) == []


def test_ningun_test_ni_script_filtra_por_la_ruta_absoluta():
    versionados = run_git("-C", str(RAIZ), "ls-files", "-z", "--", "*.py").stdout.split("\0")
    carpetas = {"tests", "scripts"}
    archivos = [
        relativa
        for relativa in map(Path, filter(None, versionados))
        if carpetas & set(relativa.parts[:-1]) or relativa.name == "conftest.py"
    ]
    assert len(archivos) > 100, archivos
    malos = [
        f"{relativa.as_posix()}:{linea}"
        for relativa in archivos
        for linea in filtros_por_ruta_absoluta((RAIZ / relativa).read_text(encoding="utf-8"))
    ]
    assert malos == []
