"""Patrón de capas de los backends: `rutas_*` solo traduce HTTP y los módulos de dominio no conocen FastAPI.

Un `rutas_*.py` válido define `router = APIRouter()` a nivel de módulo y sus endpoints son funciones de módulo; las
dependencias (pool, deps, config) se toman con `Depends` de `request.app.state`. Las fábricas `crear_router_*` y los
endpoints declarados dentro de una función son el patrón anterior y no se admiten en ningún `rutas_*.py`.
"""

import ast
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

METODOS_HTTP = {"get", "post", "put", "patch", "delete", "options", "head", "api_route", "websocket"}

# Módulos de dominio ya extraídos de su router: no importan fastapi (ni starlette). Cada módulo extraído agrega el suyo.
MODULOS_DE_DOMINIO_CONVERTIDOS = {
    "apps/web-backend/web_backend/acceso.py",
    "apps/web-backend/web_backend/cambios_turno.py",
    "apps/web-backend/web_backend/consultas.py",
    "apps/web-backend/web_backend/consultas_acceso.py",
    "apps/web-backend/web_backend/consultas_datos.py",
    "apps/web-backend/web_backend/consultas_reservas.py",
    "apps/web-backend/web_backend/datos_propios.py",
    "apps/web-backend/web_backend/esquemas_acceso.py",
    "apps/web-backend/web_backend/esquemas_reservas.py",
    "apps/web-backend/web_backend/externos.py",
    "apps/web-backend/web_backend/huecos.py",
    "apps/web-backend/web_backend/negocio.py",
    "apps/web-backend/web_backend/politica.py",
    "apps/web-backend/web_backend/reservas.py",
    "apps/web-backend/web_backend/respuestas_acceso.py",
    "apps/web-backend/web_backend/respuestas_error.py",
    "apps/web-backend/web_backend/respuestas_negocio.py",
    "apps/web-backend/web_backend/respuestas_reservas.py",
    "apps/dashboard-backend/dashboard_backend/avisos_negocio.py",
    "apps/dashboard-backend/dashboard_backend/avisos_turnos.py",
    "apps/dashboard-backend/dashboard_backend/catalogo_asignaciones.py",
    "apps/dashboard-backend/dashboard_backend/catalogo_profesionales.py",
    "apps/dashboard-backend/dashboard_backend/catalogo_servicios.py",
    "apps/dashboard-backend/dashboard_backend/cierre_turnos.py",
    "apps/dashboard-backend/dashboard_backend/conexion_calendar.py",
    "apps/dashboard-backend/dashboard_backend/disponibilidad.py",
    "apps/dashboard-backend/dashboard_backend/esquemas_avisos.py",
    "apps/dashboard-backend/dashboard_backend/esquemas_clientes.py",
    "apps/dashboard-backend/dashboard_backend/esquemas_turnos.py",
    "apps/dashboard-backend/dashboard_backend/gestion_clientes.py",
    "apps/dashboard-backend/dashboard_backend/gestion_turnos.py",
    "apps/dashboard-backend/dashboard_backend/idempotencia.py",
    "apps/dashboard-backend/dashboard_backend/settings_local.py",
    "apps/dashboard-backend/dashboard_backend/staff.py",
}


def _archivos_rutas() -> list[Path]:
    rutas = (RAIZ / "apps").rglob("rutas_*.py")
    return sorted(p for p in rutas if "node_modules" not in p.relative_to(RAIZ).parts)


def _rel(p: Path) -> str:
    return p.relative_to(RAIZ).as_posix()


def _es_decorador_de_endpoint(dec: ast.expr) -> bool:
    llamada = dec.func if isinstance(dec, ast.Call) else dec
    return isinstance(llamada, ast.Attribute) and llamada.attr in METODOS_HTTP


def _incumplimientos(ruta: Path) -> list[str]:
    arbol = ast.parse(ruta.read_text(encoding="utf-8"))
    problemas: list[str] = []
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.FunctionDef | ast.AsyncFunctionDef):
            if nodo.name.startswith("crear_router_"):
                problemas.append(f"línea {nodo.lineno}: fábrica {nodo.name}")
            for interno in ast.walk(nodo):
                if interno is nodo or not isinstance(interno, ast.FunctionDef | ast.AsyncFunctionDef):
                    continue
                if any(_es_decorador_de_endpoint(d) for d in interno.decorator_list):
                    problemas.append(f"línea {interno.lineno}: endpoint {interno.name} dentro de {nodo.name}")
    return sorted(set(problemas))


def test_los_rutas_no_usan_fabricas_ni_endpoints_anidados():
    archivos = {_rel(p): _incumplimientos(p) for p in _archivos_rutas()}
    assert archivos, "no se encontró ningún rutas_*.py"
    assert {k: v for k, v in archivos.items() if v} == {}


def test_el_detector_distingue_el_patron_viejo_del_nuevo(tmp_path):
    viejo = tmp_path / "rutas_x.py"
    viejo.write_text(
        "def crear_router_x(deps):\n    router = None\n    @router.get('/x')\n    async def ver():\n        return 1\n"
    )
    nuevo = tmp_path / "rutas_y.py"
    nuevo.write_text("router = None\n\n@router.get('/y')\nasync def ver():\n    return 1\n")
    assert len(_incumplimientos(viejo)) == 2
    assert _incumplimientos(nuevo) == []


def _importa_fastapi(ruta: Path) -> list[str]:
    encontrados = []
    for nodo in ast.walk(ast.parse(ruta.read_text(encoding="utf-8"))):
        nombres = []
        if isinstance(nodo, ast.Import):
            nombres = [a.name for a in nodo.names]
        elif isinstance(nodo, ast.ImportFrom) and nodo.module:
            nombres = [nodo.module]
        encontrados += [n for n in nombres if n.split(".")[0] in {"fastapi", "starlette"}]
    return encontrados


def test_los_modulos_de_dominio_convertidos_no_importan_fastapi():
    for rel in sorted(MODULOS_DE_DOMINIO_CONVERTIDOS):
        ruta = RAIZ / rel
        assert ruta.is_file(), f"{rel} no existe"
        assert _importa_fastapi(ruta) == [], rel
