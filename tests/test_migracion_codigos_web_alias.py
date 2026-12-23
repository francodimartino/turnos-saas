"""Chequeo estático de la migración que agrega `alias_hash` a `codigos_web` (sin base de datos).

El comportamiento con el rol real está en `test_integracion_acceso.py` (web-backend).
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "20260103005030_codigos_web_alias_hash.sql"


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_el_numero_de_la_migracion_es_unico():
    numeros = [m.name.split("_")[0] for m in MIGRACIONES.glob("*.sql")]
    assert len(numeros) == len(set(numeros))


def test_agrega_una_columna_nullable_con_forma_de_hash_y_no_borra_nada():
    sql = _sql()
    assert "add column alias_hash text null" in sql
    assert "alias_hash ~ '^[0-9a-f]{64}$'" in sql
    assert "drop " not in sql and "delete " not in sql and "update public" not in sql


def test_la_web_puede_insertar_la_columna_pero_no_actualizarla():
    sql = _sql()
    assert "grant insert (alias_hash) on public.codigos_web to web_reservas" in sql
    assert "grant update" not in sql and "with grant option" not in sql
