"""Chequeos estáticos de la migración 20260103005470: las dos preguntas sobre la cuenta que la RLS no deja responder."""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
NOMBRE = "20260103005470_funciones_cuenta_calendar_y_cambio_email.sql"
FUNCIONES = ("cuenta_tiene_calendar_conectado", "descartar_solicitudes_cambio_email")


def _sql() -> str:
    texto = (MIGRACIONES / NOMBRE).read_text(encoding="utf-8")
    lineas = [x for x in texto.splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_lleva_el_numero_indicado():
    assert [p.name for p in MIGRACIONES.glob("20260103005470_*.sql")] == [NOMBRE]


def test_no_reciben_parametros_y_la_cuenta_sale_del_actor():
    sql = _sql()
    for funcion in FUNCIONES:
        assert f"create function public.{funcion}()" in sql
    assert sql.count("current_setting('app.current_actor_id', true)") == len(FUNCIONES)


def test_devuelven_lo_minimo_con_search_path_vacio_y_solo_las_ejecuta_el_panel():
    sql = _sql()
    assert "cuenta_tiene_calendar_conectado() returns boolean" in sql
    assert "descartar_solicitudes_cambio_email() returns void" in sql
    assert sql.count("security definer set search_path = ''") == len(FUNCIONES)
    for funcion in FUNCIONES:
        assert f"revoke all on function public.{funcion}() from public, anon, authenticated, service_role;" in sql
        assert re.findall(rf"grant execute on function public\.{funcion}\(\) to ([\w, ]+);", sql) == [
            "dashboard_service"
        ]


def test_recorren_todas_las_pertenencias_sin_filtrar_por_estado():
    sql = _sql()
    for filtro in ("is_active", "aceptada_at", "status"):
        assert filtro not in sql, filtro


def test_no_es_destructiva_ni_abre_policies():
    sql = _sql()
    for prohibido in ("drop ", "truncate", "alter table", "create policy", "alter policy", "create or replace"):
        assert prohibido not in sql, prohibido
    assert re.findall(r"delete from (\S+)", sql) == ["public.solicitudes_cambio_email"]
