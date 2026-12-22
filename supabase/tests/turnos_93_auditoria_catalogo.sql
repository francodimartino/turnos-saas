-- Auditoría del catálogo de Postgres: recorre pg_catalog (no listas de objetos escritas a mano) y falla si
--   * una tabla de public no tiene RLS (salvo las de `tablas_sin_rls_permitidas`, cada una con su motivo);
--   * un rol de la aplicación tiene SUPERUSER, BYPASSRLS o CREATEROLE, es dueño de objetos, o es miembro (directo
--     o por varios niveles) de un rol que tiene esos atributos o es dueño de tablas de public;
--   * una vista de public no es security_invoker (salvo las de `vistas_sin_invoker_permitidas`, con su motivo);
--   * una tabla con `tenant_id` (o la propia `tenants`) no tiene FORCE ROW LEVEL SECURITY (salvo las de
--     `tablas_sin_force_permitidas`, con su motivo; hoy ninguna). Las funciones que cruzan negocios a propósito no son
--     excepciones de tabla: lo prueba turnos_94 con su lista (docs/force-rls.md).
-- Rol de la aplicación = todo rol que no sea del sistema ni de Supabase (`roles_ajenos`, con su motivo): un rol
-- nuevo entra solo al recorrido, sin tocar este archivo.
-- Las funciones SECURITY DEFINER (search_path fijo, EXECUTE solo para los roles del allowlist, nada para PUBLIC,
-- anon ni authenticated) las audita el pgTAP 44, que ya recorre pg_proc, tiene su allowlist y sus fixtures: no se
-- repite acá. Los privilegios de anon/authenticated los audita turnos_92; el inventario de privilegios efectivos
-- por rol lo genera scripts/inventario_privilegios.py.
-- Cada regla trae su fixture: las reglas de roles y de herencia leen una copia temporal del catálogo (un rol con
-- BYPASSRLS o SUPERUSER no se puede crear sin ser superusuario), así el fixture altera la copia y la regla real
-- se prueba tal cual. Al final: aislamiento entre dos negocios con roles reales de la app.
begin;
select plan(45);

-- Copias del catálogo, tomadas antes de cualquier cambio de este test.
create temp table rol_c as
  select oid::oid as oid, rolname::text as rolname, rolsuper, rolbypassrls, rolcreaterole from pg_roles;
create temp table membresia_c as
  select roleid::oid as rol, member::oid as miembro from pg_auth_members;
create temp table objeto_c as
  select c.oid::oid as oid, n.nspname::text as esquema, c.relname::text as relname, c.relkind::text as relkind,
         c.relowner::oid as dueno
    from pg_class c join pg_namespace n on n.oid = c.relnamespace
   where c.relkind in ('r', 'p', 'v', 'm', 'f')
     and n.nspname <> 'information_schema' and n.nspname not like 'pg\_%';

-- Roles que NO son de la aplicación (patrón de LIKE), con su motivo.
create temp table roles_ajenos (patron text primary key, motivo text not null check (length(trim(motivo)) > 0));
insert into roles_ajenos values
  ('postgres', 'Dueño de las migraciones y de las tablas; lo administra Supabase.'),
  ('pg\_%', 'Roles predefinidos de Postgres.'),
  ('supabase\_%', 'Roles internos de Supabase (supabase_admin, supabase_auth_admin, etc.); los administra la plataforma.'),
  ('cli\_login\_%', 'Rol temporal de login que crea la CLI de Supabase.'),
  ('anon', 'Rol de la API pública de Supabase: sus privilegios los audita turnos_92.'),
  ('authenticated', 'Rol de la API de Supabase para sesiones de Auth: sus privilegios los audita turnos_92.'),
  ('service_role', 'Rol de la API de Supabase con BYPASSRLS por diseño de la plataforma; la app no lo usa.'),
  ('authenticator', 'Rol de conexión de la API de Supabase.'),
  ('dashboard_user', 'Rol del panel de Supabase.'),
  ('pgbouncer', 'Rol del pooler de Supabase.'),
  ('pgsodium\_%', 'Roles de la extensión pgsodium, administrados por Supabase.');

-- Tablas de public sin RLS permitidas, con su motivo (hoy ninguna).
create temp table tablas_sin_rls_permitidas (
  tabla text primary key, motivo text not null check (length(trim(motivo)) > 0));
