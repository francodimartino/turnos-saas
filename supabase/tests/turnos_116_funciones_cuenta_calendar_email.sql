-- Funciones de cuenta: cuenta_tiene_calendar_conectado y descartar_solicitudes_cambio_email.
-- Miran TODAS las pertenencias de la cuenta del actor (activas, desactivadas, pendientes y de negocios suspendidos) y
-- no devuelven nada de ningún negocio.
begin;
select plan(16);

do $$
begin
  execute 'grant dashboard_service to current_user with inherit false, set true';
end
$$;

-- Ejecuta como el panel, con el actor y el negocio dados; devuelve el texto del único valor o 'err <sqlstate>'.
create function pg_temp.como(p_actor text, p_tenant text, p_sql text) returns text
language plpgsql as $$
declare
  v text;
begin
  perform set_config('app.current_actor_id', coalesce(p_actor, ''), true);
  perform set_config('app.current_tenant_id', coalesce(p_tenant, ''), true);
  set role dashboard_service;
  begin
    execute p_sql into v;
  exception when others then
    reset role;
    return 'err ' || sqlstate;
  end;
  reset role;
  return coalesce(v, '<null>');
end
$$;

-- c1: activa en A, desactivada en B, pendiente en C y en D (suspendido). c2: solo en A.
insert into auth.users (id, email) values
  ('00000000-0000-0000-0000-0000000115c1', 'uno.115@ejemplo.invalid'),
  ('00000000-0000-0000-0000-0000000115c2', 'dos.115@ejemplo.invalid');
insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000115a1', 'A', 'cta-115-a'),
  ('00000000-0000-0000-0000-0000000115a2', 'B', 'cta-115-b'),
  ('00000000-0000-0000-0000-0000000115a3', 'C', 'cta-115-c'),
  ('00000000-0000-0000-0000-0000000115a4', 'D', 'cta-115-d');
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, is_active, aceptada_at) values
  ('00000000-0000-0000-0000-0000000115b1', '00000000-0000-0000-0000-0000000115a1', '00000000-0000-0000-0000-0000000115c1', true, true, now()),
  ('00000000-0000-0000-0000-0000000115b2', '00000000-0000-0000-0000-0000000115a2', '00000000-0000-0000-0000-0000000115c1', false, false, now()),
  ('00000000-0000-0000-0000-0000000115b3', '00000000-0000-0000-0000-0000000115a3', '00000000-0000-0000-0000-0000000115c1', false, true, null),
  ('00000000-0000-0000-0000-0000000115b4', '00000000-0000-0000-0000-0000000115a4', '00000000-0000-0000-0000-0000000115c1', false, true, now()),
  ('00000000-0000-0000-0000-0000000115b5', '00000000-0000-0000-0000-0000000115a1', '00000000-0000-0000-0000-0000000115c2', false, true, now());
update public.tenants set status = 'suspended' where id = '00000000-0000-0000-0000-0000000115a4';
insert into public.professionals (id, tenant_id, name, tenant_user_id) values
  ('00000000-0000-0000-0000-0000000115d2', '00000000-0000-0000-0000-0000000115a2', 'PB', '00000000-0000-0000-0000-0000000115b2'),
  ('00000000-0000-0000-0000-0000000115d4', '00000000-0000-0000-0000-0000000115a4', 'PD', '00000000-0000-0000-0000-0000000115b4');

create temp view consultas as select
  'select public.cuenta_tiene_calendar_conectado()::text'::text as calendar,
  $$select 'ok' from (select public.descartar_solicitudes_cambio_email()) x$$::text as descartar;

select is(pg_temp.como('00000000-0000-0000-0000-0000000115c1', '', (select calendar from consultas)), 'false',
  'sin integraciones no hay calendario conectado');  -- 1
-- Una conexión en la ficha desactivada ya no se puede crear; la función igual tiene que contar la que hubiera.
alter table public.tenant_integrations disable trigger tenant_integrations_exige_cuenta_activa;
insert into public.tenant_integrations (tenant_id, integration_type, professional_id) values
  ('00000000-0000-0000-0000-0000000115a2', 'google_calendar', '00000000-0000-0000-0000-0000000115d2');
alter table public.tenant_integrations enable trigger tenant_integrations_exige_cuenta_activa;
select is(pg_temp.como('00000000-0000-0000-0000-0000000115c1', '', (select calendar from consultas)), 'true',
  'cuenta el de un negocio donde la persona está desactivada');  -- 2
delete from public.tenant_integrations where professional_id = '00000000-0000-0000-0000-0000000115d2';
-- La cuenta sigue siendo la del actor: sin ser owner, conectar pide ver turnos.
insert into public.tenant_user_permissions (tenant_user_id, permission_key)
values ('00000000-0000-0000-0000-0000000115b4', 'view_bookings');
insert into public.tenant_integrations (tenant_id, integration_type, professional_id) values
  ('00000000-0000-0000-0000-0000000115a4', 'google_calendar', '00000000-0000-0000-0000-0000000115d4');
