-- unlink_platform_admin_accounts: la purga no borra la cuenta de Auth de un platform admin ni la de quien está además
-- en otro negocio. Desvincula de tenant_users (auth_user_id a null) solo esas cuentas y solo en un tenant en purging;
-- devuelve esas cuentas para que el job las excluya de la eliminación en Auth.
begin;
select plan(21);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['purge_job', 'bot_service'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

create function pg_temp.como(p_rol text, p_sql text) returns text
language plpgsql as $$
declare
  v text;
begin
  execute format('set role %I', p_rol);
  begin
    execute p_sql into v;
    reset role;
    return coalesce(v, '<null>');
  exception when others then
    reset role;
    return 'err ' || sqlstate;
  end;
end
$$;

insert into public.tenants (id, name, slug, status, deactivated_at) values
  ('00000000-0000-0000-0000-0000000000d1', 'En purga', 'pa-purging', 'inactive', now() - interval '100 days'),
  ('00000000-0000-0000-0000-0000000000d2', 'Inactivo', 'pa-inactivo', 'inactive', now() - interval '100 days');
select public.begin_tenant_purge('00000000-0000-0000-0000-0000000000d1');

insert into auth.users (id) values
  ('00000000-0000-0000-0000-0000000000a1'), ('00000000-0000-0000-0000-0000000000a2'),
  ('00000000-0000-0000-0000-0000000000a3');
insert into public.platform_admins (auth_user_id) values ('00000000-0000-0000-0000-0000000000a1');
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner) values
  ('00000000-0000-0000-0000-0000000000b1', '00000000-0000-0000-0000-0000000000d1', '00000000-0000-0000-0000-0000000000a1', true),
  ('00000000-0000-0000-0000-0000000000b2', '00000000-0000-0000-0000-0000000000d1', '00000000-0000-0000-0000-0000000000a2', false),
  ('00000000-0000-0000-0000-0000000000b3', '00000000-0000-0000-0000-0000000000d2', '00000000-0000-0000-0000-0000000000a3', true);

select ok(has_function_privilege('purge_job', 'public.unlink_platform_admin_accounts(uuid)', 'execute'),  -- 1
  'purge_job la ejecuta');
select is_empty(  -- 2
  $$select r from unnest(array['bot_service', 'dashboard_service', 'platform_admin', 'platform_admin_readonly',
                               'scheduler_job', 'anon', 'authenticated', 'service_role']) r
     where has_function_privilege(r, 'public.unlink_platform_admin_accounts(uuid)', 'execute')$$,
  'ningún otro rol la ejecuta');
select is(pg_temp.como('bot_service',  -- 3
  $$select count(*)::text from public.unlink_platform_admin_accounts('00000000-0000-0000-0000-0000000000d1')$$),
  'err 42501', 'bot_service no puede');
select is(pg_temp.como('purge_job',  -- 4
  $$select count(*)::text from public.unlink_platform_admin_accounts('00000000-0000-0000-0000-0000000000d2')$$),
  'err 23514', 'rechaza un tenant que no está en purging');
select is(pg_temp.como('purge_job',  -- 5
  $$select count(*)::text from public.unlink_platform_admin_accounts('00000000-0000-0000-0000-0000000000ff')$$),
  'err P0002', 'rechaza un tenant inexistente');
select is((select auth_user_id from public.tenant_users where id = '00000000-0000-0000-0000-0000000000b3'),  -- 6
  '00000000-0000-0000-0000-0000000000a3'::uuid, 'el rechazo no tocó nada');

select is(pg_temp.como('purge_job',  -- 7
  $$select string_agg(u::text, ',') from public.unlink_platform_admin_accounts('00000000-0000-0000-0000-0000000000d1') u$$),
  '00000000-0000-0000-0000-0000000000a1', 'devuelve solo la cuenta del platform admin');
select is((select auth_user_id from public.tenant_users where id = '00000000-0000-0000-0000-0000000000b1'), null,  -- 8
  'la fila del admin queda desvinculada');