-- Vistas de public sin security_invoker permitidas, con su motivo (hoy ninguna).
create temp table vistas_sin_invoker_permitidas (
  vista text primary key, motivo text not null check (length(trim(motivo)) > 0));

-- Tablas con tenant_id sin FORCE permitidas, con su motivo (hoy ninguna).
create temp table tablas_sin_force_permitidas (
  tabla text primary key, motivo text not null check (length(trim(motivo)) > 0));

-- Regla 1: toda tabla de public tiene RLS
create temp view tablas_sin_rls as
  select c.relname::text as tabla
    from pg_class c
   where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p') and not c.relrowsecurity
     and not exists (select 1 from tablas_sin_rls_permitidas p where p.tabla = c.relname);

-- Regla 3: toda vista de public es security_invoker
create temp view vistas_sin_invoker as
  select c.relname::text as vista
    from pg_class c
   where c.relnamespace = 'public'::regnamespace and c.relkind = 'v'
     and not exists (select 1 from unnest(coalesce(c.reloptions, '{}'::text[])) o
                      where lower(o) in ('security_invoker=true', 'security_invoker=on', 'security_invoker=1',
                                         'security_invoker=yes', 'security_invoker=t'))
     and not exists (select 1 from vistas_sin_invoker_permitidas p where p.vista = c.relname);

-- Regla 4: toda tabla con tenant_id (y la propia tenants, cuya clave es id) tiene FORCE ROW LEVEL SECURITY
create temp view tablas_sin_force as
  select c.relname::text as tabla
    from pg_class c
   where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p') and not c.relforcerowsecurity
     and (c.relname = 'tenants'
          or exists (select 1 from pg_attribute a
                      where a.attrelid = c.oid and a.attname = 'tenant_id' and a.attnum > 0 and not a.attisdropped))
     and not exists (select 1 from tablas_sin_force_permitidas p where p.tabla = c.relname);

-- Regla 2: roles de la aplicación
create temp view roles_app as
  select r.* from rol_c r
   where not exists (select 1 from roles_ajenos a where r.rolname like a.patron);

create temp view ascendientes as
  with recursive c(rol, ascendiente) as (
    select m.miembro, m.rol from membresia_c m
    union
    select c.rol, m.rol from c join membresia_c m on m.miembro = c.ascendiente
  )
  select rol, ascendiente from c;

create temp view hallazgos_roles as
  select 'superuser'::text as regla, r.rolname as rol, ''::text as detalle from roles_app r where r.rolsuper
  union all
  select 'bypassrls', r.rolname, '' from roles_app r where r.rolbypassrls
  union all
  select 'createrole', r.rolname, '' from roles_app r where r.rolcreaterole
  union all
  select 'dueno_de_objetos', r.rolname, o.esquema || '.' || o.relname
    from roles_app r join objeto_c o on o.dueno = r.oid
  union all
  select 'hereda_de_rol_privilegiado', r.rolname, a.rolname
    from roles_app r
    join ascendientes s on s.rol = r.oid
    join rol_c a on a.oid = s.ascendiente
   where a.rolsuper or a.rolbypassrls or a.rolcreaterole
      or exists (select 1 from objeto_c o where o.dueno = a.oid and o.esquema = 'public' and o.relkind in ('r', 'p'));

create function pg_temp.resumen_roles() returns text language sql as $$
  select coalesce(string_agg(regla || ' ' || rol || case when detalle = '' then '' else ' ' || detalle end,
                             E'\n' order by regla, rol, detalle), '')
    from hallazgos_roles
$$;

-- ---------------------------------------------------------------------------
-- 1. El estado real está limpio y el recorrido alcanza a los roles de la app
-- ---------------------------------------------------------------------------
select is_empty(
  $$select r from unnest(array['bot_service', 'dashboard_service', 'platform_admin', 'platform_admin_readonly',
                               'purge_job', 'scheduler_job', 'web_reservas', 'enviador']) r
     where not exists (select 1 from roles_app a where a.rolname = r)$$,
  'el recorrido de roles alcanza a los 8 roles de login de la app');  -- 1
select is_empty(
  $$select rolname from roles_app where rolname in ('postgres', 'anon', 'authenticated', 'service_role')$$,
  'el recorrido de roles no incluye a los roles del sistema ni de Supabase');  -- 2
select is(pg_temp.resumen_roles(), '',
  'ningún rol de la app es superuser, bypassrls, createrole, dueño de objetos ni hereda de uno que lo sea');  -- 3
