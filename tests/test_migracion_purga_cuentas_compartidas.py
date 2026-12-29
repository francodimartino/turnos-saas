"""Chequeos estáticos de la migración 20260103005430: la purga de un negocio no toca cuentas de otros."""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
NOMBRE = "20260103005430_purga_cuentas_compartidas.sql"


def _sql() -> str:
    texto = (MIGRACIONES / NOMBRE).read_text(encoding="utf-8")
    lineas = [x for x in texto.splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_lleva_el_numero_indicado():
    assert [p.name for p in MIGRACIONES.glob("20260103005430_*.sql")] == [NOMBRE]


def test_recrea_las_dos_funciones_conservando_definer_search_path_y_capacidad():
    # `create or replace` descarta las cláusulas `set` anteriores: la capacidad de force_rls hay que repetirla
    sql = _sql()
    for funcion in ("unlink_platform_admin_accounts", "purge_tenant_data"):
        cabecera = sql.split(f"create or replace function public.{funcion}(", 1)[1].split("as $$", 1)[0]
        assert "security definer" in cabecera, funcion
        assert "set search_path = ''" in cabecera, funcion
        assert "set application_name = 'cruza_negocios:purga'" in cabecera, funcion


def test_no_es_destructiva_ni_cambia_grants():
    sql = _sql()
    for prohibido in ("drop ", "truncate", "alter table", "create policy", "alter policy", "grant ", "revoke "):
        assert prohibido not in sql, prohibido


def test_toma_el_mismo_lock_por_cuenta_que_el_alta_de_staff():
    assert "hashtextextended('cuenta_staff:' || v_cuenta::text, 0)" in _sql()


def test_la_purga_anula_el_display_name():
    assert re.search(r"set [^;]*display_name = null", _sql())
