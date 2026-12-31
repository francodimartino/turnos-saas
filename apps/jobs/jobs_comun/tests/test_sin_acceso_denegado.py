"""Un job no tiene puerta de entrada: ningún módulo de los jobs emite `acceso_denegado` (y el docstring de eventos lo
dice)."""

import ast
from pathlib import Path

import jobs_comun.eventos as eventos

RAIZ_JOBS = Path(__file__).resolve().parents[2]


def _modulos_de_produccion():
    for ruta in sorted(RAIZ_JOBS.rglob("*.py")):
        partes = ruta.relative_to(RAIZ_JOBS).parts
        if "tests" not in partes and "__pycache__" not in partes:
            yield ruta


def _docstrings(arbol: ast.AST) -> set[int]:
    ids = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and nodo.body:
            primero = nodo.body[0]
            if isinstance(primero, ast.Expr) and isinstance(primero.value, ast.Constant):
                ids.add(id(primero.value))
    return ids


def _es_uso_del_evento(nodo: ast.AST, docstrings: set[int]) -> bool:
    if isinstance(nodo, ast.Attribute):
        return nodo.attr == "ACCESO_DENEGADO"
    if isinstance(nodo, ast.Constant):
        return nodo.value == "acceso_denegado" and id(nodo) not in docstrings
    if isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return nodo.name == "acceso_denegado"
    return False


def _usos_del_evento(arbol: ast.AST):
    docstrings = _docstrings(arbol)
    for nodo in ast.walk(arbol):
        if _es_uso_del_evento(nodo, docstrings):
            yield nodo.lineno


def test_hay_modulos_de_jobs_que_recorrer():
    assert len(list(_modulos_de_produccion())) >= 5


def test_ningun_modulo_de_los_jobs_emite_acceso_denegado():
    usos = {
        f"{ruta.relative_to(RAIZ_JOBS)}:{linea}"
        for ruta in _modulos_de_produccion()
        for linea in _usos_del_evento(ast.parse(ruta.read_text(encoding="utf-8")))
    }
    assert usos == set()


def test_el_docstring_de_eventos_dice_que_un_job_no_emite_acceso_denegado():
    doc = " ".join((eventos.__doc__ or "").split())
    assert "un job nunca emite `acceso_denegado`" in doc
