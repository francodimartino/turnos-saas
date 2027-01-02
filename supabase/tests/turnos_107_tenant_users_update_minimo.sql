-- dashboard_service actualiza de tenant_users solo is_owner e is_active (alta y baja de personas del equipo). No puede
-- reescribir auth_user_id (atarse como dueño de su negocio), ni id, tenant_id ni created_at. De pending_invite_email solo
-- tiene INSERT, para la invitación sin cuenta (§2.9): en su negocio, pendiente y sin rol de owner; ni la lee ni la cambia.
-- Cubre: lista exacta de columnas, prueba negativa por columna, operaciones normales, `select ... for update`,
-- aislamiento entre dos negocios con el rol real y que el resto de los roles queda como estaba.
begin;
select plan(22);

do $$
begin
  execute 'grant dashboard_service to current_user with inherit false, set true';
end
$$;

-- Ejecuta p_sql como p_rol con el contexto de tenant; devuelve el texto o 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_tenant text, p_sql text) returns text
language plpgsql as $$
declare
  v_res text;
begin
  perform set_config('app.current_tenant_id', coalesce(p_tenant, ''), true);
  execute format('set role %I', p_rol);
  begin
    execute p_sql into v_res;
  exception when others then
    reset role;
    return 'err ' || sqlstate;
  end;
  reset role;
  return v_res;
end
$$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000107a1', 'A', 'tu-minimo-a'),
  ('00000000-0000-0000-0000-0000000107b1', 'B', 'tu-minimo-b');
insert into auth.users (id) values
  ('00000000-0000-0000-0000-0000000107c1'),
  ('00000000-0000-0000-0000-0000000107c2'),
  ('00000000-0000-0000-0000-0000000107c3');
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, is_active) values
  ('00000000-0000-0000-0000-0000000107d1', '00000000-0000-0000-0000-0000000107a1', '00000000-0000-0000-0000-0000000107c1', true, true),
  ('00000000-0000-0000-0000-0000000107d2', '00000000-0000-0000-0000-0000000107a1', '00000000-0000-0000-0000-0000000107c2', false, true),
  ('00000000-0000-0000-0000-0000000107d3', '00000000-0000-0000-0000-0000000107b1', '00000000-0000-0000-0000-0000000107c3', true, true);

-- Lista exacta
select is(
  (select string_agg(attname::text, ',' order by attname) from pg_attribute
    where attrelid = 'public.tenant_users'::regclass and attnum > 0 and not attisdropped
      and has_column_privilege('dashboard_service', attrelid, attnum, 'UPDATE')),
  'aceptada_at,display_name,invitada_at,is_active,is_owner',
  'dashboard_service actualiza solo estado, rol, perfil y el pedido de anotar el envío (invitada_at) de tenant_users');
select ok(not has_table_privilege('dashboard_service', 'public.tenant_users', 'UPDATE'),
  'dashboard_service no tiene UPDATE de tabla completa en tenant_users');
select is(
  (select string_agg(attname::text, ',' order by attname) from pg_attribute
    where attrelid = 'public.tenant_users'::regclass and attnum > 0 and not attisdropped
      and has_column_privilege('dashboard_service', attrelid, attnum, 'INSERT')),
  'aceptada_at,auth_user_id,created_at,display_name,id,is_active,is_owner,pending_invite_email,tenant_id',
  'dashboard_service conserva el INSERT de tenant_users');
select ok(not has_column_privilege('dashboard_service', 'public.tenant_users', 'pending_invite_email', 'SELECT')
          and not has_column_privilege('dashboard_service', 'public.tenant_users', 'pending_invite_email', 'UPDATE'),
  'dashboard_service no lee ni actualiza pending_invite_email');

-- Prueba negativa por columna
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $$update public.tenant_users set auth_user_id = '00000000-0000-0000-0000-0000000107c2'
     where id = '00000000-0000-0000-0000-0000000107d1' returning 'ok'$$),
  'err 42501', 'dashboard_service no reescribe auth_user_id');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $$update public.tenant_users set tenant_id = '00000000-0000-0000-0000-0000000107b1'
     where id = '00000000-0000-0000-0000-0000000107d2' returning 'ok'$$),
  'err 42501', 'dashboard_service no reescribe tenant_id');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $$update public.tenant_users set id = gen_random_uuid()
     where id = '00000000-0000-0000-0000-0000000107d2' returning 'ok'$$),
  'err 42501', 'dashboard_service no reescribe id');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $$update public.tenant_users set created_at = now()
     where id = '00000000-0000-0000-0000-0000000107d2' returning 'ok'$$),
  'err 42501', 'dashboard_service no reescribe created_at');

