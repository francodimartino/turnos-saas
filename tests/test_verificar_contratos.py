"""El chequeo de contratos y de tipos de la API corre en el CI y en la verificación local."""

import importlib.util
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _leer(ruta: str) -> str:
    return (RAIZ / ruta).read_text(encoding="utf-8")


def _cargar_verificar():
    spec = importlib.util.spec_from_file_location("verificar", RAIZ / "scripts" / "verificar.py")
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_el_ci_verifica_los_contratos_en_el_job_de_pytest():
    ci = _leer(".github/workflows/ci.yml")
    job = ci[ci.index("  python:") : ci.index("  integracion:")]
    assert "python scripts/contrato_openapi.py --verificar" in job
    assert "python scripts/contrato_permisos.py --verificar" in job
    assert "npm run api:generar" in job  # el mensaje dice cómo regenerar


def test_el_ci_verifica_los_tipos_de_cada_frontend():
    ci = _leer(".github/workflows/ci.yml")
    job = ci[ci.index("  frontends:") : ci.index("  aislamiento-rls:")]
    assert "npm run api:verificar" in job
    assert (
        "app: [dashboard-frontend, admin-frontend, web-frontend]" in job
    )  # la plantilla no se construye aparte: la cubre su test de copia
    assert "matrix.app == 'admin-frontend-template'" not in job


def test_el_ci_dispara_los_frontends_si_cambian_el_contrato_o_los_backends():
    ci = _leer(".github/workflows/ci.yml")
    linea = next(
        ln for ln in ci.splitlines() if "grep -Eq" in ln and "admin-frontend-template" in ln and "package" in ln
    )
    for patron in ("^contratos/", "^apps/(dashboard|admin|web)-backend/"):
        assert patron in linea


def test_verificar_corre_contratos_y_tipos_de_la_api():
    fuente = _leer("scripts/verificar.py")
    cuerpo = fuente[fuente.index("def tests()") : fuente.index("def build()")]
    assert cuerpo.index("pytest") < cuerpo.index("contratos()") < cuerpo.index("tests_frontends()")
    assert "contrato_openapi.py" in fuente and "contrato_permisos.py" in fuente
    assert '"api:verificar"' in fuente
    assert fuente.count("verificar_tipos_api(") >= 3  # definición + modos tests y build


def test_los_frontends_tienen_api_verificar():
    for app in (
        "apps/dashboard-frontend",
        "apps/admin-frontend",
        "apps/web-frontend",
        "platform/admin-frontend-template",
    ):  # la plantilla, copia de la fuente
        assert re.search(r'"api:verificar":', _leer(f"{app}/package.json")), app


def test_contratos_omite_el_openapi_con_otro_python(monkeypatch, capsys):
    verificar = _cargar_verificar()
    llamados = []
    monkeypatch.setattr(verificar, "correr", lambda cmd, cwd=None: llamados.append(cmd[1]) or 0)
    monkeypatch.setattr(sys, "version_info", (3, 10, 6, "final", 0))
    assert verificar.contratos() == 0
    assert llamados == ["scripts/contrato_permisos.py"]
    salida = capsys.readouterr().out
    assert "Contrato OpenAPI OMITIDO" in salida and "3.12" in salida


def test_contratos_corre_el_openapi_con_el_python_del_lock(monkeypatch):
    verificar = _cargar_verificar()
    llamados = []
    monkeypatch.setattr(verificar, "correr", lambda cmd, cwd=None: llamados.append(cmd[1]) or 0)
    monkeypatch.setattr(sys, "version_info", (3, 12, 1, "final", 0))
    assert verificar.contratos() == 0
    assert llamados == ["scripts/contrato_permisos.py", "scripts/contrato_openapi.py"]


def test_agents_documenta_el_flujo_de_contratos():
    agents = _leer("AGENTS.md")
    assert "api:verificar" in agents and "Python 3.12" in agents
    assert "OMITIDO" in agents


def _verificar_con_un_frontend(monkeypatch, tmp_path, rc_por_comando=None):
    """verificar.py apuntando a un frontend de mentira; devuelve los comandos que correría."""
    verificar = _cargar_verificar()
    carpeta = tmp_path / "apps" / "mi-frontend"
    (carpeta / "node_modules").mkdir(parents=True)
    (carpeta / "package.json").write_text("{}", encoding="utf-8")
    (carpeta / "package-lock.json").write_text("{}", encoding="utf-8")
    (carpeta / "node_modules" / ".package-lock.json").write_text("{}", encoding="utf-8")  # ya instalado
    monkeypatch.setattr(verificar, "RAIZ", tmp_path)
    monkeypatch.setattr(verificar, "FRONTENDS", ["apps/mi-frontend"])
    monkeypatch.setattr(verificar.shutil, "which", lambda nombre: "npm")
    comandos: list[list[str]] = []

    def falso(cmd, cwd=None):
        comandos.append(cmd[1:])
        return (rc_por_comando or {}).get(" ".join(cmd[1:]), 0)

    monkeypatch.setattr(verificar, "correr", falso)
    return verificar, comandos


def test_verificar_corre_lint_test_y_tipos_de_la_api_en_cada_frontend(monkeypatch, tmp_path):
    verificar, comandos = _verificar_con_un_frontend(monkeypatch, tmp_path)
    assert verificar.tests_frontends() == 0
    assert comandos == [
        ["run", "lint", "--if-present"],
        ["test", "--if-present"],
        ["run", "api:verificar", "--if-present"],
    ]


def test_verificar_corta_si_el_lint_de_un_frontend_falla(monkeypatch, tmp_path):
    verificar, comandos = _verificar_con_un_frontend(monkeypatch, tmp_path, {"run lint --if-present": 1})
    assert verificar.tests_frontends() == 1
    assert comandos == [["run", "lint", "--if-present"]]


def test_el_ci_y_verificar_corren_el_lint_de_los_frontends():
    ci = _leer(".github/workflows/ci.yml")
    assert ci.index("npm run lint --if-present") < ci.index("npm test --if-present")
    fuente = _leer("scripts/verificar.py")
    assert '"run", "lint", "--if-present"' in fuente


def test_el_ci_verifica_el_contrato_del_web_backend_y_verificar_tambien():
    """El generador arma los tres backends; el CI y `verificar.py` lo corren con `--verificar` y compara los tres."""
    generador = _leer("scripts/contrato_openapi.py")
    for contrato in ("dashboard-backend", "admin-backend", "web-backend"):
        assert f'"{contrato}.openapi.json"' in generador
        assert (RAIZ / "contratos" / f"{contrato}.openapi.json").is_file()
    assert "contrato_openapi.py" in _leer("scripts/verificar.py")
    assert "scripts/contrato_openapi.py --verificar" in _leer(".github/workflows/ci.yml")
