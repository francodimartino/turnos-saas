-- Intentos fallidos de canje de códigos de la web (fallos_codigo_web): forma de la tabla (solo hashes), bordes de los
-- checks, lo que el rol web_reservas puede y no puede hacer con ella, el aislamiento entre negocios con el rol real,
-- la poda a la hora y el borrado al purgar un negocio. Los privilegios exactos de todas las tablas de la web están
-- además en turnos_78 y el aislamiento general en turnos_79.
begin;
select plan(27);

do $$
begin
  execute 'grant web_reservas to current_user with inherit false, set true';
end
$$;

-- Ejecuta p_sql (un solo texto) como web_reservas con el tenant p_tenant (puede ser null). Devuelve el texto o
-- 'err <sqlstate>'.
create function pg_temp.como_web(p_tenant text, p_sql text) returns text
language plpgsql as $$
declare
  v_res text;
begin
  perform set_config('app.current_tenant_id', coalesce(p_tenant, ''), true);
  execute format('set role %I', 'web_reservas');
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

insert into public.tenants (id, name, slug, status, deactivated_at) values
  ('00000000-0000-0000-0000-0000000083a1', 'A', 'fallos-a', 'active', null),
  ('00000000-0000-0000-0000-0000000083b1', 'B', 'fallos-b', 'active', null),
  ('00000000-0000-0000-0000-0000000083c1', 'C', 'fallos-c', 'purging', now() - interval '100 days');

-- Forma de la tabla
select is(
  (select string_agg(attname::text, ',' order by attname) from pg_attribute
    where attrelid = 'public.fallos_codigo_web'::regclass and attnum > 0 and not attisdropped),
  'created_at,email_hash,id,ip_hash,tenant_id', 'fallos_codigo_web tiene exactamente estas columnas');  -- 1
select ok((select relrowsecurity from pg_class where oid = 'public.fallos_codigo_web'::regclass),
  'fallos_codigo_web tiene RLS activada');  -- 2
select is((select count(*) from pg_policies where schemaname = 'public' and tablename = 'fallos_codigo_web'
             and policyname = 'tenant_isolation'), 1::bigint, 'y la policy tenant_isolation');  -- 3

-- Bordes de los checks (el hash tiene 64 hexadecimales en minúscula)
select throws_ok(
  $$insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash)
    values ('00000000-0000-0000-0000-0000000083a1', repeat('a', 63), repeat('b', 64))$$,
  '23514', null, 'el hash del email de 63 caracteres se rechaza');  -- 4
select throws_ok(
  $$insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash)
    values ('00000000-0000-0000-0000-0000000083a1', repeat('a', 65), repeat('b', 64))$$,
  '23514', null, 'el de 65 también');  -- 5
select throws_ok(
  $$insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash)
    values ('00000000-0000-0000-0000-0000000083a1', repeat('a', 64), repeat('B', 64))$$,
  '23514', null, 'el hash de la IP en mayúsculas se rechaza (no es un hash)');  -- 6
select throws_ok(
  $$insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash)
    values ('00000000-0000-0000-0000-0000000083a1', 'ana@ejemplo.test', repeat('b', 64))$$,
  '23514', null, 'un email en claro se rechaza');  -- 7
select throws_ok(
  $$insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash)
    values ('00000000-0000-0000-0000-0000000083a1', repeat('a', 64), '203.0.113.10')$$,
  '23514', null, 'una IP en claro se rechaza');  -- 8
select throws_ok(
  $$insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash)
    values ('00000000-0000-0000-0000-0000000083a1', repeat('a', 64), null)$$,
  '23502', null, 'la IP es obligatoria');  -- 9
select throws_ok(
  $$insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash)
    values (gen_random_uuid(), repeat('a', 64), repeat('b', 64))$$,
  '23503', null, 'el negocio tiene que existir');  -- 10

-- Lo que hace el rol de la web
select is(pg_temp.como_web('00000000-0000-0000-0000-0000000083a1',
  $q$with i as (insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash)
       values ('00000000-0000-0000-0000-0000000083a1', repeat('a', 64), repeat('b', 64)) returning created_at)
     select (created_at > now() - interval '1 minute')::text from i$q$),
  'true', 'web_reservas registra un fallo de su negocio y la base pone la fecha');  -- 11
select is(pg_temp.como_web('00000000-0000-0000-0000-0000000083a1',
  $q$insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash)
     values ('00000000-0000-0000-0000-0000000083b1', repeat('a', 64), repeat('b', 64))$q$),
  'err 42501', 'web_reservas no registra un fallo en otro negocio (RLS)');  -- 12
select is(pg_temp.como_web(null,
  $q$insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash)
     values ('00000000-0000-0000-0000-0000000083a1', repeat('a', 64), repeat('b', 64))$q$),
  'err 42501', 'web_reservas no registra un fallo sin contexto de negocio');  -- 13
select is(pg_temp.como_web('00000000-0000-0000-0000-0000000083a1',
  $q$update public.fallos_codigo_web set ip_hash = repeat('c', 64)$q$), 'err 42501', 'web_reservas no actualiza fallos');  -- 14
