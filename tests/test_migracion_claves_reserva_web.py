"""Chequeo estático de la migración de las claves de idempotencia de las reservas web (sin base de datos).

Fija lo que se puede ver en el texto: la tabla y su unicidad, la FK diferida al turno, la RLS, que la web no tiene
ningún privilegio de tabla (solo ejecuta la función), la función definer con `search_path` vacío y su EXECUTE, la
retención de 24 horas y el borrado al purgar un negocio. El comportamiento con los roles reales (resultados de
dominio, aislamiento, concurrencia) está en `supabase/tests/turnos_86_*` y en
`apps/web-backend/web_backend/tests/test_integracion_claves_reserva.py`.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "20260103004620_claves_reserva_web.sql"
FIRMA = "public.reclamar_clave_reserva_web(uuid, text, text, uuid)"


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_el_numero_de_la_migracion_es_unico_y_posterior_a_las_demas():
    numeros = [m.name.split("_")[0] for m in MIGRACIONES.glob("*.sql")]
    assert len(numeros) == len(set(numeros))
    assert MIGRACION.name.split("_")[0] == "20260103004620"


def test_la_unica_concesion_es_el_execute_de_la_funcion_a_la_web():
    assert re.findall(r"grant [^;]+;", _sql()) == [f"grant execute on function {FIRMA} to web_reservas;"]
    assert "with grant option" not in _sql()


def test_la_tabla_no_da_ningun_privilegio_de_tabla_a_nadie():
    sql = _sql()
    assert (
        "revoke all on public.claves_reserva_web from public, anon, authenticated, service_role, web_reservas;" in sql
    )
    assert not re.search(r"grant (select|insert|update|delete|all)", sql)


def test_la_tabla_tiene_la_forma_pedida():
    sql = _sql()
    assert "create table public.claves_reserva_web (" in sql
    assert "primary key (tenant_id, end_customer_id, clave)" in sql
    # _sql() pasa todo a minúsculas: el patrón `[A-Za-z0-9_-]{8,128}` queda como `[a-za-z0-9_-]{8,128}`
    assert "clave text not null check (clave ~ '^[a-za-z0-9_-]{8,128}$')" in sql
    assert "huella text not null check (huella ~ '^[0-9a-f]{64}$')" in sql
    assert "created_at timestamptz not null default now()" in sql
    assert "foreign key (tenant_id, end_customer_id) references public.end_customers (tenant_id, id)" in sql
    assert "foreign key (tenant_id, booking_id) references public.bookings (tenant_id, id)" in sql
    assert "deferrable initially deferred" in sql


def test_la_rls_esta_activada_con_la_policy_por_negocio():
    sql = _sql()
    assert "alter table public.claves_reserva_web enable row level security;" in sql
    assert (
        "create policy tenant_isolation on public.claves_reserva_web "
        "using (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid);"
    ) in sql


def test_las_funciones_son_security_definer_con_search_path_vacio_y_sin_execute_ajeno():
    sql = _sql()
    for funcion, args in (
        ("reclamar_clave_reserva_web", r"\(.*?\)"),
        ("borrar_claves_reserva_web_de_tenant_purgado", r"\(\)"),
    ):
        creacion = re.search(rf"create function public\.{funcion}{args} returns (.*?) as \$\$", sql)
        assert creacion, funcion
        assert "security definer" in creacion.group(1) and "set search_path = ''" in creacion.group(1)
    assert f"revoke all on function {FIRMA} from public, anon, authenticated, service_role;" in sql
    assert (
        "revoke all on function public.borrar_claves_reserva_web_de_tenant_purgado() "
        "from public, anon, authenticated, service_role;"
    ) in sql


def test_la_funcion_exige_contexto_de_negocio_y_devuelve_resultados_de_dominio():
    sql = _sql()
    assert "nullif(current_setting('app.current_tenant_id', true), '')::uuid" in sql
    assert "errcode = '42501'" in sql
    for resultado in (
        "clave_invalida",
        "huella_invalida",
        "pedido_invalido",
        "ficha_inexistente",
        "nueva",
        "repetida",
        "conflicto",
    ):
        assert f"'{resultado}'" in sql, resultado


def test_la_retencion_es_de_24_horas_y_se_borra_al_purgar_el_negocio():
    sql = _sql()
    assert sql.count("interval '24 hours'") >= 2  # la poda global y la de la clave que se reclama
    assert "for update skip locked" in sql
    assert "create trigger borrar_claves_reserva_web_al_purgar after update of status on public.tenants" in sql
    assert "when (new.status = 'purged' and old.status is distinct from 'purged')" in sql
    assert "delete from public.claves_reserva_web c where c.tenant_id = new.id" in sql


def test_la_clave_se_inserta_con_una_unica_sentencia_atomica():
    sql = _sql()
    assert "on conflict (tenant_id, end_customer_id, clave) do nothing" in sql


def test_nada_en_la_migracion_cita_el_arnes_ni_planes_ni_tareas():
    texto = MIGRACION.read_text(encoding="utf-8").lower()
    for prohibido in ("arnes", "arnés", "plan ", "tarea", "ola "):
        assert prohibido not in texto, prohibido
