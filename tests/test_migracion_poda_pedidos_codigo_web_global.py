"""Forma de la migración que poda `pedidos_codigo_web_global` desde el job de vencimiento.

El comportamiento (qué borra, qué conserva y quién puede ejecutarla) se prueba contra la base en
`supabase/tests/turnos_123_poda_pedidos_codigo_web_global.sql`.
"""

import re
from pathlib import Path

MIGRACIONES = Path(__file__).resolve().parents[1] / "supabase/migrations"
MIGRACION = MIGRACIONES / "20260103005580_poda_pedidos_codigo_web_global.sql"
FIRMA = "public.podar_pedidos_codigo_web_global()"


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_su_numero_es_unico():
    numeros = [m.name.split("_")[0] for m in MIGRACIONES.glob("*.sql")]
    assert numeros.count(MIGRACION.name.split("_")[0]) == 1


def test_es_una_funcion_definer_que_solo_abre_la_capacidad_de_esa_tabla():
    sql = _sql()
    assert f"create function {FIRMA} returns integer" in sql
    assert "security definer set search_path = '' set application_name = 'cruza_negocios:resolucion'" in sql


def test_solo_el_job_la_ejecuta():
    sql = _sql()
    assert f"revoke all on function {FIRMA} from public, anon, authenticated, service_role;" in sql
    assert re.findall(r"grant .*?;", sql) == [f"grant execute on function {FIRMA} to scheduler_job;"]


def test_borra_solo_lo_vencido_de_esa_tabla_sin_bloquearla():
    sql = _sql()
    assert re.findall(r"delete from (\S+)", sql) == ["public.pedidos_codigo_web_global"]
    assert "x.created_at < now() - interval '1 hour'" in sql and "for update skip locked" in sql
    assert not re.search(r"\b(truncate|drop|alter table|create index|lock table|update public)\b", sql)
