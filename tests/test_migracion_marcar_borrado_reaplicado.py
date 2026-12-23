"""Chequeos estáticos (sin base de datos) de la migración que marca un borrado como reaplicado.

- Lleva el número fijo indicado, es aditiva y trae cómo volver atrás.
- La función es definer con search_path vacío, sin EXECUTE para nadie salvo `purge_job`, y rechaza lo inválido con
  códigos de error claros.
- Está en el allowlist del pgTAP de funciones definer y en el inventario de privilegios.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "20260103005200_marcar_borrado_reaplicado.sql"
FIRMA = "public.marcar_borrado_reaplicado(uuid, text, uuid, text)"


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_lleva_el_numero_indicado_y_nadie_mas_lo_usa():
    assert MIGRACION.exists()
    assert len(list(MIGRACIONES.glob("20260103005200_*.sql"))) == 1


def test_es_aditiva_y_documenta_como_volver_atras():
    sql = _sql()
    assert "drop table" not in sql and "drop column" not in sql and "truncate" not in sql
    assert "delete from" not in sql and "disable trigger" not in sql and "drop function" not in sql
    comentarios = "\n".join(
        x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if x.lstrip().startswith("--")
    )
    assert "drop function public.marcar_borrado_reaplicado(uuid, text, uuid, text)" in comentarios
    assert "drop index public.audit_log_reaplicado_uq" in comentarios


def test_la_funcion_es_definer_con_search_path_vacio_y_solo_purge_job_la_ejecuta():
    sql = _sql()
    inicio = sql.index("create function public.marcar_borrado_reaplicado(")
    cuerpo = sql[inicio : sql.index(f"revoke all on function {FIRMA}", inicio)]
    assert "security definer" in cuerpo and "set search_path = ''" in cuerpo
    assert f"revoke all on function {FIRMA} from public, anon, authenticated, service_role" in sql
    assert sql.count("grant execute") == 1
    assert f"grant execute on function {FIRMA} to purge_job;" in sql


def test_los_errores_llevan_codigo_de_base_claro():
    sql = _sql()
    assert sql.count("using errcode = 'invalid_parameter_value'") >= 3
    assert sql.count("using errcode = 'no_data_found'") == 2


def test_el_indice_unico_hace_imposible_el_duplicado():
    sql = _sql()
    assert "create unique index audit_log_reaplicado_uq on public.audit_log (tenant_id, entity, entity_id)" in sql
    assert "where action = 'reaplicado'" in sql


def test_esta_en_el_allowlist_de_funciones_definer_y_en_el_inventario():
    pgtap = (RAIZ / "platform" / "infra" / "pgtap-tests" / "44_funciones_plataforma_grants.sql").read_text("utf-8")
    assert "('marcar_borrado_reaplicado')" in pgtap
    assert "('marcar_borrado_reaplicado', 'purge_job')" in pgtap
    inventario = (RAIZ / "supabase" / "inventario_privilegios.txt").read_text("utf-8")
    assert (
        "purge_job | funcion | public.marcar_borrado_reaplicado"
        "(p_tenant_id uuid, p_recurso text, p_recurso_id uuid, p_motivo text) | EXECUTE"
    ) in inventario


def test_sin_menciones_ajenas_al_producto():
    texto = MIGRACION.read_text(encoding="utf-8").lower()
    for ajeno in ("arnes", "arnés", "planes", "tarea "):
        assert ajeno not in texto
