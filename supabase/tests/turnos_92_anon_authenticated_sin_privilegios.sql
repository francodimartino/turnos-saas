-- anon y authenticated no tienen ningún privilegio sobre lo que la API de Supabase expone.
-- La app entra solo con roles propios (conexión directa): los roles que la API usa para el público (anon) y para
-- las sesiones de Supabase Auth (authenticated) no deben poder leer ni ejecutar nada. El test recorre de forma
-- dinámica los esquemas expuestos (los de `[api] schemas` de supabase/config.toml) y falla si encuentra, para
-- cualquiera de los dos roles, un privilegio sobre un esquema, una tabla (incluidos privilegios por columna), vista,
-- vista materializada, secuencia, función o tipo, o un privilegio por defecto. PUBLIC cuenta como vía de acceso:
-- se consulta con has_*_privilege, que suma lo heredado de PUBLIC.
-- Incluye la prueba de que el recorrido detecta cada clase de objeto (con objetos de prueba dentro de esta
-- transacción, que se descarta) y el aislamiento entre dos negocios con los roles reales.
begin;
select plan(37);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['bot_service'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

-- Esquemas expuestos por la API (supabase/config.toml, [api] schemas). Un test de Python verifica que coincida.
create temp table esquemas_expuestos (nombre text primary key);
insert into esquemas_expuestos values ('public'), ('graphql_public');

-- Excepciones explícitas, con su motivo. tipo: esquema | tabla | secuencia | funcion | tipo | defecto.
create temp table excepciones (tipo text, esquema text, objeto text, motivo text);
insert into excepciones values
  ('esquema', 'graphql_public', 'graphql_public',
   'Esquema administrado por Supabase (dueño supabase_admin): una migración no puede revocarlo. No expone datos: pg_graphql solo ve tablas que el rol puede leer, y ninguna lo es.'),
  ('funcion', 'graphql_public', 'graphql("operationName" text, query text, variables jsonb, extensions jsonb)',
   'Función administrada por Supabase (dueño supabase_admin), no revocable desde una migración. Sin tablas legibles no devuelve datos.');

-- Todo privilegio que anon o authenticated tienen (directo, por columna o heredado de PUBLIC), con o sin excepción.
create function pg_temp.privilegios_existentes()
returns table (tipo text, esquema text, objeto text, rol text, privilegio text)
language sql as $f$
  with roles(rol) as (values ('anon'), ('authenticated')),
  esq as (select n.oid, n.nspname from pg_namespace n join esquemas_expuestos e on e.nombre = n.nspname),
  hallazgos as (
    select 'esquema'::text as tipo, e.nspname::text as esquema, e.nspname::text as objeto, r.rol, p.priv
      from esq e cross join roles r cross join (values ('USAGE'), ('CREATE')) p(priv)
     where has_schema_privilege(r.rol, e.oid, p.priv)
    union all
    select case c.relkind when 'v' then 'vista' when 'm' then 'vista materializada' else 'tabla' end,
           e.nspname::text, c.relname::text, r.rol, p.priv
      from pg_class c join esq e on e.oid = c.relnamespace
      cross join roles r
      cross join (values ('SELECT'), ('INSERT'), ('UPDATE'), ('DELETE'), ('TRUNCATE'), ('REFERENCES'), ('TRIGGER')) p(priv)
     where c.relkind in ('r', 'p', 'v', 'm', 'f')
       and case when p.priv in ('SELECT', 'INSERT', 'UPDATE', 'REFERENCES')
                then has_any_column_privilege(r.rol, c.oid, p.priv)
                else has_table_privilege(r.rol, c.oid, p.priv) end
    union all
    select 'secuencia', e.nspname::text, c.relname::text, r.rol, p.priv
      from pg_class c join esq e on e.oid = c.relnamespace
      cross join roles r cross join (values ('USAGE'), ('SELECT'), ('UPDATE')) p(priv)
     where c.relkind = 'S' and has_sequence_privilege(r.rol, c.oid, p.priv)
    union all
    select 'funcion', e.nspname::text,
           pr.proname::text || '(' || pg_get_function_identity_arguments(pr.oid) || ')', r.rol, 'EXECUTE'
      from pg_proc pr join esq e on e.oid = pr.pronamespace
      cross join roles r
     where has_function_privilege(r.rol, pr.oid, 'EXECUTE')
       and not exists (select 1 from pg_depend d
                        where d.classid = 'pg_proc'::regclass and d.objid = pr.oid and d.deptype = 'e')
    union all
    select 'tipo', e.nspname::text, t.typname::text, r.rol, 'USAGE'
      from pg_type t join esq e on e.oid = t.typnamespace
      cross join roles r
     where t.typtype in ('b', 'c', 'd', 'e', 'r')
       and t.typcategory <> 'A'
       and (t.typtype <> 'c' or (select k.relkind from pg_class k where k.oid = t.typrelid) = 'c')
       and has_type_privilege(r.rol, t.oid, 'USAGE')
       and not exists (select 1 from pg_depend d
                        where d.classid = 'pg_type'::regclass and d.objid = t.oid and d.deptype = 'e')
    union all
    -- Privilegios por defecto del rol que crea los objetos (el que corre las migraciones y este test)
    select 'defecto', coalesce(n.nspname::text, '(global)'), d.defaclobjtype::text,
           coalesce(g.rolname::text, 'PUBLIC'), a.privilege_type
      from pg_default_acl d
      join pg_roles du on du.oid = d.defaclrole and du.rolname = current_user
      left join pg_namespace n on n.oid = d.defaclnamespace
      cross join lateral aclexplode(d.defaclacl) a
      left join pg_roles g on g.oid = a.grantee
     where (d.defaclnamespace = 0 or d.defaclnamespace in (select oid from esq))
       and (a.grantee = 0 or g.rolname in ('anon', 'authenticated'))
  )
  select h.tipo, h.esquema, h.objeto, h.rol, h.priv from hallazgos h
$f$;

-- Lo que existe y no está cubierto por una excepción.
create function pg_temp.privilegios_prohibidos()
returns table (tipo text, esquema text, objeto text, rol text, privilegio text)
language sql as $f$
  select h.tipo, h.esquema, h.objeto, h.rol, h.privilegio
    from pg_temp.privilegios_existentes() h
   where not exists (select 1 from excepciones x
                      where x.tipo = h.tipo and x.esquema = h.esquema and x.objeto = h.objeto)
$f$;

-- Excepciones que no corresponden a ningún privilegio actual (un objeto ya revocado o borrado).
create function pg_temp.excepciones_sin_privilegio() returns bigint language sql as $$
  select count(*) from excepciones x
   where not exists (select 1 from pg_temp.privilegios_existentes() h
                      where h.tipo = x.tipo and h.esquema = x.esquema and h.objeto = x.objeto)
$$;

-- Resumen legible de los hallazgos (cadena vacía si no hay), para que el diff del test diga qué sobra.
create function pg_temp.resumen() returns text language sql as $$
  select coalesce(string_agg(p.tipo || ' ' || p.esquema || '.' || p.objeto || ' ' || p.rol || ' ' || p.privilegio,
                             E'\n' order by p.tipo, p.esquema, p.objeto, p.rol, p.privilegio), '')
    from pg_temp.privilegios_prohibidos() p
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

-- ---------------------------------------------------------------------------
-- 1. El estado real de la base
-- ---------------------------------------------------------------------------
select ok((select count(*) from pg_namespace where nspname = 'public') = 1
      and (select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace
            where n.nspname = 'public' and c.relkind = 'r') > 10,
  'el recorrido tiene tablas que revisar en public');  -- 1
select is(pg_temp.resumen(), '', 'anon y authenticated no tienen ningún privilegio en los esquemas expuestos');  -- 2
select is((select count(*) from excepciones where motivo is null or length(trim(motivo)) < 20), 0::bigint,
  'toda excepción lleva su motivo');  -- 3
select is((select count(*) from (select tipo, esquema, objeto from excepciones group by 1, 2, 3 having count(*) > 1) d),
  0::bigint, 'la lista de excepciones no tiene duplicados');  -- 4
-- Una excepción vieja no puede quedar tapando nada: cada una corresponde a un privilegio que hoy existe.
select is((select count(*) from excepciones x
            where not exists (select 1 from esquemas_expuestos e where e.nombre = x.esquema)), 0::bigint,
  'las excepciones apuntan solo a esquemas expuestos');  -- 5
select is(pg_temp.excepciones_sin_privilegio(), 0::bigint,
  'cada excepción corresponde a un privilegio que hoy existe (una vieja sobre algo ya revocado falla)');  -- 5b

-- Verificaciones directas, por rol, de lo más sensible (sin pasar por el recorrido)
select is((select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace
            where n.nspname = 'public' and c.relkind in ('r', 'p', 'v', 'm', 'S')
              and (has_any_column_privilege('anon', c.oid, 'SELECT')
                   or has_any_column_privilege('authenticated', c.oid, 'SELECT')
                   or has_any_column_privilege('anon', c.oid, 'INSERT')
                   or has_any_column_privilege('authenticated', c.oid, 'INSERT')
                   or has_any_column_privilege('anon', c.oid, 'UPDATE')
                   or has_any_column_privilege('authenticated', c.oid, 'UPDATE'))
              and c.relkind <> 'S'), 0::bigint,
  'ninguna tabla de public se puede leer ni escribir (ni por columna) con anon o authenticated');  -- 6
select is((select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace
            where n.nspname = 'public'
              and (has_function_privilege('anon', p.oid, 'EXECUTE')
                   or has_function_privilege('authenticated', p.oid, 'EXECUTE'))), 0::bigint,
  'ninguna función de public es ejecutable por anon, authenticated ni PUBLIC');  -- 7
select ok(not has_schema_privilege('anon', 'public', 'USAGE') and not has_schema_privilege('authenticated', 'public', 'USAGE'),
  'anon y authenticated no tienen USAGE sobre el esquema public');  -- 8
select is((select count(*) from pg_default_acl d join pg_roles r on r.oid = d.defaclrole and r.rolname = current_user
            cross join lateral aclexplode(d.defaclacl) a
            where d.defaclnamespace in (0, 'public'::regnamespace)
              and (a.grantee = 0 or a.grantee in (select oid from pg_roles where rolname in ('anon', 'authenticated')))),
  0::bigint, 'el rol de las migraciones no deja privilegios por defecto para anon, authenticated ni PUBLIC');  -- 9

-- ---------------------------------------------------------------------------
-- 2. El recorrido detecta un objeto nuevo con grants (migración de prueba, descartada al final)
-- ---------------------------------------------------------------------------
-- Tabla con grant a anon
create table public.prueba_privilegios (id int, dato text);
grant select on public.prueba_privilegios to anon;
select is(pg_temp.resumen(), 'tabla public.prueba_privilegios anon SELECT',
  'una tabla nueva con SELECT para anon hace fallar el recorrido');  -- 10
-- La excepción explícita lo tapa solo con el mismo tipo, esquema y objeto
insert into excepciones values ('tabla', 'public', 'prueba_privilegios', 'Prueba de que la excepción se aplica');
select is(pg_temp.resumen(), '', 'una excepción explícita deja pasar exactamente ese objeto');  -- 11
delete from excepciones where objeto = 'prueba_privilegios';
-- Una excepción vieja (sobre un objeto que no tiene ningún privilegio) la detecta la aserción de excepciones
insert into excepciones values ('tabla', 'public', 'tabla_ya_revocada', 'Excepción vieja de prueba, sin privilegio detrás');
select is(pg_temp.excepciones_sin_privilegio(), 1::bigint,
  'una excepción sobre un objeto sin privilegios se detecta como vieja');  -- 11b
delete from excepciones where objeto = 'tabla_ya_revocada';
select is(pg_temp.excepciones_sin_privilegio(), 0::bigint,
  'sin la excepción vieja, la aserción vuelve a cuadrar');  -- 11c
-- Con authenticated y varios privilegios
grant insert, update, delete, truncate, references, trigger on public.prueba_privilegios to authenticated;
select is((select count(*) from pg_temp.privilegios_prohibidos() where rol = 'authenticated' and tipo = 'tabla'), 6::bigint,
  'cada privilegio de tabla de authenticated se detecta por separado');  -- 12
revoke all on public.prueba_privilegios from anon, authenticated;
select is(pg_temp.resumen(), '', 'revocar deja el recorrido limpio de nuevo');  -- 13
-- Privilegio solo por columna
grant update (dato) on public.prueba_privilegios to authenticated;
select is(pg_temp.resumen(), 'tabla public.prueba_privilegios authenticated UPDATE',
  'un privilegio por columna también se detecta');  -- 14
revoke all on public.prueba_privilegios from authenticated;
-- Vista
create view public.vista_prueba_privilegios as select 1 as uno;
grant select on public.vista_prueba_privilegios to anon;
select is(pg_temp.resumen(), 'vista public.vista_prueba_privilegios anon SELECT', 'una vista con grant a anon se detecta');  -- 15
drop view public.vista_prueba_privilegios;
-- Vista materializada
create materialized view public.vista_mat_prueba_privilegios as select 1 as uno;
grant select on public.vista_mat_prueba_privilegios to authenticated;
select is(pg_temp.resumen(), 'vista materializada public.vista_mat_prueba_privilegios authenticated SELECT',
  'una vista materializada con grant a authenticated se detecta');  -- 16
drop materialized view public.vista_mat_prueba_privilegios;
-- Secuencia
create sequence public.secuencia_prueba_privilegios;
grant usage on sequence public.secuencia_prueba_privilegios to anon;
select is(pg_temp.resumen(), 'secuencia public.secuencia_prueba_privilegios anon USAGE',
  'una secuencia con grant a anon se detecta');  -- 17
drop sequence public.secuencia_prueba_privilegios;
-- Función con grant explícito
create function public.funcion_prueba_privilegios() returns int language sql as 'select 1';
revoke all on function public.funcion_prueba_privilegios() from public, anon, authenticated;
select is(pg_temp.resumen(), '', 'una función revocada no se reporta');  -- 18
grant execute on function public.funcion_prueba_privilegios() to authenticated;
select is(pg_temp.resumen(), 'funcion public.funcion_prueba_privilegios() authenticated EXECUTE',
  'una función con EXECUTE para authenticated se detecta');  -- 19
-- Función con EXECUTE heredado de PUBLIC: cuenta para los dos roles
revoke all on function public.funcion_prueba_privilegios() from authenticated;
grant execute on function public.funcion_prueba_privilegios() to public;
select is(pg_temp.resumen(), 'funcion public.funcion_prueba_privilegios() anon EXECUTE'
                              || E'\nfuncion public.funcion_prueba_privilegios() authenticated EXECUTE',
  'EXECUTE para PUBLIC cuenta como acceso de anon y de authenticated');  -- 20
drop function public.funcion_prueba_privilegios();
-- Tipo: PUBLIC tiene USAGE por defecto, así que un tipo nuevo se detecta salvo que se revoque
create type public.tipo_prueba_privilegios as enum ('a', 'b');
select is(pg_temp.resumen(), 'tipo public.tipo_prueba_privilegios anon USAGE'
                              || E'\ntipo public.tipo_prueba_privilegios authenticated USAGE',
  'un tipo nuevo con USAGE heredado de PUBLIC se detecta');  -- 21
revoke usage on type public.tipo_prueba_privilegios from public;
select is(pg_temp.resumen(), '', 'revocar el USAGE de PUBLIC sobre el tipo lo deja limpio');  -- 22
drop type public.tipo_prueba_privilegios;
-- Esquema expuesto nuevo
create schema esquema_prueba_privilegios;
insert into esquemas_expuestos values ('esquema_prueba_privilegios');
grant usage on schema esquema_prueba_privilegios to anon;
select is(pg_temp.resumen(), 'esquema esquema_prueba_privilegios.esquema_prueba_privilegios anon USAGE',
  'el USAGE de anon sobre un esquema expuesto se detecta');  -- 23
revoke all on schema esquema_prueba_privilegios from anon;
-- Privilegios por defecto
alter default privileges in schema public grant select on tables to anon;
select ok(pg_temp.resumen() like 'defecto public.r anon SELECT%', 'un privilegio por defecto para anon se detecta');  -- 24
alter default privileges in schema public revoke select on tables from anon;
select is(pg_temp.resumen(), '', 'revocar el privilegio por defecto deja el recorrido limpio');  -- 25
delete from esquemas_expuestos where nombre = 'esquema_prueba_privilegios';
drop schema esquema_prueba_privilegios;
drop table public.prueba_privilegios;
select is(pg_temp.resumen(), '', 'sin los objetos de prueba, el recorrido vuelve a estar limpio');  -- 26

-- ---------------------------------------------------------------------------
-- 3. Con los roles reales: no leen ni escriben, y los negocios siguen aislados
-- ---------------------------------------------------------------------------
insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-000000009211', 'A', 'anonauth-a'),
  ('00000000-0000-0000-0000-000000009212', 'B', 'anonauth-b');
insert into public.end_customers (id, tenant_id, name) values
  ('00000000-0000-0000-0000-00000000c211', '00000000-0000-0000-0000-000000009211', 'Ana'),
  ('00000000-0000-0000-0000-00000000c212', '00000000-0000-0000-0000-000000009212', 'Beto');

select is(pg_temp.como('anon', '00000000-0000-0000-0000-000000009211', 'select * from public.tenants'),
  'err 42501', 'anon no lee negocios, ni con el contexto de un negocio');  -- 27
select is(pg_temp.como('authenticated', '00000000-0000-0000-0000-000000009211', 'select * from public.end_customers'),
  'err 42501', 'authenticated no lee clientes, ni con el contexto de un negocio');  -- 28
select is(pg_temp.como('anon', null,
  $$insert into public.end_customers (tenant_id, name) values ('00000000-0000-0000-0000-000000009211', 'X')$$),
  'err 42501', 'anon no inserta clientes');  -- 29
select is(pg_temp.como('authenticated', '00000000-0000-0000-0000-000000009212',
  $$update public.end_customers set name = 'X' where tenant_id = '00000000-0000-0000-0000-000000009212'$$),
  'err 42501', 'authenticated no modifica clientes de su negocio');  -- 30
select is(pg_temp.como('anon', null, 'select public.custom_access_token_hook(''{}''::jsonb)'),
  'err 42501', 'anon no ejecuta funciones de public');  -- 31
select is(pg_temp.como('authenticated', null, 'select count(*) from public.end_customers where false'),
  'err 42501', 'authenticated ni siquiera consulta con un filtro vacío (sin privilegio de tabla)');  -- 32

-- Aislamiento entre dos negocios con un rol real de la app (no superusuario)
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009211',
  $$select 1 from public.end_customers where tenant_id = '00000000-0000-0000-0000-000000009212' having count(*) > 0$$),
  'ok 0', 'el negocio A no ve los clientes del negocio B');  -- 33
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009211',
  $$update public.end_customers set name = 'Hackeado' where tenant_id = '00000000-0000-0000-0000-000000009212'$$),
  'ok 0', 'el negocio A no modifica clientes del negocio B');  -- 34

select * from finish();
rollback;
