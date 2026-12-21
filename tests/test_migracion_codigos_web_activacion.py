"""Chequeo estático de la migración que agrega `activado_at` a `codigos_web` (sin base de datos).

Un pedido de código nace pendiente (sin `activado_at`) y se activa solo cuando el envío salió bien. El comportamiento
con el rol real está en `apps/web-backend/web_backend/tests/test_integracion_acceso.py` y en `supabase/tests/turnos_78_*`.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "20260103004820_codigos_web_activado.sql"


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_el_numero_de_la_migracion_es_unico():
    numeros = [m.name.split("_")[0] for m in MIGRACIONES.glob("*.sql")]
    assert len(numeros) == len(set(numeros))


def test_agrega_la_columna_nullable_y_no_borra_nada():
    sql = _sql()
    assert "alter table public.codigos_web add column activado_at timestamptz null" in sql
    assert "drop " not in sql and "delete " not in sql


def test_los_pedidos_que_ya_existian_quedan_activados():
    assert "update public.codigos_web set activado_at = created_at where activado_at is null" in _sql()


def test_la_web_puede_actualizar_la_columna_pero_no_insertarla():
    sql = _sql()
    assert "grant update (activado_at) on public.codigos_web to web_reservas" in sql
    assert not re.search(r"grant insert[^;]*activado_at", sql)
    assert "with grant option" not in sql
