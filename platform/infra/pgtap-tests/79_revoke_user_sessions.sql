-- revoke_user_sessions: cierra las sesiones de Supabase Auth (y sus refresh tokens) de la cuenta de un owner.
-- La función autoriza por session_user (no se puede probar con SET ROLE): el cierre efectivo, que solo toca al owner
-- indicado, se prueba con una conexión real de platform_admin en los tests de integración del admin-backend. Acá se
-- prueban los grants y que cualquier otra sesión de base la rechaza sin tocar nada. Ids y mails se generan por corrida.
begin;
select plan(12);

select has_function('public', 'revoke_user_sessions', array['uuid'], 'la función existe');  -- 1
select is((select prosecdef from pg_proc where oid = 'public.revoke_user_sessions(uuid)'::regprocedure), true,  -- 2
  'es SECURITY DEFINER');
select ok(has_function_privilege('platform_admin', 'public.revoke_user_sessions(uuid)', 'EXECUTE'),  -- 3
  'platform_admin la ejecuta');
select is_empty(  -- 4
  $$select r from unnest(array['dashboard_service', 'platform_admin_readonly', 'bot_service', 'purge_job',
                               'scheduler_job', 'web_reservas', 'anon', 'authenticated', 'service_role']) r
     where has_function_privilege(r, 'public.revoke_user_sessions(uuid)', 'EXECUTE')$$,
  'ningún otro rol de aplicación la ejecuta');

select set_config('test.owner', gen_random_uuid()::text, false);
select set_config('test.otro', gen_random_uuid()::text, false);
insert into auth.users (id, email) values
  (current_setting('test.owner')::uuid, 'ow-' || md5(random()::text) || '@prueba.invalid'),
  (current_setting('test.otro')::uuid, 'ot-' || md5(random()::text) || '@prueba.invalid');
insert into public.tenants (id, name, slug) values ('00000000-0000-0000-0000-0000000079a1', 'Sesiones A', 'sesiones-a-79');
insert into public.tenant_users (tenant_id, auth_user_id, is_owner) values
  ('00000000-0000-0000-0000-0000000079a1', current_setting('test.owner')::uuid, true);
insert into auth.sessions (id, user_id) values
  ('00000000-0000-0000-0000-000000007901', current_setting('test.owner')::uuid),
  ('00000000-0000-0000-0000-000000007902', current_setting('test.otro')::uuid);
insert into auth.refresh_tokens (token, user_id, session_id, revoked)
  select md5(random()::text || s.id::text), s.user_id::text, s.id, false from auth.sessions s
   where s.id in ('00000000-0000-0000-0000-000000007901', '00000000-0000-0000-0000-000000007902');

select throws_ok(  -- 5
  $$select public.revoke_user_sessions(current_setting('test.owner')::uuid)$$, '42501', null,
  'una sesión de base que no es platform_admin la rechaza');
select throws_ok(  -- 6
  $$select public.revoke_user_sessions(null)$$, '42501', null, 'sin ser platform_admin rechaza también una cuenta nula');
select is((select count(*) from auth.sessions where user_id = current_setting('test.owner')::uuid), 1::bigint,  -- 7
  'la sesión del owner sigue ahí');
select is((select count(*) from auth.refresh_tokens where user_id = current_setting('test.owner')), 1::bigint,  -- 8
  'su refresh token también');
select is((select count(*) from auth.sessions where user_id = current_setting('test.otro')::uuid), 1::bigint,  -- 9
  'la sesión de otra cuenta sigue ahí');
select is((select provolatile from pg_proc where oid = 'public.revoke_user_sessions(uuid)'::regprocedure), 'v'::"char",  -- 11
  'es volátil (escribe)');
select is((select pronargs from pg_proc where oid = 'public.revoke_user_sessions(uuid)'::regprocedure), 1::smallint,  -- 12
  'recibe solo la cuenta');
select is((select prorettype::regtype::text from pg_proc where oid = 'public.revoke_user_sessions(uuid)'::regprocedure),  -- 13
  'integer', 'devuelve cuántas sesiones cerró');

select * from finish();
rollback;
