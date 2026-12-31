"""Las notas de una ficha son internas del negocio: ni la web de reservas ni el bot las leen ni las devuelven.

La base ya se lo impide (los roles `web_reservas` y `bot_service` no tienen permiso sobre `end_customers.notas`, lo
prueba pgTAP). Este test cubre la otra punta: ningún código de esos canales ni de lo que comparten con ellos nombra la
columna, sus consultas sobre `end_customers` no piden todas las columnas y ningún modelo publicado por la web la tiene.
"""

import ast
import json
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CANALES = ("apps/web-backend/web_backend", "apps/bot/turnos_bot", "apps/enviador/enviador_app")
# Lo compartido que esos canales importan.
COMPARTIDO = ("apps/shared/turnos_dominio", "apps/shared/turnos_negocio", "apps/shared/turnos_queries")
_NOTAS = re.compile(r"\bnotas\b")


def _fuentes() -> list[Path]:
    return [
        ruta
        for carpeta in (*CANALES, *COMPARTIDO)
        for ruta in sorted((RAIZ / carpeta).rglob("*.py"))
        if "tests" not in ruta.relative_to(RAIZ).parts
    ]


def _textos(ruta: Path) -> list[str]:
    """Los literales de texto del archivo (las sentencias SQL), sin los docstrings."""
    arbol = ast.parse(ruta.read_text(encoding="utf-8"))
    docstrings = {
        id(n.body[0].value)
        for n in ast.walk(arbol)
        if isinstance(n, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and n.body
        and isinstance(n.body[0], ast.Expr)
    }
    return [
        n.value
        for n in ast.walk(arbol)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings
    ]


def _nombres(ruta: Path) -> set[str]:
    arbol = ast.parse(ruta.read_text(encoding="utf-8"))
    return {
        nombre
        for n in ast.walk(arbol)
        for nombre in (getattr(n, "id", None), getattr(n, "attr", None), getattr(n, "arg", None))
        if isinstance(nombre, str)
    }


def test_ningun_canal_publico_nombra_las_notas_ni_pide_la_ficha_entera():
    fuentes = _fuentes()
    assert len(fuentes) > 40
    culpables = []
    for ruta in fuentes:
        textos = _textos(ruta)
        sql_de_fichas = [t for t in textos if "end_customers" in t and re.search(r"\bselect\b", t, re.I)]
        if (
            "notas" in _nombres(ruta)
            or any(re.search(r"\bselect\b", t, re.I) and _NOTAS.search(t) for t in textos)
            or any(t == "notas" for t in textos)
            or any(re.search(r"select\s+(\*|ec?\.\*)[^;]*end_customers", t, re.I) for t in sql_de_fichas)
        ):
            culpables.append(ruta.relative_to(RAIZ).as_posix())
    assert culpables == []


def test_el_contrato_de_la_web_no_tiene_las_notas():
    contrato = json.loads((RAIZ / "contratos/web-backend.openapi.json").read_text(encoding="utf-8"))
    propiedades = {
        propiedad
        for esquema in contrato["components"]["schemas"].values()
        for propiedad in esquema.get("properties", {})
    }
    assert propiedades and "notas" not in propiedades
