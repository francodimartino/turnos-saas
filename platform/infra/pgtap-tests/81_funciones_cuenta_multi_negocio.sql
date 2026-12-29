-- Funciones de cuenta que cruzan negocios: listar_negocios_de_cuenta, buscar_cuenta_por_email y aceptar_pertenencia.
-- La cuenta sale siempre de app.current_actor_id; una pertenencia sin aceptar o desactivada no da acceso.
begin;
select plan(23);

do $$
begin
  execute 'grant dashboard_service to current_user with inherit false, set true';
  execute 'grant platform_admin to current_user with inherit false, set true';
end
$$;

-- Ejecuta con el rol real y el actor dado; devuelve el texto del único valor o 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_actor text, p_sql text) returns text
language plpgsql as $$
declare
  v text;
begin
  perform set_config('app.current_actor_id', coalesce(p_actor, ''), true);
  perform set_config('app.current_tenant_id', '', true);
  execute format('set role %I', p_rol);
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

-- Cuentas: c1 (aceptada en A y B, pendiente en C, desactivada en D, en E suspendido), c2 (solo en B)
insert into auth.users (id, email) values
  ('00000000-0000-0000-0000-0000000081c1', 'Uno.Cuenta@Ejemplo.invalid'),
  ('00000000-0000-0000-0000-0000000081c2', 'dos.cuenta@ejemplo.invalid');
insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000081a1', 'Negocio A', 'cta-multi-a'),
  ('00000000-0000-0000-0000-0000000081a2', 'Negocio B', 'cta-multi-b'),
  ('00000000-0000-0000-0000-0000000081a3', 'Negocio C', 'cta-multi-c'),
  ('00000000-0000-0000-0000-0000000081a4', 'Negocio D', 'cta-multi-d'),
  ('00000000-0000-0000-0000-0000000081a5', 'Negocio E', 'cta-multi-e');
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, is_active, aceptada_at) values
  ('00000000-0000-0000-0000-0000000081b1', '00000000-0000-0000-0000-0000000081a1', '00000000-0000-0000-0000-0000000081c1', true, true, now()),
  ('00000000-0000-0000-0000-0000000081b2', '00000000-0000-0000-0000-0000000081a2', '00000000-0000-0000-0000-0000000081c1', false, true, now()),
  ('00000000-0000-0000-0000-0000000081b3', '00000000-0000-0000-0000-0000000081a3', '00000000-0000-0000-0000-0000000081c1', false, true, null),
  ('00000000-0000-0000-0000-0000000081b4', '00000000-0000-0000-0000-0000000081a4', '00000000-0000-0000-0000-0000000081c1', false, false, now()),
  ('00000000-0000-0000-0000-0000000081b5', '00000000-0000-0000-0000-0000000081a5', '00000000-0000-0000-0000-0000000081c1', false, true, now()),
  ('00000000-0000-0000-0000-0000000081b6', '00000000-0000-0000-0000-0000000081a2', '00000000-0000-0000-0000-0000000081c2', true, true, now());
update public.tenants set status = 'suspended' where id = '00000000-0000-0000-0000-0000000081a5';

create temp view lista_sql as select
  $$select coalesce(string_agg(nombre || ':' || is_owner::text, ',' order by nombre), '')
      from public.listar_negocios_de_cuenta()$$::text as q;

select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000081c1', (select q from lista_sql)),
  'Negocio A:true,Negocio B:false', 'lista solo pertenencias aceptadas y activas de negocios activos');  -- 1
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000081c2', (select q from lista_sql)),
  'Negocio B:true', 'una cuenta no ve las pertenencias de otra');  -- 2
select is(pg_temp.como('dashboard_service', '', (select q from lista_sql)), '', 'sin actor no lista nada');  -- 3
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000081c2',
  'select count(*)::text from public.tenant_users'), '0',
  'sin contexto de negocio dashboard_service sigue sin ver tenant_users directamente');  -- 4

select is(pg_temp.como('dashboard_service', '',
  $$select public.buscar_cuenta_por_email('UNO.cuenta@ejemplo.INVALID')::text$$),
  '00000000-0000-0000-0000-0000000081c1', 'busca el email sin distinguir mayúsculas');  -- 5
select is(pg_temp.como('platform_admin', '',
  $$select public.buscar_cuenta_por_email('dos.cuenta@ejemplo.invalid')::text$$),
  '00000000-0000-0000-0000-0000000081c2', 'platform_admin también busca');  -- 6
select is(pg_temp.como('dashboard_service', '',
  $$select public.buscar_cuenta_por_email('nadie@ejemplo.invalid')::text$$), '<null>', 'email sin cuenta: null');  -- 7
