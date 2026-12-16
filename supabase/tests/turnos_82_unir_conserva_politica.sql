-- unir_end_customers_core y la aceptación de la política de privacidad: si solo la ficha absorbida aceptó, la principal
-- toma su versión y su fecha juntas; si la principal ya aceptó conserva la suya; si ninguna aceptó quedan nulas. La
-- ficha de otro negocio no se toca y la anonimización de la absorbida sigue borrando sus códigos de la web. Se prueba
-- con el contexto de tenant de la transacción, llamando a la función interna (ver turnos_74_unir_end_customers.sql).
begin;
select plan(13);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['bot_service', 'dashboard_service'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
  delete from vault.secrets where name = 'channel_user_hmac_key';
  perform vault.create_secret('clave-de-prueba-hmac', 'channel_user_hmac_key');
end
$$;

-- Corre una sentencia con un rol real y el contexto de tenant y de actor; devuelve el resultado como texto o
-- 'err <sqlstate>'. Un error deshace lo que la sentencia hubiera escrito (subtransacción).
create function pg_temp.como(p_rol text, p_tenant uuid, p_sql text) returns text
language plpgsql as $$
declare
  v_res text;
begin
  perform set_config('app.current_tenant_id', coalesce(p_tenant::text, ''), true);
  perform set_config('app.current_actor_id', '00000000-0000-0000-0000-0000000074f1', true);
  if p_rol is not null then
    execute format('set role %I', p_rol);
  end if;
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

create function pg_temp.unir(p_tenant uuid, p_principal uuid, p_absorbida uuid) returns text
language sql as $$
  select pg_temp.como(null, p_tenant,
    format('select public.unir_end_customers_core(%L, %L, ''staff'', %L)::text', p_principal, p_absorbida,
           '00000000-0000-0000-0000-0000000074f1'::uuid))
$$;

-- Corre una sentencia con un rol real y el contexto de tenant y de actor; devuelve el resultado como texto o
-- 'err <sqlstate>'. Un error deshace lo que la sentencia hubiera escrito (subtransacción).
create function pg_temp.como(p_rol text, p_tenant uuid, p_sql text) returns text
language plpgsql as $$
declare
  v_res text;
begin
  perform set_config('app.current_tenant_id', coalesce(p_tenant::text, ''), true);
  perform set_config('app.current_actor_id', '00000000-0000-0000-0000-0000000074f1', true);
  if p_rol is not null then
    execute format('set role %I', p_rol);
  end if;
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

create function pg_temp.unir(p_tenant uuid, p_principal uuid, p_absorbida uuid) returns text
language sql as $$
  select pg_temp.como(null, p_tenant,
    format('select public.unir_end_customers_core(%L, %L, ''staff'', %L)::text', p_principal, p_absorbida,
           '00000000-0000-0000-0000-0000000074f1'::uuid))
$$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000075a1', 'A', 'unir-politica-a'),
  ('00000000-0000-0000-0000-0000000075a2', 'B', 'unir-politica-b');

-- 01 principal sin aceptación y 02 absorbida con v2 (traspaso); 03 con v1 y 04 con v2 (conserva la suya); 05 y 06 sin
-- aceptación (quedan nulas); 07 con v3 y 08 sin aceptación (la principal conserva); 20 es de otro negocio.
insert into public.end_customers (id, tenant_id, phone, name, politica_version, politica_aceptada_at) values
  ('00000000-0000-0000-0000-000000007501', '00000000-0000-0000-0000-0000000075a1', '+5491100075001', 'Uno', null, null),
  ('00000000-0000-0000-0000-000000007502', '00000000-0000-0000-0000-0000000075a1', '+5491100075002', 'Dos', 'v2', '2031-02-02 10:00+00'),
  ('00000000-0000-0000-0000-000000007503', '00000000-0000-0000-0000-0000000075a1', '+5491100075003', 'Tres', 'v1', '2031-01-01 09:00+00'),
  ('00000000-0000-0000-0000-000000007504', '00000000-0000-0000-0000-0000000075a1', '+5491100075004', 'Cuatro', 'v2', '2031-02-02 10:00+00'),
  ('00000000-0000-0000-0000-000000007505', '00000000-0000-0000-0000-0000000075a1', '+5491100075005', 'Cinco', null, null),
  ('00000000-0000-0000-0000-000000007506', '00000000-0000-0000-0000-0000000075a1', '+5491100075006', 'Seis', null, null),
  ('00000000-0000-0000-0000-000000007507', '00000000-0000-0000-0000-0000000075a1', '+5491100075007', 'Siete', 'v3', '2031-03-03 11:00+00'),
  ('00000000-0000-0000-0000-000000007508', '00000000-0000-0000-0000-0000000075a1', '+5491100075008', 'Ocho', null, null),
  ('00000000-0000-0000-0000-000000007520', '00000000-0000-0000-0000-0000000075a2', '+5491100075020', 'Otro negocio', 'v9', '2031-09-09 12:00+00');
insert into public.codigos_web (tenant_id, end_customer_id, email_hash, codigo_hash, expira_at) values
  ('00000000-0000-0000-0000-0000000075a1', '00000000-0000-0000-0000-000000007501', repeat('1', 64), repeat('2', 64), now() + interval '5 minutes'),
  ('00000000-0000-0000-0000-0000000075a1', '00000000-0000-0000-0000-000000007502', repeat('3', 64), repeat('4', 64), now() + interval '5 minutes');

select is(pg_temp.unir('00000000-0000-0000-0000-0000000075a1', '00000000-0000-0000-0000-000000007501', '00000000-0000-0000-0000-000000007502') like '{%', true, 'unión: solo la absorbida había aceptado');  -- 1
select is((select politica_version || '|' || politica_aceptada_at::text from public.end_customers where id = '00000000-0000-0000-0000-000000007501'),  -- 2
  'v2|' || '2031-02-02 10:00+00'::timestamptz::text, 'la principal toma la versión y la fecha de la absorbida juntas');
select is((select politica_version is null and politica_aceptada_at is null and deleted_at is not null  -- 3
             from public.end_customers where id = '00000000-0000-0000-0000-000000007502'), true,
  'la absorbida queda anonimizada y sin aceptación');
select is((select count(*)::int from public.codigos_web where end_customer_id = '00000000-0000-0000-0000-000000007502'), 0,  -- 4
  'anonimizar la absorbida borra sus códigos de la web');
select is((select count(*)::int from public.codigos_web where end_customer_id = '00000000-0000-0000-0000-000000007501'), 1,  -- 5
  'los códigos de la principal quedan');

select is(pg_temp.unir('00000000-0000-0000-0000-0000000075a1', '00000000-0000-0000-0000-000000007503', '00000000-0000-0000-0000-000000007504') like '{%', true, 'unión: las dos aceptaron');  -- 6
select is((select politica_version || '|' || politica_aceptada_at::text from public.end_customers where id = '00000000-0000-0000-0000-000000007503'),  -- 7
  'v1|' || '2031-01-01 09:00+00'::timestamptz::text, 'la principal conserva su versión y su fecha, sin mezclar');

select is(pg_temp.unir('00000000-0000-0000-0000-0000000075a1', '00000000-0000-0000-0000-000000007505', '00000000-0000-0000-0000-000000007506') like '{%', true, 'unión: ninguna aceptó');  -- 8
select is((select politica_version is null and politica_aceptada_at is null from public.end_customers where id = '00000000-0000-0000-0000-000000007505'),  -- 9
  true, 'sin aceptación en ninguna, quedan nulas');

select is(pg_temp.unir('00000000-0000-0000-0000-0000000075a1', '00000000-0000-0000-0000-000000007507', '00000000-0000-0000-0000-000000007508') like '{%', true, 'unión: solo la principal había aceptado');  -- 10
select is((select politica_version || '|' || politica_aceptada_at::text from public.end_customers where id = '00000000-0000-0000-0000-000000007507'),  -- 11
  'v3|' || '2031-03-03 11:00+00'::timestamptz::text, 'la principal conserva su aceptación');

select is((select politica_version || '|' || politica_aceptada_at::text from public.end_customers where id = '00000000-0000-0000-0000-000000007520'),  -- 12
  'v9|' || '2031-09-09 12:00+00'::timestamptz::text, 'la ficha de otro negocio no se toca');
select is((select count(*)::int from pg_proc p join pg_namespace n on n.oid = p.pronamespace  -- 13
            where n.nspname = 'public' and p.proname in ('unir_end_customers', 'unir_end_customers_core')
              and (has_function_privilege('bot_service', p.oid, 'execute')
                   or has_function_privilege('authenticated', p.oid, 'execute')
                   or (p.proname = 'unir_end_customers_core' and has_function_privilege('dashboard_service', p.oid, 'execute'))
                   or (p.proname = 'unir_end_customers' and not has_function_privilege('dashboard_service', p.oid, 'execute')))), 0,
  'los permisos de ejecución no cambiaron');

select * from finish();
rollback;