select is(pg_temp.como('00000000-0000-0000-0000-0000000115c1', '', (select calendar from consultas)), 'true',
  'y el de un negocio suspendido');  -- 3
select is(pg_temp.como('00000000-0000-0000-0000-0000000115c2', '00000000-0000-0000-0000-0000000115a1',
  (select calendar from consultas)), 'false', 'el calendario de otra cuenta no cuenta');  -- 4
select is(pg_temp.como('', '00000000-0000-0000-0000-0000000115a4', (select calendar from consultas)), 'err 42501',
  'sin cuenta no responde');  -- 5

select set_config('app.current_actor_id', '00000000-0000-0000-0000-0000000115c1', true);
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000115a1', true);
select is(public.cuenta_tiene_calendar_conectado(), true, 'responde con un contexto de negocio ya fijado');  -- 6
select is(current_setting('app.current_tenant_id', true), '00000000-0000-0000-0000-0000000115a1',
  'y lo deja como estaba');  -- 7

-- Solicitudes: una pendiente de c1 en cada negocio, una usada de c1 en A y una pendiente de c2
insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at) values
  ('00000000-0000-0000-0000-0000000115a1', '00000000-0000-0000-0000-0000000115b1', 'usada@ejemplo.invalid', repeat('1', 64), now() + interval '1 hour');
update public.solicitudes_cambio_email set usada_at = now() where token_hash = repeat('1', 64);
insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at) values
  ('00000000-0000-0000-0000-0000000115a1', '00000000-0000-0000-0000-0000000115b1', 'a@ejemplo.invalid', repeat('2', 64), now() + interval '1 hour'),
  ('00000000-0000-0000-0000-0000000115a2', '00000000-0000-0000-0000-0000000115b2', 'b@ejemplo.invalid', repeat('3', 64), now() + interval '1 hour'),
  ('00000000-0000-0000-0000-0000000115a3', '00000000-0000-0000-0000-0000000115b3', 'c@ejemplo.invalid', repeat('4', 64), now() + interval '1 hour'),
  ('00000000-0000-0000-0000-0000000115a4', '00000000-0000-0000-0000-0000000115b4', 'd@ejemplo.invalid', repeat('5', 64), now() + interval '1 hour'),
  ('00000000-0000-0000-0000-0000000115a1', '00000000-0000-0000-0000-0000000115b5', 'otra@ejemplo.invalid', repeat('6', 64), now() + interval '1 hour');

create temp view quedan as
  select coalesce(string_agg(left(s.token_hash, 1), ',' order by s.token_hash), '') as hashes
    from public.solicitudes_cambio_email s
   where s.tenant_user_id::text like '00000000-0000-0000-0000-0000000115b_';

select is(pg_temp.como('', '00000000-0000-0000-0000-0000000115a1', (select descartar from consultas)), 'err 42501',
  'sin cuenta no borra');  -- 8
select is((select hashes from quedan), '1,2,3,4,5,6', 'y no borró nada');  -- 9
select is(pg_temp.como('00000000-0000-0000-0000-0000000115c1', '00000000-0000-0000-0000-0000000115a1',
  (select descartar from consultas)), 'ok', 'el panel descarta las pendientes de su cuenta');  -- 10
select is((select hashes from quedan), '1,6',
  'borra las de todos sus negocios y deja la usada y la de otra cuenta');  -- 11

select set_config('app.current_actor_id', '00000000-0000-0000-0000-0000000115c2', true);
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000115a1', true);
select lives_ok('select public.descartar_solicitudes_cambio_email()', 'acepta un contexto ya fijado');  -- 12
select is(current_setting('app.current_tenant_id', true), '00000000-0000-0000-0000-0000000115a1',
  'y lo deja como estaba');  -- 13
select is((select hashes from quedan), '1', 'la otra cuenta borra solo la suya');  -- 14

select is((select string_agg(r.rol || ':' || f.fn, ',' order by r.rol, f.fn)
             from unnest(array['anon', 'authenticated', 'service_role', 'bot_service', 'platform_admin', 'purge_job',
                               'scheduler_job', 'web_reservas', 'enviador']) as r(rol)
            cross join unnest(array['public.cuenta_tiene_calendar_conectado()',
                                    'public.descartar_solicitudes_cambio_email()']) as f(fn)
            where has_function_privilege(r.rol, f.fn, 'execute')),
  null, 'ningún otro rol las ejecuta');  -- 15
select ok(has_function_privilege('dashboard_service', 'public.cuenta_tiene_calendar_conectado()', 'execute')
          and has_function_privilege('dashboard_service', 'public.descartar_solicitudes_cambio_email()', 'execute'),
  'las ejecuta el panel');  -- 16

select * from finish();
rollback;
