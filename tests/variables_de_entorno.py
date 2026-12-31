"""Qué variables de entorno lee cada servicio, obtenidas de su código.

Se recorre el código de la app y, desde ahí, solo las funciones, clases y constantes de `apps/shared` y `platform/` que
usa (por nombre, en cadena). Recorrer módulos enteros no sirve: importar un paquete compartido arrastra lecturas de
otros servicios. De lo recorrido se toman los textos con forma de nombre de variable (`ALGO_ASI`).
"""

import ast
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
FORMA = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+")
# Las pone la plataforma de hosting en cada proceso: nadie las carga a mano.
DE_LA_PLATAFORMA = {"RENDER", "RENDER_GIT_COMMIT", "PORT"}
# Textos con forma de variable que no lo son.
NO_SON_VARIABLES = {"NO_TOCAR"}

SERVICIOS = {
    "bot": ("apps/bot/turnos_bot",),
    "dashboard-backend": ("apps/dashboard-backend/dashboard_backend",),
    "admin-backend": ("apps/admin-backend/admin_backend",),
    "web-backend": ("apps/web-backend/web_backend",),
    "enviador": ("apps/enviador/enviador_app",),
    "job-purga": ("apps/jobs/jobs_purga", "apps/jobs/jobs_comun"),
    "job-vencimiento": ("apps/jobs/jobs_vencimiento", "apps/jobs/jobs_comun"),
}


def _arboles(carpetas) -> list[ast.Module]:
    return [
        ast.parse(ruta.read_text(encoding="utf-8"))
        for carpeta in carpetas
        for ruta in sorted((RAIZ / carpeta).rglob("*.py"))
        if "tests" not in ruta.relative_to(RAIZ).parts and ruta.name != "testing.py"
    ]


def _destinos(nodo: ast.AST) -> list[str]:
    if not isinstance(nodo, ast.Assign | ast.AnnAssign) or nodo.value is None:
        return []
    destinos = nodo.targets if isinstance(nodo, ast.Assign) else [nodo.target]
    return [d.id for d in destinos if isinstance(d, ast.Name)]


@dataclass(frozen=True)
class _Modulo:
    """Lo que un módulo puede nombrar: lo que importa y lo que define arriba de todo. Un parámetro o una variable local
    que se llame igual que una función compartida no cuenta como usarla."""

    importados: frozenset[str]
    propios: dict[str, list[ast.AST]]


def _modulo(arbol: ast.Module) -> _Modulo:
    importados: set[str] = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import | ast.ImportFrom):
            importados.update(alias.asname or alias.name.split(".")[0] for alias in nodo.names)
    propios: dict[str, list[ast.AST]] = {}
    for nodo in arbol.body:
        if isinstance(nodo, ast.FunctionDef | ast.AsyncFunctionDef):
            propios.setdefault(nodo.name, []).append(nodo)
        elif isinstance(nodo, ast.ClassDef):
            for hijo in nodo.body:
                # quien usa la clase usa sus métodos, menos `desde_entorno`, que hay que llamar para que lea
                es_lector = getattr(hijo, "name", None) == "desde_entorno"
                propios.setdefault(f"{nodo.name}.desde_entorno" if es_lector else nodo.name, []).append(hijo)
        elif "__all__" not in _destinos(nodo):
            for nombre in _destinos(nodo):
                propios.setdefault(nombre, []).append(nodo.value)
    return _Modulo(frozenset(importados), propios)


@cache
def _definiciones_compartidas() -> dict[str, list[tuple[ast.AST, _Modulo]]]:
    carpetas = ["apps/shared", *(f"platform/packages/{p.name}" for p in (RAIZ / "platform/packages").iterdir())]
    definiciones: dict[str, list[tuple[ast.AST, _Modulo]]] = {}
    for arbol in _arboles(carpetas):
        modulo = _modulo(arbol)
        for nombre, nodos in modulo.propios.items():
            definiciones.setdefault(nombre, []).extend((nodo, modulo) for nodo in nodos)
    return definiciones


def _sin_documentacion(nodo: ast.AST):
    docs = {id(n.value) for n in ast.walk(nodo) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
    return (n for n in ast.walk(nodo) if id(n) not in docs)


def _referencias(nodo: ast.AST):
    if isinstance(nodo, ast.Name):
        yield nodo.id, nodo.id
    elif isinstance(nodo, ast.Attribute) and isinstance(nodo.value, ast.Name):
        yield nodo.value.id, nodo.attr
        yield nodo.value.id, f"{nodo.value.id}.{nodo.attr}"


def variables_leidas(servicio: str) -> set[str]:
    definiciones = _definiciones_compartidas()
    pendientes: list[tuple[ast.AST, _Modulo]] = []
    for arbol in _arboles(SERVICIOS[servicio]):
        modulo = _modulo(arbol)
        pendientes += [(nodo, modulo) for nodo in arbol.body if "__all__" not in _destinos(nodo)]
    vistos: set[int] = set()
    variables: set[str] = set()
    while pendientes:
        raiz, modulo = pendientes.pop()
        for nodo in _sin_documentacion(raiz):
            if isinstance(nodo, ast.Constant) and isinstance(nodo.value, str) and FORMA.fullmatch(nodo.value):
                variables.add(nodo.value)
            for base, nombre in _referencias(nodo):
                if base in modulo.importados:
                    destinos = definiciones.get(nombre, [])
                elif base in modulo.propios or nombre in modulo.propios:
                    destinos = [(n, modulo) for n in modulo.propios.get(nombre, [])]
                else:
                    continue
                for destino in destinos:
                    if id(destino[0]) not in vistos:
                        vistos.add(id(destino[0]))
                        pendientes.append(destino)
    return variables - DE_LA_PLATAFORMA - NO_SON_VARIABLES
