"""Los tests no abren conexiones con `asyncpg.connect(` directo: usan el helper de conexión del proyecto.

El helper (`_conectar_con_topes` del `conftest.py` raíz, expuesto por las fixtures `db_superuser`, `conectar_superuser`,
`conectar_dsn` y `conectar_como`) aplica los tiempos máximos y los ajustes de servidor, y cierra toda conexión al
terminar el test aunque falle. Una conexión directa se saltea esos topes y puede colgar el CI. Los scripts de `scripts/`
quedan fuera de la regla.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]

# Único archivo que puede abrir conexiones con asyncpg: define el helper.
HELPER = RAIZ / "conftest.py"

PATRON = re.compile(r"\basyncpg\.connect\s*\(")


def _archivos_de_test() -> list[Path]:
    candidatos = [
        *RAIZ.glob("conftest.py"),
        *(RAIZ / "tests").rglob("*.py"),
        *RAIZ.glob("apps/**/tests/**/*.py"),
        *RAIZ.glob("platform/**/tests/**/*.py"),
        *RAIZ.glob("apps/**/conftest.py"),
        *RAIZ.glob("platform/**/conftest.py"),
    ]
    return sorted({c for c in candidatos if c != HELPER and "node_modules" not in c.relative_to(RAIZ).parts})


def _infracciones(archivos: list[Path]) -> list[str]:
    return [
        f"{archivo.relative_to(RAIZ).as_posix()}:{numero}"
        for archivo in archivos
        for numero, linea in enumerate(archivo.read_text(encoding="utf-8").splitlines(), start=1)
        if PATRON.search(linea) and not linea.lstrip().startswith("#")
    ]


def test_ningun_test_abre_una_conexion_asyncpg_directa():
    archivos = [a for a in _archivos_de_test() if a != Path(__file__).resolve()]
    assert archivos
    assert not _infracciones(archivos), (
        "usar las fixtures de conexión del conftest (db_superuser, conectar_superuser, conectar_dsn, conectar_como): "
        + ", ".join(_infracciones(archivos))
    )


def test_el_helper_es_el_unico_que_conecta_y_aplica_los_topes():
    texto = HELPER.read_text(encoding="utf-8")
    assert len(PATRON.findall(texto)) == 1
    assert "command_timeout=TOPE_COMANDO_SEG" in texto
    assert "server_settings=_AJUSTES_SERVIDOR" in texto


def test_los_scripts_quedan_fuera_de_la_regla():
    assert not any("scripts" in a.relative_to(RAIZ).parts[:1] for a in _archivos_de_test())


def test_el_detector_encuentra_una_conexion_directa(tmp_path):
    malo = tmp_path / "test_malo.py"
    malo.write_text("conn = await asyncpg.connect(url)\n# asyncpg.connect(url) comentado\n", encoding="utf-8")
    # _infracciones relativiza contra RAIZ: se prueba el patrón y el filtro de comentarios directamente
    lineas = malo.read_text(encoding="utf-8").splitlines()
    assert PATRON.search(lineas[0])
    assert lineas[1].lstrip().startswith("#")
