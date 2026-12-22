"""Verificación local del proyecto: mismos chequeos que el CI.

Uso: python scripts/verificar.py tests | build

- tests: `ruff check .`, `ruff format --check .` y `mypy` (lint, formato y tipos del CI), pytest,
  los contratos (`contrato_permisos.py --verificar` y `contrato_openapi.py --verificar`), `npm run lint`, `npm test` y
  `npm run api:verificar` (tipos de la API al día con el contrato) de cada frontend con package.json y,
  si hay Supabase local levantado, `supabase test db`.
- build: typecheck, `npm run api:verificar` y build de cada frontend con package.json (no hace nada si no hay).

El contrato OpenAPI depende de las versiones de FastAPI y Pydantic del lock (Python 3.12): con otro
Python el chequeo se omite con un aviso, porque daría diferencias que no son reales.

Antes de correr npm en un frontend se instalan sus dependencias con `npm ci` si falta
node_modules o si package-lock.json es más nuevo que lo instalado.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PYTHON_DEL_LOCK = (3, 12)
# La plantilla platform/admin-frontend-template es copia exacta de apps/admin-frontend (la verifica un test de pytest):
# no se construye aparte.
FRONTENDS = ["apps/dashboard-frontend", "apps/admin-frontend", "apps/web-frontend"]


# Site key de prueba de Cloudflare Turnstile (pública, siempre pasa): el build de producción del web-frontend exige
# VITE_TURNSTILE_SITE_KEY, y esta verificación no publica nada, así que usa la de prueba si no hay otra cargada.
CLAVE_TURNSTILE_DE_PRUEBA = "1x00000000000000000000AA"


def correr(cmd: list[str], cwd: Path = RAIZ, env: dict[str, str] | None = None) -> int:
    print("$", " ".join(cmd), flush=True)
    return subprocess.call(cmd, cwd=cwd, env=env)


def entorno_de_build() -> dict[str, str]:
    """Entorno del build de los frontends: el actual, con la clave de prueba de Turnstile si falta o está vacía."""
    entorno = dict(os.environ)
    if not entorno.get("VITE_TURNSTILE_SITE_KEY", "").strip():
        entorno["VITE_TURNSTILE_SITE_KEY"] = CLAVE_TURNSTILE_DE_PRUEBA
    return entorno


def frontends_con_paquete() -> list[Path]:
    return [RAIZ / a for a in FRONTENDS if (RAIZ / a / "package.json").exists()]


def instalar_dependencias(carpeta: Path, npm: str) -> int:
    """`npm ci` si falta node_modules o el lockfile cambió desde la última instalación."""
    instalado = carpeta / "node_modules" / ".package-lock.json"
    lock = carpeta / "package-lock.json"
    if instalado.exists() and (not lock.exists() or instalado.stat().st_mtime >= lock.stat().st_mtime):
        return 0
    # Sin scripts de instalación, igual que el CI: ningún frontend los necesita.
    return correr([npm, "ci" if lock.exists() else "install", "--ignore-scripts"], cwd=carpeta)


def tests_frontends() -> int:
    carpetas = frontends_con_paquete()
    if not carpetas:
        print("Frontends: sin package.json todavía.")
        return 0
    npm = shutil.which("npm")
    if not npm:
        print("npm no está disponible")
        return 1
    for carpeta in carpetas:
        rc = (
            instalar_dependencias(carpeta, npm)
            or correr([npm, "run", "lint", "--if-present"], cwd=carpeta)
            or correr([npm, "test", "--if-present"], cwd=carpeta)
        )
        if rc == 0:
            rc = verificar_tipos_api(carpeta, npm)
        if rc != 0:
            return rc
    return 0


def verificar_tipos_api(carpeta: Path, npm: str) -> int:
    """`npm run api:verificar`: los tipos generados del frontend coinciden con `contratos/`. Igual que en el CI."""
    rc = correr([npm, "run", "api:verificar", "--if-present"], cwd=carpeta)
    if rc != 0:
        print(
            f"Los tipos de la API de {carpeta.name} no coinciden con el contrato: "
            "regeneralos con `npm run api:generar` en esa carpeta y commitealos."
        )
    return rc


def contratos(raiz: Path = RAIZ) -> int:
    """Contratos de permisos y OpenAPI al día (`--verificar` de sus generadores), como el CI.

    El esquema OpenAPI sale de las versiones de FastAPI y Pydantic del lock (Python 3.12): con otro Python
    se omite el contrato OpenAPI con un aviso, para no dar falsos positivos. El de permisos no depende de eso.
    """
    rc = correr([sys.executable, "scripts/contrato_permisos.py", "--verificar"], cwd=raiz)
    if rc != 0:
        print("Regeneralo con `python scripts/contrato_permisos.py` y commitealo.")
        return rc
    if sys.version_info[:2] != PYTHON_DEL_LOCK:
        actual = ".".join(map(str, sys.version_info[:3]))
        print(
            f"Contrato OpenAPI OMITIDO: este Python es {actual} y el contrato se genera con el entorno del lock "
            f"(Python {PYTHON_DEL_LOCK[0]}.{PYTHON_DEL_LOCK[1]}, `pip install -r requirements-dev.lock`); "
            "se verifica en el CI."
        )
        return 0
    rc = correr([sys.executable, "scripts/contrato_openapi.py", "--verificar"], cwd=raiz)
    if rc != 0:
        print(
            "Regeneralo con `python scripts/contrato_openapi.py`, luego los tipos con "
            "`npm run api:generar` en cada frontend, y commitea los tres."
        )
    return rc


def lint(raiz: Path = RAIZ) -> int:
    """`ruff check .` y `ruff format --check .` con la configuración de pyproject.toml, como el CI. No se saltea."""
    if subprocess.run([sys.executable, "-m", "ruff", "--version"], cwd=raiz, capture_output=True).returncode != 0:
        print(
            "ruff no está instalado: instalalo con `python -m pip install ruff` "
            "(el procedimiento completo: `pip install -r requirements-dev.lock && pip install --no-deps -e .`)."
        )
        return 1
    rc = correr([sys.executable, "-m", "ruff", "check", "."], cwd=raiz)
    if rc != 0:
        return rc
    return correr([sys.executable, "-m", "ruff", "format", "--check", "."], cwd=raiz)


def tipos(raiz: Path = RAIZ) -> int:
    """`mypy` con las carpetas y la configuración de pyproject.toml, igual que el CI. No se saltea."""
    if subprocess.run([sys.executable, "-m", "mypy", "--version"], cwd=raiz, capture_output=True).returncode != 0:
        print(
            "mypy no está instalado: instalalo con `python -m pip install mypy` "
            "(el procedimiento completo: `pip install -r requirements-dev.lock && pip install --no-deps -e .`)."
        )
        return 1
    return correr([sys.executable, "-m", "mypy"], cwd=raiz)


def tests() -> int:
    rc = lint()
    if rc != 0:
        return rc

    rc = tipos()
    if rc != 0:
        return rc

    rc = correr([sys.executable, "-m", "pytest"])
    if rc == 5:  # todavía no hay tests: no es un fallo
        rc = 0
    if rc != 0:
        return rc

    rc = contratos()
    if rc != 0:
        return rc

    rc = tests_frontends()
    if rc != 0:
        return rc

    # La CLI de Supabase solo ve supabase/: los tests de platform/infra se copian a supabase/tests.
    for f in (RAIZ / "platform/infra/pgtap-tests").glob("*.sql"):
        shutil.copy(f, RAIZ / "supabase/tests" / f"platform_{f.name}")
    if not any((RAIZ / "supabase/tests").glob("*.sql")):
        print("pgTAP: no hay tests .sql todavía.")
        return 0
    supabase = shutil.which("supabase")
    if not supabase:
        print("pgTAP OMITIDO: falta la CLI de Supabase (se corre en el CI).")
        return 0
    estado = subprocess.run([supabase, "status"], cwd=RAIZ, capture_output=True)
    if estado.returncode != 0:
        print("pgTAP OMITIDO: Supabase local no está levantado (`supabase start`); se corre en el CI.")
        return 0
    return correr([supabase, "test", "db"])


def build() -> int:
    npm = shutil.which("npm")
    for app in FRONTENDS:
        carpeta = RAIZ / app
        if not (carpeta / "package.json").exists():
            print(f"{app}: sin package.json todavía.")
            continue
        if not npm:
            print("npm no está disponible")
            return 1
        rc = instalar_dependencias(carpeta, npm)
        if rc != 0:
            return rc
        rc = correr([npm, "run", "typecheck", "--if-present"], cwd=carpeta) or verificar_tipos_api(carpeta, npm)
        if rc == 0:
            rc = correr([npm, "run", "build", "--if-present"], cwd=carpeta, env=entorno_de_build())
        if rc != 0:
            return rc
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("tests", "build"):
        sys.exit("uso: python scripts/verificar.py tests|build")
    sys.exit(tests() if sys.argv[1] == "tests" else build())