select is((select auth_user_id from public.tenant_users where id = '00000000-0000-0000-0000-0000000000b2'),  -- 9
  '00000000-0000-0000-0000-0000000000a2'::uuid, 'la cuenta de staff común sigue vinculada');
select is((select count(*) from auth.users where id = '00000000-0000-0000-0000-0000000000a1'), 1::bigint,  -- 10
  'la cuenta de Auth del admin no se toca');
select is(pg_temp.como('purge_job',  -- 11
  $$select count(*)::text from public.unlink_platform_admin_accounts('00000000-0000-0000-0000-0000000000d1')$$),
  '0', 'idempotente: una segunda llamada no devuelve nada');

-- ---------------------------------------------------------------------------
-- Cuentas compartidas entre negocios
-- ---------------------------------------------------------------------------
-- En purga: e1. Otros negocios: e2 activo, e3 suspendido, e4 dado de baja. Cuentas de e1: c1 (también en e2, sin
-- aceptar), c2 (en e3, desactivada), c3 (en e4), c4 (solo en e1).
insert into public.tenants (id, name, slug, status, deactivated_at) values
  ('00000000-0000-0000-0000-0000000056e1', 'Compartida 1', 'pc-uno', 'inactive', now() - interval '100 days'),
  ('00000000-0000-0000-0000-0000000056e2', 'Compartida 2', 'pc-dos', 'active', null),
  ('00000000-0000-0000-0000-0000000056e3', 'Compartida 3', 'pc-tres', 'suspended', null),
  ('00000000-0000-0000-0000-0000000056e4', 'Compartida 4', 'pc-cuatro', 'inactive', now() - interval '100 days');
select public.begin_tenant_purge('00000000-0000-0000-0000-0000000056e1');
insert into auth.users (id) values ('00000000-0000-0000-0000-0000000056c1'), ('00000000-0000-0000-0000-0000000056c2'), ('00000000-0000-0000-0000-0000000056c3'), ('00000000-0000-0000-0000-0000000056c4');
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, is_active, aceptada_at) values
  ('00000000-0000-0000-0000-000000005611', '00000000-0000-0000-0000-0000000056e1', '00000000-0000-0000-0000-0000000056c1', true, true, now()),
  ('00000000-0000-0000-0000-000000005612', '00000000-0000-0000-0000-0000000056e1', '00000000-0000-0000-0000-0000000056c2', false, true, now()),
  ('00000000-0000-0000-0000-000000005613', '00000000-0000-0000-0000-0000000056e1', '00000000-0000-0000-0000-0000000056c3', false, true, now()),
  ('00000000-0000-0000-0000-000000005614', '00000000-0000-0000-0000-0000000056e1', '00000000-0000-0000-0000-0000000056c4', false, true, now()),
  ('00000000-0000-0000-0000-000000005621', '00000000-0000-0000-0000-0000000056e2', '00000000-0000-0000-0000-0000000056c1', false, true, null),
  ('00000000-0000-0000-0000-000000005632', '00000000-0000-0000-0000-0000000056e3', '00000000-0000-0000-0000-0000000056c2', false, false, now()),
  ('00000000-0000-0000-0000-000000005643', '00000000-0000-0000-0000-0000000056e4', '00000000-0000-0000-0000-0000000056c3', true, true, now());

select is(pg_temp.como('purge_job',  -- 12
  $$select string_agg(u::text, ',') from public.unlink_platform_admin_accounts('00000000-0000-0000-0000-0000000056e1') u$$),
  '00000000-0000-0000-0000-0000000056c1' || ',' || '00000000-0000-0000-0000-0000000056c2' || ',' || '00000000-0000-0000-0000-0000000056c3',
  'devuelve las cuentas que están en un negocio activo, suspendido o dado de baja');