-- Operaciones normales
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $$select id::text from public.tenant_users
     where tenant_id = '00000000-0000-0000-0000-0000000107a1' and id = '00000000-0000-0000-0000-0000000107d2' for update$$),
  '00000000-0000-0000-0000-0000000107d2', 'select ... for update sigue funcionando');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $$update public.tenant_users set is_active = false
     where tenant_id = '00000000-0000-0000-0000-0000000107a1' and id = '00000000-0000-0000-0000-0000000107d2'
     returning is_active::text$$),
  'false', 'dashboard_service da de baja a una persona (is_active)');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $$update public.tenant_users set is_owner = true
     where tenant_id = '00000000-0000-0000-0000-0000000107a1' and id = '00000000-0000-0000-0000-0000000107d2'
     returning is_owner::text$$),
  'true', 'dashboard_service cambia is_owner');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $$insert into public.tenant_users (tenant_id, is_owner) values ('00000000-0000-0000-0000-0000000107a1', false)
     returning 'ok'$$),
  'ok', 'dashboard_service sigue insertando personas de su negocio');

-- Aislamiento: no toca personas de otro negocio
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $$with u as (update public.tenant_users set is_active = false
     where id = '00000000-0000-0000-0000-0000000107d3' returning 1) select count(*)::text from u$$),
  '0', 'dashboard_service no actualiza personas de otro negocio');

-- La invitación sin cuenta: solo pendiente, sin rol de owner y en su negocio
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $$insert into public.tenant_users (tenant_id, pending_invite_email)
     values ('00000000-0000-0000-0000-0000000107a1', 'sin-cuenta-107@ejemplo.invalid') returning 'ok'$$),
  'ok', 'dashboard_service guarda una invitación sin cuenta en su negocio');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $$insert into public.tenant_users (tenant_id, pending_invite_email)
     values ('00000000-0000-0000-0000-0000000107b1', 'otro-107@ejemplo.invalid') returning 'ok'$$),
  'err 42501', 'dashboard_service no la escribe en otro negocio');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $$update public.tenant_users set pending_invite_email = 'cambiado-107@ejemplo.invalid'
     where id = '00000000-0000-0000-0000-0000000107d2' returning 'ok'$$),
  'err 42501', 'dashboard_service no la actualiza');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $$insert into public.tenant_users (tenant_id, is_owner, pending_invite_email)
     values ('00000000-0000-0000-0000-0000000107a1', true, 'owner-107@ejemplo.invalid') returning 'ok'$$),
  'err 42501', 'una invitación sin cuenta no nace owner');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $$insert into public.tenant_users (tenant_id, aceptada_at, pending_invite_email)
     values ('00000000-0000-0000-0000-0000000107a1', now(), 'aceptada-107@ejemplo.invalid') returning 'ok'$$),
  'err 42501', 'ni aceptada: no puede quedar como destinataria de avisos');

-- Los demás roles quedan como estaban
select ok(has_column_privilege('platform_admin', 'public.tenant_users', 'auth_user_id', 'UPDATE'),
  'platform_admin conserva el UPDATE de tenant_users (vincula la cuenta del owner invitado)');
select ok(not has_any_column_privilege('platform_admin_readonly', 'public.tenant_users', 'INSERT,UPDATE'),
  'platform_admin_readonly sigue sin escribir tenant_users');
select ok(not has_any_column_privilege('bot_service', 'public.tenant_users', 'SELECT,INSERT,UPDATE'),
  'bot_service sigue sin acceso a tenant_users');
select is((select auth_user_id::text from public.tenant_users where id = '00000000-0000-0000-0000-0000000107d1'),
  '00000000-0000-0000-0000-0000000107c1', 'el owner conserva su cuenta tras los intentos de reescribirla');

select * from finish();
rollback;
