"""Todo `httpx.AsyncClient(` de producción de las aplicaciones sale por un transporte seguro.

Análisis estático de los `.py` versionados de `apps/` (sin tests): cada llamada a `AsyncClient(` tiene que pasar el
argumento `transport=`, que arma `turnos_seguridad_http.transporte_seguro_para` o `TransporteSeguro`. Un cliente sin
transporte hablaría con cualquier host, también con una IP privada o de metadatos. Los clientes que reciben su
transporte por parámetro (inyectado desde afuera) lo declaran con el mismo argumento.
"""

import ast
from pathlib import Path

from git_aislado import run_git

RAIZ = Path(__file__).resolve().parent.parent
APLICACIONES = ("bot", "enviador", "jobs", "dashboard-backend", "admin-backend", "web-backend", "shared")


def _produccion() -> list[Path]:
    salida = run_git("ls-files", "-z", "apps/*.py", cwd=RAIZ).stdout
    archivos = []
    for relativa in salida.split("\0"):
        partes = relativa.split("/")
        if not relativa or "tests" in partes or partes[-1].startswith(("test_", "soporte", "conftest")):
            continue
        if len(partes) > 1 and partes[1] in APLICACIONES and (RAIZ / relativa).is_file():
            archivos.append(RAIZ / relativa)
    return archivos


def _es_cliente_async(nodo: ast.Call) -> bool:
    func = nodo.func
    return (isinstance(func, ast.Attribute) and func.attr == "AsyncClient") or (
        isinstance(func, ast.Name) and func.id == "AsyncClient"
    )


def test_el_analisis_ve_los_clientes_de_las_aplicaciones():
    nombres = {r.relative_to(RAIZ).as_posix() for r in _produccion()}
    assert "apps/bot/turnos_bot/compartido.py" in nombres
    assert "apps/dashboard-backend/dashboard_backend/calendario.py" in nombres
    assert "apps/enviador/enviador_app/app.py" in nombres
    assert "apps/jobs/jobs_purga/__main__.py" in nombres


def test_ningun_cliente_async_de_produccion_se_arma_sin_transporte_seguro():
    sin_transporte = []
    vistos = 0
    for ruta in _produccion():
        for nodo in ast.walk(ast.parse(ruta.read_text(encoding="utf-8"))):
            if isinstance(nodo, ast.Call) and _es_cliente_async(nodo):
                vistos += 1
                if "transport" not in {k.arg for k in nodo.keywords}:
                    sin_transporte.append(f"{ruta.relative_to(RAIZ).as_posix()}:{nodo.lineno}")
    assert vistos >= 6, "el análisis dejó de ver los clientes: revisar el filtro de archivos"
    assert not sin_transporte, f"clientes HTTP sin transporte seguro: {sin_transporte}"
