"""Chequeo estático (sin base de datos) de la migración de los intentos fallidos de canje de códigos de la web.

`fallos_codigo_web` guarda una fila por canje rechazado, solo con hashes, con privilegios exactos para la web (SELECT y
un INSERT por columna), RLS por negocio, poda a la hora y borrado al purgar el negocio. La comparación contra la base
real (con el rol real) está en `supabase/tests/turnos_83_*`, en `turnos_78`/`turnos_79` y en la prueba de integración
de la web.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "20260103004560_fallos_codigo_web.sql"


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_los_unicos_grants_son_los_esperados_y_solo_para_la_web():
    assert re.findall(r"grant [^;]+;", _sql()) == [
        "grant select on public.fallos_codigo_web to web_reservas;",
        "grant insert (tenant_id, email_hash, ip_hash) on public.fallos_codigo_web to web_reservas;",
    ]
    assert "with grant option" not in _sql()


def test_la_tabla_nace_con_rls_policy_por_negocio_hashes_y_sin_privilegios_ajenos():
    sql = _sql()
    assert "create table public.fallos_codigo_web (" in sql
    assert "alter table public.fallos_codigo_web enable row level security;" in sql
    assert (
        "create policy tenant_isolation on public.fallos_codigo_web "
        "using (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid);"
    ) in sql
    assert "revoke all on public.fallos_codigo_web from public, anon, authenticated, service_role;" in sql
    assert "tenant_id uuid not null references public.tenants (id)" in sql
    assert "email_hash text not null check (email_hash ~ '^[0-9a-f]{64}$')" in sql
    assert "ip_hash text not null check (ip_hash ~ '^[0-9a-f]{64}$')" in sql


def test_las_funciones_de_poda_y_purga_son_security_definer_con_search_path_vacio_y_sin_execute():
    sql = _sql()
    for funcion in ("podar_fallos_codigo_web_del_tenant", "borrar_fallos_codigo_web_de_tenant_purgado"):
        creacion = re.search(rf"create function public\.{funcion}\(\) returns trigger (.*?) as \$\$", sql)
        assert creacion, funcion
        assert "security definer" in creacion.group(1) and "set search_path = ''" in creacion.group(1)
        assert f"revoke all on function public.{funcion}() from public, anon, authenticated, service_role;" in sql
    assert "delete from public.fallos_codigo_web f where f.tenant_id = new.id" in sql
    assert "f.created_at < now() - interval '1 hour'" in sql


def test_los_triggers_podan_al_insertar_y_borran_todo_al_purgar_el_negocio():
    sql = _sql()
    assert re.search(
        r"create trigger podar_fallos_codigo_web_al_insertar after insert on public\.fallos_codigo_web "
        r"for each row execute function public\.podar_fallos_codigo_web_del_tenant\(\);",
        sql,
    )
    assert re.search(
        r"create trigger borrar_fallos_codigo_web_al_purgar after update of status on public\.tenants "
        r"for each row when \(new\.status = 'purged' and old\.status is distinct from 'purged'\) "
        r"execute function public\.borrar_fallos_codigo_web_de_tenant_purgado\(\);",
        sql,
    )


def test_es_aditiva_no_toca_nada_que_ya_existia():
    sql = _sql()
    assert not re.search(r"\b(drop|alter table public\.(?!fallos_codigo_web)|create or replace)\b", sql)
    assert not re.search(r"\bdelete from public\.(?!fallos_codigo_web)", sql)


def test_el_numero_de_la_migracion_es_unico():
    numeros = [m.name.split("_")[0] for m in MIGRACIONES.glob("*.sql")]
    assert len(numeros) == len(set(numeros))
