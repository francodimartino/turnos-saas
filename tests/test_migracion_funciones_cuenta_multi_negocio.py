"""Chequeos estáticos de la migración de funciones de cuenta que cruzan negocios."""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
PLANTILLAS = RAIZ / "platform" / "infra" / "rls-policy-templates"
NOMBRE = "20260103005420_funciones_cuenta_multi_negocio.sql"


def _sql() -> str:
    texto = (MIGRACIONES / NOMBRE).read_text(encoding="utf-8")
    lineas = [x for x in texto.splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_lleva_el_numero_indicado_y_es_identica_a_su_plantilla():
    assert len(list(MIGRACIONES.glob("20260103005420_*.sql"))) == 1
    assert (PLANTILLAS / NOMBRE).read_bytes() == (MIGRACIONES / NOMBRE).read_bytes()


def test_la_cuenta_sale_del_actor_y_no_de_un_parametro():
    sql = _sql()
    assert "create function public.listar_negocios_de_cuenta()" in sql
    assert "create function public.aceptar_pertenencia(p_tenant_user_id uuid)" in sql
    assert sql.count("current_setting('app.current_actor_id', true)") == 2


def test_no_es_destructiva_ni_abre_policies():
    sql = _sql()
    for prohibido in ("drop ", "truncate", "delete from", "alter table", "create policy", "alter policy"):
        assert prohibido not in sql, prohibido


def test_no_toca_el_hook():
    assert "custom_access_token_hook" not in _sql()
