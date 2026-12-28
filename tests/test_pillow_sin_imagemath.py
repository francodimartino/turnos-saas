"""Ningún código del repo usa `PIL.ImageMath`.

CVE-2026-137940 (GHSA-rr9w-vmjp-9cg9) afecta solo a `ImageMath` de Pillow y no tiene arreglo publicado. La
excepción de `.github/auditoria-excepciones.json` se sostiene en que solo se usan `Image` e `ImageOps` para el
logo: este test falla si alguien importa `ImageMath`, para que esa premisa no se rompa sin que se note.
"""

import ast
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
IGNORADAS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".mypy_cache", ".ruff_cache"}


def importa_imagemath(codigo: str) -> bool:
    """True si el código importa `PIL.ImageMath` de cualquier forma (`import`, `from`, con alias)."""
    for nodo in ast.walk(ast.parse(codigo)):
        if isinstance(nodo, ast.Import) and any(a.name.split(".")[:2] == ["PIL", "ImageMath"] for a in nodo.names):
            return True
        if isinstance(nodo, ast.ImportFrom) and nodo.level == 0 and nodo.module:
            if nodo.module.split(".")[:2] == ["PIL", "ImageMath"]:
                return True
            if nodo.module == "PIL" and any(a.name == "ImageMath" for a in nodo.names):
                return True
    return False


@pytest.mark.parametrize(
    "codigo",
    [
        "from PIL import ImageMath",
        "from PIL import Image, ImageMath as im",
        "import PIL.ImageMath",
        "from PIL.ImageMath import lambda_eval",
    ],
)
def test_el_detector_marca_cada_forma_de_importar_imagemath(codigo):
    assert importa_imagemath(codigo)


@pytest.mark.parametrize(
    "codigo",
    [
        "from PIL import Image, ImageOps",
        "import PIL.Image",
        "from PIL.ImageOps import exif_transpose",
        "ImageMath = 1",
        "from otro import ImageMath",
    ],
)
def test_el_detector_no_marca_lo_que_no_es_imagemath(codigo):
    assert not importa_imagemath(codigo)


def _archivos_python():
    for ruta in RAIZ.rglob("*.py"):
        if not IGNORADAS.intersection(ruta.relative_to(RAIZ).parts):
            yield ruta


def test_ningun_codigo_del_repo_importa_pil_imagemath():
    revisados = 0
    infractores = []
    for ruta in _archivos_python():
        revisados += 1
        try:
            codigo = ruta.read_text(encoding="utf-8")
            if importa_imagemath(codigo):
                infractores.append(ruta.relative_to(RAIZ).as_posix())
        except (UnicodeDecodeError, SyntaxError):
            continue
    assert revisados > 100, "el recorrido no encontró el código del repo"
    assert infractores == [], f"importan PIL.ImageMath (CVE-2026-137940, sin arreglo): {infractores}"
