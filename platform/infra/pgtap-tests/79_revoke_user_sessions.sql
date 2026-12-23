-- revoke_user_sessions: cierra las sesiones de Supabase Auth (y sus refresh tokens) de un owner, y solo las suyas.
-- Solo platform_admin la ejecuta y solo sobre la cuenta de un owner. Los ids y tokens se generan por corrida.
begin;
select plan(11);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['dashboard_service', 'platform_admin', 'platform_admin_readonly'] loop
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
    return 'err ' || sqlstate || ' ' || sqlerrm;
  end;
end
$$;

select set_config('test.owner_a', gen_random_uuid()::text, false);
select set_config('test.staff_a', gen_random_uuid()::text, false);
select set_config('test.owner_b', gen_random_uuid()::text, false);

insert into auth.users (id, email) values
  (current_setting('test.owner_a')::uuid, 'oa-' || md5(random()::text) || '@prueba.invalid'),
  (current_setting('test.staff_a')::uuid, 'sa-' || md5(random()::text) || '@prueba.invalid'),
  (current_setting('test.owner_b')::uuid, 'ob-' || md5(random()::text) || '@prueba.invalid');
insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000079a1', 'Sesiones A', 'sesiones-a-79'),
  ('00000000-0000-0000-0000-0000000079b1', 'Sesiones B', 'sesiones-b-79');
insert into public.tenant_users (tenant_id, auth_user_id, is_owner) values
  ('00000000-0000-0000-0000-0000000079a1', current_setting('test.owner_a')::uuid, true),
  ('00000000-0000-0000-0000-0000000079a1', current_setting('test.staff_a')::uuid, false),
  ('00000000-0000-0000-0000-0000000079b1', current_setting('test.owner_b')::uuid, true);

-- Dos sesiones del owner A, una del staff A y una del owner B, cada una con su refresh token.
insert into auth.sessions (id, user_id) values
  ('00000000-0000-0000-0000-000000007901', current_setting('test.owner_a')::uuid),
  ('00000000-0000-0000-0000-000000007902', current_setting('test.owner_a')::uuid),
  ('00000000-0000-0000-0000-000000007903', current_setting('test.staff_a')::uuid),
  ('00000000-0000-0000-0000-000000007904', current_setting('test.owner_b')::uuid);
insert into auth.refresh_tokens (token, user_id, session_id, revoked)
  select md5(random()::text || s.id::text), s.user_id::text, s.id, false from auth.sessions s
   where s.id::text like '00000000-0000-0000-0000-0000000079%';

select is(pg_temp.como('platform_admin',  -- 1
  $$select public.revoke_user_sessions(current_setting('test.owner_a')::uuid)::text$$), '2',
  'platform_admin cierra las 2 sesiones del owner A');
select is((select count(*) from auth.sessions where user_id = current_setting('test.owner_a')::uuid), 0::bigint,  -- 2
  'el owner A quedó sin sesiones');
select is((select count(*) from auth.refresh_tokens where user_id = current_setting('test.owner_a')), 0::bigint,  -- 3
  'el owner A quedó sin refresh tokens');
select is((select count(*) from auth.sessions where user_id = current_setting('test.staff_a')::uuid), 1::bigint,  -- 4
  'el staff del mismo negocio conserva su sesión');
select is((select count(*) from auth.sessions where user_id = current_setting('test.owner_b')::uuid), 1::bigint,  -- 5
  'el owner de otro negocio conserva su sesión');
select is((select count(*) from auth.refresh_tokens where user_id = current_setting('test.owner_b')), 1::bigint,  -- 6
  'el owner de otro negocio conserva su refresh token');
select is(pg_temp.como('platform_admin',  -- 7
  $$select public.revoke_user_sessions(current_setting('test.owner_a')::uuid)::text$$), '0',
  'repetirlo es inocuo: 0 sesiones');
select ok(pg_temp.como('platform_admin',  -- 8
  $$select public.revoke_user_sessions(current_setting('test.staff_a')::uuid)::text$$) like 'err 42501%',
  'no cierra las sesiones de quien no es owner');
select ok(pg_temp.como('platform_admin',  -- 9
  $$select public.revoke_user_sessions(null)::text$$) like 'err 22004%', 'una cuenta nula se rechaza');
select ok(pg_temp.como('dashboard_service',  -- 10
  $$select public.revoke_user_sessions(current_setting('test.owner_b')::uuid)::text$$) like 'err 42501%',
  'dashboard_service no puede ejecutarla');
select ok(pg_temp.como('platform_admin_readonly',  -- 11
  $$select public.revoke_user_sessions(current_setting('test.owner_b')::uuid)::text$$) like 'err 42501%',
  'platform_admin_readonly no puede ejecutarla');

select * from finish();
rollback;
