"""Chequeo estático de la migración que deja a la web de reservas reservar (sin base de datos).

Dos cosas: el EXECUTE de `release_expired_pending_overlaps` (la función ya existe y no cambia) y la tabla
`reservas_web_ip` con sus privilegios exactos (SELECT y un INSERT por columna), sus dos triggers de poda y de purga y la
RLS por negocio. La comparación contra la base real (con el rol real) está en `supabase/tests/turnos_82_*` y en la
prueba de integración de la web.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "20260103004530_web_reservas_reservar.sql"
FIRMA = "public.release_expired_pending_overlaps(uuid, tstzrange)"


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_los_unicos_grants_son_los_esperados_y_solo_para_la_web():
    assert re.findall(r"grant [^;]+;", _sql()) == [
        f"grant execute on function {FIRMA} to web_reservas;",
        "grant select on public.reservas_web_ip to web_reservas;",
        "grant insert (tenant_id, ip_hash) on public.reservas_web_ip to web_reservas;",
    ]
    assert "with grant option" not in _sql()


def test_la_tabla_nace_con_rls_policy_por_negocio_y_sin_privilegios_ajenos():
    sql = _sql()
    assert "create table public.reservas_web_ip (" in sql
    assert "alter table public.reservas_web_ip enable row level security;" in sql
    assert (
        "create policy tenant_isolation on public.reservas_web_ip "
        "using (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid);"
    ) in sql
    assert "revoke all on public.reservas_web_ip from public, anon, authenticated, service_role;" in sql
    assert "tenant_id uuid not null references public.tenants (id)" in sql
    assert "ip_hash text not null check (ip_hash ~ '^[0-9a-f]{64}$')" in sql


def test_las_funciones_de_poda_y_purga_son_security_definer_con_search_path_vacio_y_sin_execute():
    sql = _sql()
    for funcion in ("podar_reservas_web_ip_del_tenant", "borrar_reservas_web_ip_de_tenant_purgado"):
        creacion = re.search(rf"create function public\.{funcion}\(\) returns trigger (.*?) as \$\$", sql)
        assert creacion, funcion
        assert "security definer" in creacion.group(1) and "set search_path = ''" in creacion.group(1)
        assert f"revoke all on function public.{funcion}() from public, anon, authenticated, service_role;" in sql
    assert "delete from public.reservas_web_ip r where r.tenant_id = new.id" in sql
    assert "r.created_at < now() - interval '1 hour'" in sql


def test_la_funcion_que_se_otorga_existe_antes_y_no_se_redefine():
    creadoras = [
        m.name.split("_")[0]
        for m in MIGRACIONES.glob("*.sql")
        if m != MIGRACION and "create function public.release_expired_pending_overlaps(" in m.read_text("utf-8")
    ]
    assert creadoras and all(n < MIGRACION.name.split("_")[0] for n in creadoras)
    assert "create function public.release_expired_pending_overlaps" not in _sql()


def test_el_numero_de_la_migracion_es_unico():
    numeros = [m.name.split("_")[0] for m in MIGRACIONES.glob("*.sql")]
    assert len(numeros) == len(set(numeros))
