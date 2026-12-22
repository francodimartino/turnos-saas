"""FORCE ROW LEVEL SECURITY con varias conexiones reales.

pgTAP (`turnos_94_force_rls.sql`) cubre el catálogo y los flujos en una sola sesión. Acá hay dos cosas que necesitan
más de una conexión o aplicar la migración sobre una base ya migrada:

- dos reclamos simultáneos del outbox, con el dueño de las tablas y de las funciones sujeto a RLS (un rol propio sin
  BYPASSRLS al que se reasignan las tablas y funciones durante la prueba), no toman la misma fila;
- aplicar la migración otra vez no cambia nada: ni las policies, ni la configuración de las funciones, ni FORCE, y la
  capacidad de cada función queda declarada una sola vez.
"""

import asyncio
import re
import uuid
from pathlib import Path

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

MIGRACION = Path(__file__).resolve().parents[2] / "supabase" / "migrations" / "20260103004880_force_rls.sql"
ROL_DUENO = "dueno_prueba_force_rls"

_CAMBIAR_DUENO = """
do $$
declare
  r record;
begin
  for r in
    select c.oid::regclass::text as obj, c.relkind
      from pg_class c
     where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p', 'v', 'm', 'S')
       and (c.relkind <> 'S' or not exists (
         select 1 from pg_depend d
          where d.objid = c.oid and d.classid = 'pg_class'::regclass and d.deptype in ('a', 'i')))
  loop
    execute format('alter %s %s owner to %I',
      case r.relkind when 'S' then 'sequence' when 'v' then 'view' when 'm' then 'materialized view' else 'table' end,
      r.obj, '{rol}');
  end loop;
  for r in
    select p.oid::regprocedure::text as f
      from pg_proc p
     where p.pronamespace = 'public'::regnamespace and p.prokind in ('f', 'p')
       and not exists (select 1 from pg_depend d
                        where d.objid = p.oid and d.classid = 'pg_proc'::regclass and d.deptype = 'e')
  loop
    execute format('alter function %s owner to %I', r.f, '{rol}');
  end loop;
end
$$;
"""


@pytest.fixture
async def dueno_sin_bypass(db_superuser):
    """Pasa las tablas y funciones de public a un rol sin BYPASSRLS y las devuelve al terminar."""
    original = await db_superuser.fetchval(
        "select relowner::regrole::text from pg_class where oid = 'public.tenants'::regclass"
    )
    # Un candado ajeno que frene el cambio de dueño tiene que fallar con un error y no colgar la suite
    await db_superuser.execute("set lock_timeout = '20s'")
    await db_superuser.execute(f"drop role if exists {ROL_DUENO}")
    await db_superuser.execute(f"create role {ROL_DUENO} nologin nobypassrls")
    await db_superuser.execute(f"grant {ROL_DUENO} to current_user with inherit true, set true")
    await db_superuser.execute(f"grant usage, create on schema public to {ROL_DUENO}")
    await db_superuser.execute(_CAMBIAR_DUENO.format(rol=ROL_DUENO))
    try:
        yield ROL_DUENO
    finally:
        await db_superuser.execute(_CAMBIAR_DUENO.format(rol=original))
        await db_superuser.execute(f"reassign owned by {ROL_DUENO} to {original}")
        await db_superuser.execute(f"revoke all on schema public from {ROL_DUENO}")
        await db_superuser.execute(f"drop role {ROL_DUENO}")


@pytest.fixture
async def negocio(db_superuser):
    tenant, cliente = uuid.uuid4(), uuid.uuid4()
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug) values ($1, 'Force', $2)", tenant, f"it-force-{tenant.hex[:8]}"
    )
    await db_superuser.execute("insert into public.end_customers (id, tenant_id) values ($1, $2)", cliente, tenant)
    try:
        yield tenant, cliente
    finally:
        await db_superuser.execute("delete from public.notification_outbox where tenant_id = $1", tenant)
        await db_superuser.execute("delete from public.end_customers where tenant_id = $1", tenant)
        await db_superuser.execute("delete from public.tenants where id = $1", tenant)


async def test_dos_reclamos_simultaneos_con_el_dueno_sujeto_a_rls_no_toman_la_misma_fila(
    conectar_como, dueno_sin_bypass, negocio
):
    tenant, cliente = negocio
    bot = await conectar_como("bot_service")
    tx = bot.transaction()
    await tx.start()
    await bot.execute("select set_config('app.current_tenant_id', $1, true)", str(tenant))
    ids = {
        await bot.fetchval(
            "select public.enqueue_notification($1, 'telegram', 'turno_confirmado', '{\"n\": 1}'::jsonb, 0)", cliente
        )
        for _ in range(4)
    }
    await tx.commit()
    assert len(ids) == 4

    job_a = await conectar_como("enviador")
    job_b = await conectar_como("enviador")
    tx_a, tx_b = job_a.transaction(), job_b.transaction()
    await tx_a.start()
    await tx_b.start()
    reclamadas_a = await job_a.fetch("select id, tenant_id from public.claim_notification_outbox(2)")
    reclamadas_b = await asyncio.wait_for(
        job_b.fetch("select id, tenant_id from public.claim_notification_outbox(10)"), 10
    )
    await tx_a.commit()
    await tx_b.commit()

    a = {f["id"] for f in reclamadas_a if f["tenant_id"] == tenant}
    b = {f["id"] for f in reclamadas_b if f["tenant_id"] == tenant}
    assert a and b, "el dueño sujeto a RLS no reclamó filas: la capacidad del outbox no alcanza"
    assert a.isdisjoint(b)
    assert a | b == ids


async def _foto(conn) -> list[tuple]:
    filas = await conn.fetch(
        """
        select 'policy' as tipo, c.relname || '.' || p.polname as nombre,
               coalesce(pg_get_expr(p.polqual, p.polrelid), '') || '|'
               || coalesce(pg_get_expr(p.polwithcheck, p.polrelid), '') as valor
          from pg_policy p join pg_class c on c.oid = p.polrelid
         where c.relnamespace = 'public'::regnamespace
        union all
        select 'funcion', p.oid::regprocedure::text, coalesce(array_to_string(p.proconfig, ';'), '')
          from pg_proc p where p.pronamespace = 'public'::regnamespace
        union all
        select 'tabla', c.relname::text, c.relforcerowsecurity::text
          from pg_class c where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p')
        order by 1, 2
        """
    )
    return [tuple(f) for f in filas]


async def test_aplicar_la_migracion_otra_vez_no_cambia_nada_ni_duplica_la_capacidad(db_superuser):
    antes = await _foto(db_superuser)
    sql = MIGRACION.read_text(encoding="utf-8")
    await db_superuser.execute(sql)
    await db_superuser.execute(sql)
    assert await _foto(db_superuser) == antes

    funciones = set(re.findall(r"^\s+\('(\w+)', '(?:purga|vencimiento|outbox|resolucion|plataforma)'\),?$", sql, re.M))
    assert funciones
    filas = await db_superuser.fetch(
        """
        select p.proname::text as nombre,
               (select count(*) from unnest(p.proconfig) c where c like 'application_name=%') as veces
          from pg_proc p
         where p.pronamespace = 'public'::regnamespace and p.proname = any($1::text[])
        """,
        sorted(funciones),
    )
    assert {f["nombre"] for f in filas} == funciones
    assert all(f["veces"] == 1 for f in filas)