select is(pg_temp.como('dashboard_service', '', $$select public.buscar_cuenta_por_email('%')::text$$),
  '<null>', 'no admite comodines');  -- 8
select is(pg_temp.como('dashboard_service', '', $$select public.buscar_cuenta_por_email(null)::text$$),
  '<null>', 'email null: null');  -- 9

-- aceptar_pertenencia
create function pg_temp.aceptar(p_actor text, p_fila text) returns text language sql as $$
  select pg_temp.como('dashboard_service', p_actor, format(
    'select coalesce(string_agg(tenant_id::text || '':'' || aceptada_ahora::text, '',''), ''nada'') from public.aceptar_pertenencia(%L)',
    p_fila))
$$;

select is(pg_temp.aceptar('00000000-0000-0000-0000-0000000081c2', '00000000-0000-0000-0000-0000000081b3'),
  'nada', 'otra cuenta no puede aceptar la pertenencia');  -- 10
select is((select aceptada_at from public.tenant_users where id = '00000000-0000-0000-0000-0000000081b3'),
  null, 'y la fila sigue pendiente');  -- 11
select is(pg_temp.aceptar('', '00000000-0000-0000-0000-0000000081b3'), 'nada', 'sin actor no acepta');  -- 12
select is(pg_temp.aceptar('00000000-0000-0000-0000-0000000081c1', '00000000-0000-0000-0000-0000000081b3'),
  '00000000-0000-0000-0000-0000000081a3:true', 'la cuenta de la fila la acepta');  -- 13
select isnt((select aceptada_at from public.tenant_users where id = '00000000-0000-0000-0000-0000000081b3'),
  null, 'queda con aceptada_at');  -- 14
update public.tenant_users set aceptada_at = '2030-01-01 00:00+00' where id = '00000000-0000-0000-0000-0000000081b3';
select is(pg_temp.aceptar('00000000-0000-0000-0000-0000000081c1', '00000000-0000-0000-0000-0000000081b3'),
  '00000000-0000-0000-0000-0000000081a3:false', 'aceptar de nuevo es idempotente');  -- 15
select is((select aceptada_at from public.tenant_users where id = '00000000-0000-0000-0000-0000000081b3'),
  '2030-01-01 00:00+00'::timestamptz, 'y no cambia la fecha');  -- 16
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000081c1', (select q from lista_sql)),
  'Negocio A:true,Negocio B:false,Negocio C:false', 'la pertenencia aceptada ya se lista');  -- 17

update public.tenant_users set aceptada_at = null where id in
  ('00000000-0000-0000-0000-0000000081b4', '00000000-0000-0000-0000-0000000081b5');
select is(pg_temp.aceptar('00000000-0000-0000-0000-0000000081c1', '00000000-0000-0000-0000-0000000081b4'),
  'nada', 'una pertenencia desactivada no se acepta');  -- 18
select is(pg_temp.aceptar('00000000-0000-0000-0000-0000000081c1', '00000000-0000-0000-0000-0000000081b5'),
  'nada', 'ni la de un negocio suspendido');  -- 19
select is(pg_temp.aceptar('00000000-0000-0000-0000-0000000081c1', '00000000-0000-0000-0000-0000000081ff'),
  'nada', 'una fila inexistente no se distingue de una ajena');  -- 20

-- El contexto de negocio que fija para escribir no le queda a quien la llama
select set_config('app.current_actor_id', '00000000-0000-0000-0000-0000000081c2', true);
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000081a2', true);
update public.tenant_users set aceptada_at = null where id = '00000000-0000-0000-0000-0000000081b6';
select is((select count(*)::int from public.aceptar_pertenencia('00000000-0000-0000-0000-0000000081b6')), 1,
  'acepta con un contexto de negocio ya fijado');  -- 21
select is(current_setting('app.current_tenant_id', true), '00000000-0000-0000-0000-0000000081a2',
  'y lo deja como estaba');  -- 22

-- Si la escritura no toca la fila (otra transacción la cambió entre la lectura y la escritura) y sigue pendiente, no
-- se informa como aceptada. Se simula con un disparador que descarta la escritura.
update public.tenant_users set aceptada_at = null where id = '00000000-0000-0000-0000-0000000081b6';
create function pg_temp.descartar() returns trigger language plpgsql as $$ begin return null; end $$;
create trigger zz_descartar before update of aceptada_at on public.tenant_users
  for each row execute function pg_temp.descartar();
select is(pg_temp.aceptar('00000000-0000-0000-0000-0000000081c2', '00000000-0000-0000-0000-0000000081b6'),
  'nada', 'una pertenencia que queda pendiente no se devuelve');  -- 23

select * from finish();
rollback;
