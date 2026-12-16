"""Chequeo estático (sin base de datos) de la migración del tope general de pedidos de código por email.

`pedidos_codigo_web_global` no es de ningún negocio: sin `tenant_id`, con RLS y sin policy, sin ningún privilegio de
tabla para la web, y con una única función SECURITY DEFINER que la web puede ejecutar. La comparación contra la base
real (con el rol real y dos negocios) está en `supabase/tests/turnos_84_*`, en `turnos_78`/`turnos_79`, en el meta-test
de funciones definer y en la prueba de integración de la web.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "20260103004570_pedidos_codigo_web_global.sql"


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_el_unico_grant_es_el_execute_de_la_funcion_para_la_web_y_ninguno_sobre_la_tabla():
    assert re.findall(r"grant [^;]+;", re.sub(r"revoke [^;]+;", "", _sql())) == [
        "grant execute on function public.registrar_pedido_codigo_global(text, integer) to web_reservas;"
    ]
    assert "with grant option" not in _sql()


def test_la_tabla_no_lleva_negocio_ni_policy_y_solo_guarda_un_hash():
    sql = _sql()
    tabla = re.search(r"create table public\.pedidos_codigo_web_global \((.*?)\); create index", sql)
    assert tabla and "tenant_id" not in tabla.group(1)
    assert "email_hash text not null check (email_hash ~ '^[0-9a-f]{64}$')" in tabla.group(1)
    assert sorted(re.findall(r"^\s*(\w+) ", tabla.group(1).replace(", ", ",\n"), re.MULTILINE)) == [
        "created_at",
        "email_hash",
        "id",
    ]
    assert "alter table public.pedidos_codigo_web_global enable row level security;" in sql
    assert "create policy" not in sql
    assert (
        "revoke all on public.pedidos_codigo_web_global from public, anon, authenticated, service_role, web_reservas;"
    ) in sql


def test_la_funcion_es_security_definer_con_search_path_vacio_sin_execute_ajeno_y_devuelve_solo_admitido_y_espera():
    sql = _sql()
    creacion = re.search(r"create function public\.registrar_pedido_codigo_global\((.*?)\) returns (.*?) as \$\$", sql)
    assert creacion
    assert creacion.group(1) == "p_email_hash text, p_limite integer"
    assert creacion.group(2).startswith("table (admitido boolean, espera_seg integer) language plpgsql")
    assert "security definer" in creacion.group(2) and "set search_path = ''" in creacion.group(2)
    assert (
        "revoke all on function public.registrar_pedido_codigo_global(text, integer) "
        "from public, anon, authenticated, service_role;"
    ) in sql


def test_la_funcion_valida_los_argumentos_toma_su_lock_y_poda_sin_esperar_filas_ajenas():
    sql = _sql()
    assert "p_email_hash !~ '^[0-9a-f]{64}$'" in sql and "p_limite < 1" in sql
    assert "pg_advisory_xact_lock(hashtextextended('global:' || p_email_hash, 0))" in sql
    assert sql.count("pg_advisory_xact_lock") == 1  # un solo lock, siempre el último del pedido
    assert "p.created_at < now() - interval '1 hour' for update skip locked" in sql
    assert "p.created_at > now() - interval '1 hour'" in sql


def test_es_aditiva_no_toca_nada_que_ya_existia():
    sql = _sql()
    assert not re.search(r"\b(drop|create or replace)\b", sql)
    assert not re.search(r"alter table public\.(?!pedidos_codigo_web_global)", sql)
    assert not re.search(r"\b(delete from|insert into|update) public\.(?!pedidos_codigo_web_global)", sql)


def test_el_numero_de_la_migracion_es_unico():
    numeros = [m.name.split("_")[0] for m in MIGRACIONES.glob("*.sql")]
    assert len(numeros) == len(set(numeros))