select is_empty($$select tabla from tablas_sin_rls$$, 'toda tabla de public tiene RLS (sin excepciones)');  -- 4
select is_empty($$select vista from vistas_sin_invoker$$, 'toda vista de public es security_invoker (sin excepciones)');  -- 5

-- ---------------------------------------------------------------------------
-- 2. Fixtures de tablas
-- ---------------------------------------------------------------------------
create table public.zz_sin_rls (id integer);
select is((select string_agg(tabla, ',') from tablas_sin_rls), 'zz_sin_rls',
  'una tabla de public sin RLS se detecta');  -- 6
alter table public.zz_sin_rls enable row level security;
select is_empty($$select tabla from tablas_sin_rls$$, 'activar RLS deja el recorrido limpio');  -- 7
alter table public.zz_sin_rls disable row level security;
insert into tablas_sin_rls_permitidas values ('zz_sin_rls', 'tabla de prueba con motivo');
select is_empty($$select tabla from tablas_sin_rls$$, 'una tabla sin RLS con excepción y motivo no se reporta');  -- 8
select throws_ok($$insert into tablas_sin_rls_permitidas values ('otra', '  ')$$, '23514',
  null, 'una excepción de tabla sin motivo se rechaza');  -- 9
delete from tablas_sin_rls_permitidas;
create table public.zz_particionada (id integer) partition by range (id);
select is((select string_agg(tabla, ',' order by tabla) from tablas_sin_rls), 'zz_particionada,zz_sin_rls',
  'una tabla particionada sin RLS también se detecta');  -- 10
drop table public.zz_particionada;
drop table public.zz_sin_rls;
select is_empty($$select tabla from tablas_sin_rls$$, 'sin las tablas de prueba el recorrido vuelve a estar limpio');  -- 11

-- ---------------------------------------------------------------------------
-- 3. Fixtures de vistas
-- ---------------------------------------------------------------------------
create view public.zz_vista as select 1 as x;
select is((select string_agg(vista, ',') from vistas_sin_invoker), 'zz_vista',
  'una vista de public sin security_invoker se detecta');  -- 12
alter view public.zz_vista set (security_invoker = true);
select is_empty($$select vista from vistas_sin_invoker$$, 'security_invoker=true deja la vista limpia');  -- 13
alter view public.zz_vista set (security_invoker = false);
select is((select string_agg(vista, ',') from vistas_sin_invoker), 'zz_vista',
  'security_invoker=false también se detecta');  -- 14
insert into vistas_sin_invoker_permitidas values ('zz_vista', 'vista de prueba con motivo');
select is_empty($$select vista from vistas_sin_invoker$$, 'una vista con excepción y motivo no se reporta');  -- 15
select throws_ok($$insert into vistas_sin_invoker_permitidas values ('otra', '')$$, '23514',
  null, 'una excepción de vista sin motivo se rechaza');  -- 16
delete from vistas_sin_invoker_permitidas;
drop view public.zz_vista;

-- ---------------------------------------------------------------------------
-- 4. Fixtures de roles (sobre la copia del catálogo)
-- ---------------------------------------------------------------------------
update rol_c set rolbypassrls = true where rolname = 'bot_service';
select is(pg_temp.resumen_roles(), 'bypassrls bot_service', 'un rol de la app con BYPASSRLS se detecta');  -- 17
update rol_c set rolbypassrls = false where rolname = 'bot_service';
select is(pg_temp.resumen_roles(), '', 'sin el atributo el rol vuelve a estar limpio');  -- 18

update rol_c set rolsuper = true where rolname = 'dashboard_service';
select is(pg_temp.resumen_roles(), 'superuser dashboard_service', 'un rol de la app con SUPERUSER se detecta');  -- 19
update rol_c set rolsuper = false where rolname = 'dashboard_service';

update rol_c set rolcreaterole = true where rolname = 'purge_job';
select is(pg_temp.resumen_roles(), 'createrole purge_job', 'un rol de la app con CREATEROLE se detecta');  -- 20
update rol_c set rolcreaterole = false where rolname = 'purge_job';

update objeto_c set dueno = (select oid from rol_c where rolname = 'enviador')
 where esquema = 'public' and relname = 'tenants';
select is(pg_temp.resumen_roles(), 'dueno_de_objetos enviador public.tenants',
  'un rol de la app dueño de una tabla se detecta');  -- 21
