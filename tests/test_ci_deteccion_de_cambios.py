"""La detección de cambios del CI dispara los jobs correctos según los archivos de la PR.

Se ejecuta el script real del paso `detectar` de `.github/workflows/ci.yml` (no una copia de sus expresiones) con
una lista de archivos cambiados simulada, y se leen los outputs que escribe.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parent.parent
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(not BASH, reason="requiere bash")


def _script_detectar() -> str:
    ci = yaml.safe_load((RAIZ / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    paso = next(p for p in ci["jobs"]["cambios"]["steps"] if p.get("id") == "detectar")
    script = paso["run"]
    assert paso["env"] == {"EVENTO": "${{ github.event_name }}", "RAMA_BASE": "${{ github.base_ref }}"}
    assert '"$EVENTO"' in script and "origin/$RAMA_BASE...HEAD" in script
    return script


def _detectar(tmp_path: Path, archivos: list[str], evento: str = "pull_request") -> dict[str, str]:
    script = _script_detectar()
    # `git diff --name-only` devuelve la lista simulada; el resto del script corre tal cual.
    (tmp_path / "detectar.sh").write_text(
        'git() { printf "%s\\n" "$ARCHIVOS_FALSOS"; }\n' + script, encoding="utf-8", newline="\n"
    )
    salida = tmp_path / "salida.txt"
    salida.write_text("", encoding="utf-8")
    entorno = {
        **os.environ,
        "ARCHIVOS_FALSOS": "\n".join(archivos),
        "GITHUB_OUTPUT": "salida.txt",
        "EVENTO": evento,  # las variables que el paso declara en `env:`
        "RAMA_BASE": "main",
    }
    resultado = subprocess.run(  # noqa: S603 - bash del PATH y un script generado por el propio test
        [BASH, "detectar.sh"],
        cwd=tmp_path,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert resultado.returncode == 0, resultado.stderr
    return dict(linea.split("=", 1) for linea in salida.read_text(encoding="utf-8").split() if "=" in linea)


# archivos cambiados -> (frontends, db)
CASOS = {
    "solo web-frontend": (["apps/web-frontend/src/App.tsx"], "true", "false"),
    "solo dashboard-frontend": (["apps/dashboard-frontend/src/main.tsx"], "true", "false"),
    "solo admin-frontend": (["apps/admin-frontend/src/main.tsx"], "true", "false"),
    "solo la plantilla del admin": (["platform/admin-frontend-template/src/main.tsx"], "true", "false"),
    "solo el contrato del web-backend": (["contratos/web-backend.openapi.json"], "true", "false"),
    "solo el contrato del dashboard-backend": (["contratos/dashboard-backend.openapi.json"], "true", "false"),
    "solo permisos.json": (["contratos/permisos.json"], "true", "false"),
    "solo web-backend": (["apps/web-backend/web_backend/main.py"], "true", "true"),
    "solo dashboard-backend": (["apps/dashboard-backend/dashboard_backend/main.py"], "true", "true"),
    "solo admin-backend": (["apps/admin-backend/admin_backend/main.py"], "true", "true"),
    "solo enviador": (["apps/enviador/enviador_app/main.py"], "false", "true"),
    "solo el bot": (["apps/bot/turnos_bot/main.py"], "false", "true"),
    "solo una migracion": (["supabase/migrations/20261201000000_x.sql"], "false", "true"),
    "solo un test de Python": (["tests/test_despliegue.py"], "false", "true"),
    "solo package-lock en la raiz de un frontend": (["apps/web-frontend/package-lock.json"], "true", "false"),
    "solo el CI": ([".github/workflows/ci.yml"], "true", "true"),
    "solo documentacion": (["README.md", "docs/deploy.md"], "false", "false"),
}


@pytest.mark.parametrize("nombre", CASOS)
def test_la_pr_dispara_solo_los_jobs_que_corresponden(tmp_path, nombre):
    archivos, frontends, db = CASOS[nombre]
    assert _detectar(tmp_path, archivos) == {"frontends": frontends, "db": db}


def test_la_corrida_manual_corre_todo(tmp_path):
    assert _detectar(tmp_path, [], evento="workflow_dispatch") == {"frontends": "true", "db": "true"}


def test_el_contrato_dispara_los_frontends_pero_no_la_base(tmp_path):
    """El frontend deriva sus tipos del contrato: si cambia el contrato, `api:verificar` tiene que correr."""
    resultado = _detectar(tmp_path, ["contratos/web-backend.openapi.json"])
    assert resultado["frontends"] == "true"
    assert resultado["db"] == "false"


@pytest.mark.parametrize("documento", ["ARCHITECTURE.md", "AGENTS.md"])
def test_la_documentacion_nombra_todos_los_jobs_que_corren_siempre(documento):
    jobs = yaml.safe_load((RAIZ / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))["jobs"]
    # Sin `if` ni `needs` corren en toda PR; `cambios` es el detector que decide sobre los demás.
    siempre = {j["name"] for clave, j in jobs.items() if clave != "cambios" and not {"if", "needs"} & set(j)}
    texto = (RAIZ / documento).read_text(encoding="utf-8")
    frase = texto.split(" corren siempre")[0].rsplit(". ", 1)[-1]
    assert set(re.findall(r"`([^`]+)`", frase)) == siempre
