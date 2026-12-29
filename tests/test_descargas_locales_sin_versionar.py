"""`downloaded_files/` es una carpeta de trabajo local y nunca se versiona.

La crea el plugin de pytest de SeleniumBase (su `dashboard.lock`) si está instalado en la máquina
donde se corren los tests, aunque el proyecto no lo use.
"""

from pathlib import Path

from git_aislado import run_git

RAIZ = Path(__file__).resolve().parents[1]


def test_no_hay_archivos_versionados_bajo_downloaded_files() -> None:
    versionados = run_git("ls-files", "--", "downloaded_files", cwd=RAIZ).stdout.splitlines()

    assert versionados == []


def test_gitignore_del_repo_ignora_downloaded_files() -> None:
    resultado = run_git("check-ignore", "-v", "--no-index", "downloaded_files/dashboard.lock", cwd=RAIZ, check=False)

    # La regla tiene que venir del .gitignore versionado, no de exclusiones propias de una máquina.
    assert resultado.stdout.startswith(".gitignore:")
