"""Chequeos estáticos (sin base de datos) de la migración que acepta las invitaciones al confirmar el email."""

import re
from pathlib import Path

MIGRACIONES = Path(__file__).resolve().parent.parent / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "20260103005490_aceptar_al_confirmar_email.sql"


def _sql() -> str:
    lineas = [x.split("--", 1)[0] for x in MIGRACION.read_text(encoding="utf-8").splitlines()]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_lleva_el_numero_indicado_y_nadie_mas_lo_usa():
    assert list(MIGRACIONES.glob("20260103005490_*.sql")) == [MIGRACION]


def test_solo_agrega_una_funcion_y_su_disparador():
    sql = _sql()
    for prohibido in ("drop ", "truncate", "delete from", "alter table", "insert into", "grant "):
        assert prohibido not in sql
    assert re.findall(r"create (?:or replace )?function public\.(\w+)", sql) == [
        "aceptar_pertenencias_al_confirmar_email"
    ]


def test_solo_actua_al_pasar_de_sin_confirmar_a_confirmado():
    sql = _sql()
    assert "after update on auth.users for each row" in sql
    assert "when (old.email_confirmed_at is null and new.email_confirmed_at is not null)" in sql


def test_solo_toca_las_pendientes_de_esa_cuenta_con_el_contexto_de_cada_negocio():
    sql = _sql()
    assert "security definer set search_path = '' set application_name = 'cruza_negocios:resolucion'" in sql
    assert "where tu.tenant_id = v_tenant and tu.auth_user_id = new.id and tu.aceptada_at is null" in sql
    assert "set_config('app.current_tenant_id', v_tenant::text, true)" in sql
    assert "from public, anon, authenticated, service_role" in sql
