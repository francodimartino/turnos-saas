"""Chequeos estáticos (sin base de datos) de la migración del origen de una acción en el outbox.

- Lleva el número fijo indicado y es aditiva: no borra columnas, tablas ni funciones.
- Las funciones definer leen el contexto de negocio y tienen search_path vacío; la nueva no llega al job de vencimiento.
- Conserva la firma de `enqueue_notification` (los que ya la llaman siguen igual).
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "20260103004930_origen_del_aviso.sql"


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_lleva_el_numero_indicado_y_nadie_mas_lo_usa():
    assert MIGRACION.exists()
    assert len(list(MIGRACIONES.glob("20260103004930_*.sql"))) == 1


def test_es_aditiva():
    sql = _sql()
    assert "drop table" not in sql and "drop column" not in sql and "truncate" not in sql
    assert "drop function" not in sql
    assert "delete from" not in sql


def test_agrega_la_columna_origen_con_valor_por_defecto_seguro_y_check():
    sql = _sql()
    assert "add column origen text not null default 'web'" in sql
    assert "check (origen in ('bot', 'web', 'panel'))" in sql


def test_la_funcion_nueva_es_definer_con_search_path_vacio_y_lee_el_contexto():
    sql = _sql()
    inicio = sql.index("create function public.enqueue_notification_con_origen(")
    cuerpo = sql[inicio : sql.index("revoke all on function public.enqueue_notification_con_origen", inicio)]
    assert "security definer" in cuerpo and "set search_path = ''" in cuerpo
    assert "app.current_tenant_id" in cuerpo


def test_la_funcion_nueva_tiene_los_mismos_privilegios_que_enqueue_notification_sin_el_job():
    sql = _sql()
    firma = "public.enqueue_notification_con_origen(uuid, text, text, jsonb, integer, text)"
    assert f"revoke all on function {firma} from public, anon, authenticated, service_role" in sql
    assert f"grant execute on function {firma} to bot_service, dashboard_service, web_reservas" in sql
    assert "scheduler_job" not in sql.split(f"grant execute on function {firma}")[1].split(";")[0]


def test_la_redefinicion_de_destinatarios_conserva_su_forma():
    sql = _sql()
    assert "create or replace function public.outbox_destinatarios(p_tenant_id uuid, p_outbox_id uuid)" in sql
    assert "security definer" in sql and "set search_path = ''" in sql
    assert "o.origen = 'bot'" in sql
    assert "cc.canal in ('telegram', 'email')" in sql


def test_no_toca_la_firma_de_enqueue_notification():
    assert "function public.enqueue_notification(" not in _sql()