select is((select count(*) from public.tenant_users  -- 13
            where tenant_id = '00000000-0000-0000-0000-0000000056e1' and auth_user_id is not null), 1::bigint,
  'en el negocio en purga solo queda vinculada la cuenta exclusiva');
select is((select auth_user_id from public.tenant_users where id = '00000000-0000-0000-0000-000000005614'), '00000000-0000-0000-0000-0000000056c4'::uuid,  -- 14
  'y es la exclusiva');
select is((select count(*) from public.tenant_users  -- 15
            where id in ('00000000-0000-0000-0000-000000005621', '00000000-0000-0000-0000-000000005632', '00000000-0000-0000-0000-000000005643') and auth_user_id is not null), 3::bigint,
  'las filas de los otros negocios siguen vinculadas');

-- una pertenencia nueva entre dos llamadas: la segunda omite esa cuenta
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner) values
  ('00000000-0000-0000-0000-000000005624', '00000000-0000-0000-0000-0000000056e2', '00000000-0000-0000-0000-0000000056c4', false);
select is(pg_temp.como('purge_job',  -- 16
  $$select string_agg(u::text, ',') from public.unlink_platform_admin_accounts('00000000-0000-0000-0000-0000000056e1') u$$),
  '00000000-0000-0000-0000-0000000056c4', 'una nueva llamada devuelve la cuenta que pasó a estar compartida');
select is((select auth_user_id from public.tenant_users where id = '00000000-0000-0000-0000-000000005624'), '00000000-0000-0000-0000-0000000056c4'::uuid,  -- 17
  'y conserva su pertenencia nueva');

-- un negocio purged no cuenta: la cuenta que solo está además en él se borra
insert into auth.users (id) values ('00000000-0000-0000-0000-0000000056c5');
update public.tenants set status = 'inactive', deactivated_at = now() - interval '100 days' where id = '00000000-0000-0000-0000-0000000056e2';
select public.begin_tenant_purge('00000000-0000-0000-0000-0000000056e2');
insert into public.tenants (id, name, slug, status, deactivated_at) values
  ('00000000-0000-0000-0000-0000000056e5', 'Ya purgado', 'pc-cinco', 'inactive', now() - interval '100 days');
select public.begin_tenant_purge('00000000-0000-0000-0000-0000000056e5');
update public.tenants set status = 'purged' where id = '00000000-0000-0000-0000-0000000056e5';
insert into public.tenant_users (tenant_id, auth_user_id, is_owner) values
  ('00000000-0000-0000-0000-0000000056e2', '00000000-0000-0000-0000-0000000056c5', false), ('00000000-0000-0000-0000-0000000056e5', '00000000-0000-0000-0000-0000000056c5', false);
select is(pg_temp.como('purge_job',  -- 18
  $$select count(*)::text from public.unlink_platform_admin_accounts('00000000-0000-0000-0000-0000000056e2') u where u = '00000000-0000-0000-0000-0000000056c5'$$),
  '0', 'estar además en un negocio purged no la hace compartida');
select is((select auth_user_id from public.tenant_users  -- 19
            where tenant_id = '00000000-0000-0000-0000-0000000056e2' and auth_user_id = '00000000-0000-0000-0000-0000000056c5'), '00000000-0000-0000-0000-0000000056c5'::uuid,
  'la cuenta queda vinculada para que el job la borre');

-- la función conserva su definición de seguridad y su capacidad de cruce
select ok((select prosecdef and proconfig @> array['search_path=""', 'application_name=cruza_negocios:purga']  -- 20
             from pg_proc where oid = 'public.unlink_platform_admin_accounts(uuid)'::regprocedure),
  'SECURITY DEFINER, search_path vacío y capacidad purga');
select ok((select prosecdef and proconfig @> array['search_path=""', 'application_name=cruza_negocios:purga']  -- 21
             from pg_proc where oid = 'public.purge_tenant_data(uuid)'::regprocedure),
  'purge_tenant_data también');

select * from finish();
rollback;
