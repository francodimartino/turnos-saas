-- confirmar_telefono_cliente: el panel da por comprobado un teléfono escrito en la web (ARCHITECTURE.md §2.8).
-- Cubre: quién la puede ejecutar (solo dashboard_service: ni anon, authenticated, service_role, platform_admin,
-- bot_service ni web_reservas), que solo marca el número que se vio, que no cruza negocios, que sin contexto falla,
-- que una ficha anonimizada no se marca y que un número nuevo escrito en la web no hereda la marca.
begin;
select plan(28);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['anon', 'authenticated', 'service_role', 'platform_admin', 'platform_admin_readonly',
                               'bot_service', 'dashboard_service', 'web_reservas'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

-- Ejecuta p_sql como p_rol con el negocio p_ctx ('' = sin contexto); devuelve su único valor o 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_ctx text, p_sql text) returns text
language plpgsql as $$
declare
  v_res text;
begin
  perform set_config('app.current_tenant_id', p_ctx, true);
  perform set_config('app.current_actor_id', '00000000-0000-0000-0000-0000000125f1', true);
  execute format('set role %I', p_rol);
  begin
    execute p_sql into v_res;
  exception when others then
    reset role;
    return 'err ' || sqlstate;
  end;
  reset role;
  return coalesce(v_res, 'ok');
end
$$;

create function pg_temp.confirmar(p_rol text, p_ctx text, p_ficha text, p_telefono text) returns text
language sql as $$
  select pg_temp.como(p_rol, p_ctx, format('select public.confirmar_telefono_cliente(%L::uuid, %L)::text',
                                           '00000000-0000-0000-0000-00000000' || p_ficha, p_telefono))
$$;

create function pg_temp.marca(p_ficha text) returns boolean language sql as $$
  select telefono_confiable from public.end_customers
   where id = ('00000000-0000-0000-0000-00000000' || p_ficha)::uuid
$$;

\set a '00000000-0000-0000-0000-0000000125a1'
\set b '00000000-0000-0000-0000-0000000125b1'

insert into public.tenants (id, name, slug) values
  (:'a', 'A', 'conf-tel-a'),
  (:'b', 'B', 'conf-tel-b');
-- como dueño y sin marcarlo: quedan sin comprobar
insert into public.end_customers (id, tenant_id, phone, name) values
  ('00000000-0000-0000-0000-00000000c001', :'a', '+5491100125001', 'Ficha de A'),
  ('00000000-0000-0000-0000-00000000c002', :'b', '+5491100125001', 'Ficha de B'),
  ('00000000-0000-0000-0000-00000000c003', :'a', '+5491100125003', 'Para anonimizar');

select has_function('public', 'confirmar_telefono_cliente', array['uuid', 'text'], 'la función existe');
select is(pg_temp.marca('c001'), false, 'parte sin comprobar');

-- ---------------------------------------------------------------------------
-- Quién la puede ejecutar
-- ---------------------------------------------------------------------------
select is(pg_temp.confirmar(r.rol, :'a', 'c001', '+5491100125001'), 'err 42501', r.rol || ' no la ejecuta')
  from unnest(array['anon', 'authenticated', 'service_role', 'platform_admin', 'platform_admin_readonly',
                    'bot_service', 'web_reservas']) as r(rol);
select is(pg_temp.marca('c001'), false, 'y la ficha sigue sin comprobar');
select is(has_function_privilege('dashboard_service', 'public.confirmar_telefono_cliente(uuid, text)', 'execute'), true,
  'dashboard_service sí');
select is(pg_temp.como('dashboard_service', :'a', $$update public.end_customers set telefono_confiable = true
  where id = '00000000-0000-0000-0000-00000000c001' returning 'ok'$$), 'err 42501',
  'el panel sigue sin poder escribir la columna');

-- ---------------------------------------------------------------------------
-- Aislamiento y número visto
-- ---------------------------------------------------------------------------
select is(pg_temp.confirmar('dashboard_service', '', 'c001', '+5491100125001'), 'err 42501', 'sin negocio en el contexto falla');
select is(pg_temp.confirmar('dashboard_service', :'b', 'c001', '+5491100125001'), 'false', 'B no marca una ficha de A');
select is(pg_temp.confirmar('dashboard_service', :'a', 'c002', '+5491100125001'), 'false', 'A no marca una ficha de B');
select is(pg_temp.marca('c001'), false, 'la de A sigue igual');
select is(pg_temp.marca('c002'), false, 'la de B sigue igual');
select is(pg_temp.confirmar('dashboard_service', :'a', 'c001', '+5491100125999'), 'false',
  'un número distinto del de la ficha no la marca');
select is(pg_temp.marca('c001'), false, 'sigue sin comprobar');
select is(pg_temp.confirmar('dashboard_service', :'a', 'c001', '+5491100125001'), 'true', 'con el número de la ficha la marca');
select is(pg_temp.marca('c001'), true, 'quedó comprobada');
select is(pg_temp.marca('c002'), false, 'la ficha de B con el mismo número no cambia');
select is(pg_temp.confirmar('dashboard_service', :'a', 'c001', '+5491100125001'), 'false', 'repetirlo no marca de nuevo');

update public.end_customers set deleted_at = now(), phone = null, name = null
 where id = '00000000-0000-0000-0000-00000000c003';
select is(pg_temp.confirmar('dashboard_service', :'a', 'c003', '+5491100125003'), 'false', 'una ficha anonimizada no se marca');

-- ---------------------------------------------------------------------------
-- Cambiar el número después
-- ---------------------------------------------------------------------------
select is(pg_temp.como('web_reservas', :'a', $$update public.end_customers set phone = '+5491100125001'
  where id = '00000000-0000-0000-0000-00000000c001' returning 'ok'$$), 'ok', 'la web reescribe el mismo número');
select is(pg_temp.marca('c001'), true, 'el mismo número conserva la marca');
select is(pg_temp.como('web_reservas', :'a', $$update public.end_customers set phone = '+5491100125777'
  where id = '00000000-0000-0000-0000-00000000c001' returning 'ok'$$), 'ok', 'la web escribe un número nuevo');
select is(pg_temp.marca('c001'), false, 'el número nuevo no hereda la marca');

select * from finish();
rollback;