update objeto_c set dueno = (select relowner from pg_class where oid = 'public.tenants'::regclass)
 where esquema = 'public' and relname = 'tenants';

-- Herencia: directa de un rol con atributos, y transitiva (web_reservas -> scheduler_job -> anon con CREATEROLE)
update rol_c set rolcreaterole = true where rolname = 'anon';
insert into membresia_c select r.oid, a.oid from rol_c r, rol_c a where r.rolname = 'anon' and a.rolname = 'scheduler_job';
select is(pg_temp.resumen_roles(), 'hereda_de_rol_privilegiado scheduler_job anon',
  'un rol de la app miembro de un rol con CREATEROLE se detecta');  -- 22
insert into membresia_c select r.oid, a.oid from rol_c r, rol_c a where r.rolname = 'scheduler_job' and a.rolname = 'web_reservas';
select is(pg_temp.resumen_roles(), 'hereda_de_rol_privilegiado scheduler_job anon'
                                   || E'\nhereda_de_rol_privilegiado web_reservas anon',
  'la herencia en dos niveles también se detecta');  -- 23
delete from membresia_c where rol in (select oid from rol_c where rolname in ('anon', 'scheduler_job'))
   and miembro in (select oid from rol_c where rolname in ('scheduler_job', 'web_reservas'));
update rol_c set rolcreaterole = false where rolname = 'anon';
-- Herencia de un rol dueño de tablas de public (el de las migraciones)
insert into membresia_c
  select (select relowner from pg_class where oid = 'public.tenants'::regclass), oid from rol_c where rolname = 'enviador';
select ok(pg_temp.resumen_roles() like ('%hereda_de_rol_privilegiado enviador '
    || (select rolname from rol_c where oid = (select relowner from pg_class where oid = 'public.tenants'::regclass)) || '%'),
  'un rol de la app miembro de un rol dueño de tablas de public se detecta');  -- 24
delete from membresia_c where miembro = (select oid from rol_c where rolname = 'enviador');

-- Roles ajenos con atributos fuertes no se reportan; un rol nuevo que no está en las excepciones sí
update rol_c set rolbypassrls = true where rolname = 'service_role';
select is(pg_temp.resumen_roles(), '', 'service_role (BYPASSRLS por diseño de Supabase) está exceptuado');  -- 25
update rol_c set rolbypassrls = false where rolname = 'service_role';
insert into rol_c values (999999, 'zz_rol_nuevo', false, true, false);
select is(pg_temp.resumen_roles(), 'bypassrls zz_rol_nuevo', 'un rol nuevo que no está exceptuado entra al recorrido');  -- 26
delete from rol_c where rolname = 'zz_rol_nuevo';
select is(pg_temp.resumen_roles(), '', 'tras deshacer todos los fixtures de roles, el recorrido está limpio');  -- 27

-- ---------------------------------------------------------------------------
-- 4b. Fixtures de FORCE ROW LEVEL SECURITY
-- ---------------------------------------------------------------------------
select is_empty($$select tabla from tablas_sin_force$$,
  'toda tabla con tenant_id (y tenants) tiene FORCE ROW LEVEL SECURITY (sin excepciones)');  -- 40
create table public.zz_sin_force (id integer, tenant_id uuid);
alter table public.zz_sin_force enable row level security;
select is((select string_agg(tabla, ',') from tablas_sin_force), 'zz_sin_force',
  'una tabla con tenant_id y RLS pero sin FORCE se detecta');  -- 41
alter table public.zz_sin_force force row level security;
select is_empty($$select tabla from tablas_sin_force$$, 'con FORCE el recorrido queda limpio');  -- 42
alter table public.zz_sin_force no force row level security;
insert into tablas_sin_force_permitidas values ('zz_sin_force', 'tabla de prueba con motivo');
select is_empty($$select tabla from tablas_sin_force$$, 'una tabla sin FORCE con excepción y motivo no se reporta');  -- 43
select throws_ok($$insert into tablas_sin_force_permitidas values ('otra', ' ')$$, '23514',
  null, 'una excepción de FORCE sin motivo se rechaza');  -- 44
delete from tablas_sin_force_permitidas;
drop table public.zz_sin_force;
create table public.zz_particionada_negocio (id integer, tenant_id uuid) partition by range (id);
alter table public.zz_particionada_negocio enable row level security;
select is((select string_agg(tabla, ',') from tablas_sin_force), 'zz_particionada_negocio',
  'una tabla particionada con tenant_id sin FORCE también se detecta');  -- 45
