"""Chequeos estáticos de la migración 20260103005450: el artículo de cada servicio (un, una, unos, unas)."""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
NOMBRE = "20260103005450_articulo_de_servicio.sql"


def _sql() -> str:
    texto = (MIGRACIONES / NOMBRE).read_text(encoding="utf-8")
    lineas = [x for x in texto.splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_lleva_el_numero_indicado():
    assert [p.name for p in MIGRACIONES.glob("20260103005450_*.sql")] == [NOMBRE]


def test_agrega_la_columna_obligatoria_con_un_por_defecto_y_la_lista_cerrada():
    assert _sql() == (
        "alter table public.services add column article text not null default 'un' "
        "constraint services_article_check check (article in ('un', 'una', 'unos', 'unas'));"
    )
