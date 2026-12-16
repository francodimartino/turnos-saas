"""Chequeos estáticos (sin base de datos) de la migración del último código verificado de la sesión de la web.

- Agrega una sola columna, no nula y con valor por defecto (las filas que existen se rellenan sin reescribir datos).
- Otorga exactamente dos UPDATE por columna a web_reservas y nada más: ni DELETE ni columnas de más.
El comportamiento contra la base real está en `supabase/tests/turnos_78_*` y en
`apps/web-backend/web_backend/tests/test_integracion_datos.py`.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACION = RAIZ / "supabase" / "migrations" / "20260103004530_sesiones_web_codigo_verificado.sql"


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_agrega_una_columna_no_nula_con_valor_por_defecto():
    assert re.findall(r"alter table [^;]+;", _sql()) == [
        "alter table public.sesiones_web add column if not exists codigo_verificado_at "
        "timestamptz not null default now();"
    ]


def test_los_unicos_grants_son_dos_updates_por_columna_para_la_web():
    assert re.findall(r"grant [^;]+;", _sql()) == [
        "grant update (codigo_verificado_at) on public.sesiones_web to web_reservas;",
        "grant update (end_customer_id) on public.codigos_web to web_reservas;",
    ]


def test_no_destruye_ni_revoca_nada():
    sql = _sql()
    for prohibido in ("drop ", "delete ", "truncate", "revoke", "with grant option", "alter column"):
        assert prohibido not in sql, prohibido
