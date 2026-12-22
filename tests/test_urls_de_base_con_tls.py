"""Toda URL de base de ejemplo en la documentación y en los `.env.example` exige TLS.

Una URL `postgres://` o `postgresql://` tiene que llevar `sslmode=require`, `verify-ca` o `verify-full`. La única
excepción es una URL de la base local, que se marca con `sin-tls-desarrollo-local` en la misma línea (por ejemplo,
como comentario o en un texto que la acompañe).
"""

import re
from pathlib import Path
from urllib.parse import parse_qsl

RAIZ = Path(__file__).resolve().parent.parent
MARCA_LOCAL = "sin-tls-desarrollo-local"
MODOS = {"require", "verify-ca", "verify-full"}
URL = re.compile(r"""postgres(?:ql)?://[^\s`'"<>]*(?:<[^>\s]*>[^\s`'"<>]*)*""")


def _archivos() -> list[Path]:
    return [
        *sorted((RAIZ / "docs").glob("*.md")),
        *sorted(RAIZ.glob(".env.example")),
        *sorted(RAIZ.glob("apps/*/.env.example")),
    ]


def _exige_tls(url: str) -> bool:
    consulta = url.partition("?")[2]
    return dict(parse_qsl(consulta)).get("sslmode") in MODOS


def _sin_tls() -> list[str]:
    faltas = []
    for archivo in _archivos():
        for numero, linea in enumerate(archivo.read_text(encoding="utf-8").splitlines(), 1):
            if MARCA_LOCAL in linea:
                continue
            faltas += [
                f"{archivo.relative_to(RAIZ).as_posix()}:{numero}" for url in URL.findall(linea) if not _exige_tls(url)
            ]
    return faltas


def test_se_revisan_la_documentacion_y_los_ejemplos():
    nombres = {a.relative_to(RAIZ).as_posix() for a in _archivos()}
    assert "docs/deploy.md" in nombres and "apps/bot/.env.example" in nombres


def test_toda_url_de_base_de_ejemplo_exige_tls():
    assert _sin_tls() == []


def test_el_detector_distingue_con_y_sin_tls():
    assert _exige_tls("postgresql://r:p@h:6543/postgres?sslmode=require")
    assert _exige_tls("postgresql://r@h/db?application_name=a&sslmode=verify-full")
    for url in ("postgresql://r@h/db", "postgresql://r@h/db?sslmode=disable", "postgresql://r@h/db?sslmode=prefer"):
        assert not _exige_tls(url)