drop table public.zz_particionada_negocio;

-- ---------------------------------------------------------------------------
-- 5. Aislamiento entre dos negocios con roles reales de la app (no superusuario)
-- ---------------------------------------------------------------------------
do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['bot_service', 'dashboard_service'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

-- Ejecuta p_sql como p_rol con el negocio p_ctx ('' = sin contexto). Devuelve 'ok <filas>' o 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_ctx text, p_sql text) returns text
language plpgsql as $$
declare
  v_filas bigint;
begin
  perform set_config('app.current_tenant_id', coalesce(p_ctx, ''), true);
  execute format('set role %I', p_rol);
  begin
    execute p_sql;
    get diagnostics v_filas = row_count;
    reset role;
    perform set_config('app.current_tenant_id', '', true);
    return 'ok ' || v_filas;
  exception when others then
    reset role;
    perform set_config('app.current_tenant_id', '', true);
    return 'err ' || sqlstate;
  end;
end
$$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-000000009311', 'A', 'auditoria-a'),
  ('00000000-0000-0000-0000-000000009312', 'B', 'auditoria-b');
insert into public.end_customers (id, tenant_id, name) values
  ('00000000-0000-0000-0000-00000000c311', '00000000-0000-0000-0000-000000009311', 'Ana'),
  ('00000000-0000-0000-0000-00000000c312', '00000000-0000-0000-0000-000000009312', 'Beto');

-- El mismo conjunto de casos para cada rol (los dos que escriben clientes)
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009311',
  $$select 1 from public.end_customers where tenant_id = '00000000-0000-0000-0000-000000009311'$$),
  'ok 1', 'bot_service: el negocio A ve su cliente');  -- 28
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009311',
  $$select 1 from public.end_customers where tenant_id = '00000000-0000-0000-0000-000000009312'$$),
  'ok 0', 'bot_service: el negocio A no ve los clientes del negocio B');  -- 29
select is(pg_temp.como('bot_service', '', 'select 1 from public.end_customers'),
  'ok 0', 'bot_service: sin contexto de negocio no ve ningún cliente');  -- 30
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009311',
  $$update public.end_customers set name = 'X' where tenant_id = '00000000-0000-0000-0000-000000009312'$$),
  'ok 0', 'bot_service: el negocio A no modifica clientes del negocio B');  -- 31
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009311',
  $$insert into public.end_customers (tenant_id, phone) values ('00000000-0000-0000-0000-000000009312', '+5491100000001')$$),
  'err 42501', 'bot_service: el negocio A no crea clientes en el negocio B');  -- 32
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009311',
  $$insert into public.end_customers (tenant_id, phone) values ('00000000-0000-0000-0000-000000009311', '+5491100000001')$$),
  'ok 1', 'bot_service: el negocio A sí crea clientes en su propio negocio (control del caso anterior)');  -- 33

select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009311',
  $$select 1 from public.end_customers where tenant_id = '00000000-0000-0000-0000-000000009311' and name = 'Ana'$$),
  'ok 1', 'dashboard_service: el negocio A ve su cliente');  -- 34
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009311',
  $$select 1 from public.end_customers where tenant_id = '00000000-0000-0000-0000-000000009312'$$),
  'ok 0', 'dashboard_service: el negocio A no ve los clientes del negocio B');  -- 35
select is(pg_temp.como('dashboard_service', '', 'select 1 from public.end_customers'),
  'ok 0', 'dashboard_service: sin contexto de negocio no ve ningún cliente');  -- 36
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009311',
  $$update public.end_customers set name = 'X' where tenant_id = '00000000-0000-0000-0000-000000009312'$$),
  'ok 0', 'dashboard_service: el negocio A no modifica clientes del negocio B');  -- 37
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009311',
  $$insert into public.end_customers (tenant_id, phone) values ('00000000-0000-0000-0000-000000009312', '+5491100000002')$$),
  'err 42501', 'dashboard_service: el negocio A no crea clientes en el negocio B');  -- 38
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009311',
  $$insert into public.end_customers (tenant_id, phone) values ('00000000-0000-0000-0000-000000009311', '+5491100000002')$$),
  'ok 1', 'dashboard_service: el negocio A sí crea clientes en su propio negocio (control del caso anterior)');  -- 39

select * from finish();
rollback;
