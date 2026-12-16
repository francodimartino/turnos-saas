"""La versión de la política que conoce el servicio es la que declara el frontend."""

import re
from pathlib import Path

from web_backend.politica import MAX_LARGO_VERSION, VERSION_POLITICA

FRONTEND = Path(__file__).resolve().parents[3] / "web-frontend" / "src" / "politica.ts"


def test_la_version_del_servicio_es_la_del_frontend():
    fuente = FRONTEND.read_text(encoding="utf-8")
    declaradas = re.findall(r'export const VERSION_POLITICA\s*=\s*"([^"]+)"', fuente)
    assert declaradas == [VERSION_POLITICA]


def test_la_version_cabe_en_la_columna():
    assert 1 <= len(VERSION_POLITICA) <= MAX_LARGO_VERSION
    assert VERSION_POLITICA.strip() == VERSION_POLITICA
