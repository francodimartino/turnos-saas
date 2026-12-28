"""Chequeos estáticos de la migración que borra las claves de idempotencia del panel al anonimizar una ficha.

- Número fijo y único, posterior a las anteriores del cambio.
- Es un disparador sobre `end_customers` (cubre cualquier camino que anonimice, sin redefinir la función de anonimizar),
  SECURITY DEFINER, sin EXECUTE para ningún rol, que no cruza negocios: fija el de la ficha y restituye el anterior.
El comportamiento en la base está en `supabase/tests/turnos_107_*` y en los tests de integración del dashboard-backend.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
NUMERO = "20260103005320"
MIGRACION = next(MIGRACIONES.glob(f"{NUMERO}_*.sql"), MIGRACIONES / f"{NUMERO}_no_existe.sql")
FUNCION = "public.borrar_claves_idempotencia_panel_de_ficha_anonimizada"


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_lleva_el_numero_fijo_es_unico_y_es_posterior_a_las_del_cambio():
    assert MIGRACION.exists()
    assert len(list(MIGRACIONES.glob(f"{NUMERO}_*.sql"))) == 1
    assert NUMERO > "20260103005290"


def test_la_funcion_es_definer_no_la_ejecuta_nadie_y_borra_solo_las_del_negocio_de_la_ficha():
    sql = _sql()
    assert f"create function {FUNCION}() returns trigger" in sql
    assert "security definer set search_path = ''" in sql
    assert f"revoke all on function {FUNCION}() from public, anon, authenticated, service_role;" in sql
    assert "grant " not in sql
    assert "c.tenant_id = new.tenant_id" in sql
    assert "position(new.id::text in c.respuesta::text) > 0" in sql


def test_no_cruza_negocios_fija_el_de_la_ficha_y_restituye_el_anterior():
    sql = _sql()
    assert "perform set_config('app.current_tenant_id', new.tenant_id::text, true)" in sql
    assert "perform set_config('app.current_tenant_id', coalesce(v_previo, ''), true)" in sql


def test_el_disparador_actua_en_cada_anonimizacion_aunque_la_ficha_ya_tuviera_la_marca():
    sql = _sql()
    assert (
        "create trigger claves_idempotencia_panel_borrar_al_anonimizar "
        "after update of deleted_at on public.end_customers" in sql
    )
    assert "for each row when (new.deleted_at is not null)" in sql
    assert f"execute function {FUNCION}()" in sql
