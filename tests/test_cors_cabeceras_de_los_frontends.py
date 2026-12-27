"""Las cabeceras que manda cada frontend tienen que estar en el `allow_headers` del CORS de su backend.

Si una falta, el navegador hace el preflight, recibe un 400 y nunca manda el pedido real (pasó con `Idempotency-Key`
en la reserva de la web). Los tests de cada backend no lo ven: mandan la cabecera sin pasar por un preflight.
"""

import ast
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
APPS = (
    ("web-frontend", "web-backend/web_backend/app.py"),
    ("dashboard-frontend", "dashboard-backend/dashboard_backend/app.py"),
    ("admin-frontend", "admin-backend/admin_backend/app.py"),
)
# Lo que el navegador agrega solo y el CORS siempre admite: no hace falta listarlo.
SEGURAS = {"accept", "accept-language", "content-language"}
OBJETO_DE_CABECERAS = re.compile(r"\b(?:headers|cabeceras)\s*:\s*\{([^}]*)\}")
NOMBRE_ENTRE_COMILLAS = re.compile(r"""["']([A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*)["']\s*:""")


def cabeceras_que_manda(frontend: str) -> set[str]:
    """Nombres de cabecera de los objetos `headers:`/`cabeceras:` del código (sin tests ni contrato generado)."""
    nombres: set[str] = set()
    for ruta in (RAIZ / "apps" / frontend / "src").rglob("*.ts*"):
        if "generado" in ruta.parts or ".test." in ruta.name or ruta.suffix not in {".ts", ".tsx"}:
            continue
        for objeto in OBJETO_DE_CABECERAS.findall(ruta.read_text(encoding="utf-8")):
            nombres.update(n.lower() for n in NOMBRE_ENTRE_COMILLAS.findall(objeto))
    return nombres


def allow_headers_del_cors(app_py: str) -> set[str]:
    arbol = ast.parse((RAIZ / "apps" / app_py).read_text(encoding="utf-8"))
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.keyword) and nodo.arg == "allow_headers":
            return {str(v).lower() for v in ast.literal_eval(nodo.value)}
    raise AssertionError(f"{app_py} no declara allow_headers")


def test_el_frontend_de_la_web_manda_la_clave_de_idempotencia():
    # Guarda del propio test: si el extractor deja de ver la cabecera, la comparación de abajo no prueba nada.
    assert "idempotency-key" in cabeceras_que_manda("web-frontend")


@pytest.mark.parametrize(("frontend", "app_py"), APPS)
def test_el_cors_admite_todas_las_cabeceras_que_manda_el_frontend(frontend, app_py):
    faltan = cabeceras_que_manda(frontend) - SEGURAS - allow_headers_del_cors(app_py)
    assert not faltan, f"{frontend} manda {sorted(faltan)} y el CORS de {app_py} no las admite: el preflight daría 400"