select is(pg_temp.como_web('00000000-0000-0000-0000-0000000083a1', $q$delete from public.fallos_codigo_web$q$),
  'err 42501', 'web_reservas no borra fallos');  -- 15
select is(pg_temp.como_web('00000000-0000-0000-0000-0000000083a1',
  $q$insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash, created_at)
     values ('00000000-0000-0000-0000-0000000083a1', repeat('a', 64), repeat('b', 64), now() - interval '5 days')$q$),
  'err 42501', 'web_reservas no escribe la fecha del fallo');  -- 16
select ok(not has_table_privilege('web_reservas', 'public.fallos_codigo_web', 'UPDATE,DELETE,TRUNCATE')
          and not has_table_privilege('bot_service', 'public.fallos_codigo_web', 'SELECT')
          and not has_table_privilege('dashboard_service', 'public.fallos_codigo_web', 'SELECT')
          and not has_table_privilege('platform_admin_readonly', 'public.fallos_codigo_web', 'SELECT'),
  'ningún otro rol de aplicación ve la tabla y la web no cambia ni borra');  -- 17

-- Aislamiento: cada negocio ve solo lo suyo
insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash) values
  ('00000000-0000-0000-0000-0000000083b1', repeat('d', 64), repeat('e', 64));
select is(pg_temp.como_web('00000000-0000-0000-0000-0000000083a1', $q$select count(*)::text from public.fallos_codigo_web$q$),
  '1', 'web_reservas con el contexto de A ve solo el fallo de A');  -- 18
select is(pg_temp.como_web('00000000-0000-0000-0000-0000000083b1', $q$select count(*)::text from public.fallos_codigo_web$q$),
  '1', 'con el contexto de B ve solo el de B');  -- 19
select is(pg_temp.como_web(null, $q$select count(*)::text from public.fallos_codigo_web$q$),
  '0', 'sin contexto no ve ninguno');  -- 20

-- Poda: cada fila nueva borra las de su negocio con más de una hora (y no las de otro negocio)
insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash, created_at) values
  ('00000000-0000-0000-0000-0000000083a1', repeat('1', 64), repeat('2', 64), now() - interval '61 minutes'),
  ('00000000-0000-0000-0000-0000000083a1', repeat('1', 64), repeat('3', 64), now() - interval '59 minutes'),
  ('00000000-0000-0000-0000-0000000083b1', repeat('1', 64), repeat('2', 64), now() - interval '61 minutes');
select is((select count(*) from public.fallos_codigo_web
            where tenant_id = '00000000-0000-0000-0000-0000000083a1' and ip_hash = repeat('2', 64)), 0::bigint,
  'al insertar un fallo de A se borra el de A con 61 minutos');  -- 21
select is((select count(*) from public.fallos_codigo_web
            where tenant_id = '00000000-0000-0000-0000-0000000083a1' and ip_hash = repeat('3', 64)), 1::bigint,
  'el de 59 minutos queda');  -- 22
select is((select count(*) from public.fallos_codigo_web
            where tenant_id = '00000000-0000-0000-0000-0000000083b1' and ip_hash = repeat('2', 64)), 1::bigint,
  'y el viejo de B no se toca desde A');  -- 23

-- Purga del negocio: al pasar a 'purged' no queda ningún fallo del negocio y los de otros quedan
insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash) values
  ('00000000-0000-0000-0000-0000000083c1', repeat('4', 64), repeat('5', 64)),
  ('00000000-0000-0000-0000-0000000083c1', repeat('6', 64), repeat('7', 64));
select is((select count(*) from public.fallos_codigo_web where tenant_id = '00000000-0000-0000-0000-0000000083c1'),
  2::bigint, 'antes de purgar C tiene dos fallos');  -- 24
update public.tenants set status = 'purged' where id = '00000000-0000-0000-0000-0000000083c1';
select is((select count(*) from public.fallos_codigo_web where tenant_id = '00000000-0000-0000-0000-0000000083c1'),
  0::bigint, 'al purgar el negocio no queda ningún fallo');  -- 25
select is((select count(*) from public.fallos_codigo_web where tenant_id in
            ('00000000-0000-0000-0000-0000000083a1', '00000000-0000-0000-0000-0000000083b1')), 4::bigint,
  'la purga de un negocio no toca los fallos de otros');  -- 26

-- Las funciones de poda y de purga no las ejecuta nadie
select ok(not has_function_privilege('web_reservas', 'public.podar_fallos_codigo_web_del_tenant()', 'EXECUTE')
          and not has_function_privilege('web_reservas', 'public.borrar_fallos_codigo_web_de_tenant_purgado()', 'EXECUTE')
          and not has_function_privilege('bot_service', 'public.podar_fallos_codigo_web_del_tenant()', 'EXECUTE')
          and not has_function_privilege('dashboard_service', 'public.borrar_fallos_codigo_web_de_tenant_purgado()', 'EXECUTE'),
  'ningún rol de aplicación ejecuta la poda ni el borrado');  -- 27

select * from finish();
rollback;
