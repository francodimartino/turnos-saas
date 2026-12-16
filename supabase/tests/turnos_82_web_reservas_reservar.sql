-- La web de reservas reserva: EXECUTE de release_expired_pending_overlaps y la tabla reservas_web_ip.
-- Con los roles reales: los privilegios exactos de la tabla (SELECT y un INSERT por columna), los checks, la RLS por
-- negocio, la poda de lo que tiene más de una hora y el borrado al purgar un negocio. La lista exacta de privilegios del
-- rol está en turnos_78 y el camino completo (la reserva con una conexión real del rol) en
-- apps/web-backend/web_backend/tests/test_integracion_reservas.py.
begin;
select plan(24);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['web_reservas', 'enviador'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

-- Ejecuta p_sql como p_rol con el tenant p_ctx ('' = sin contexto). Un select de un valor devuelve ese valor como
-- texto ('<null>' si es nulo); cualquier otra sentencia devuelve 'ok <filas>'. Un error devuelve 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_ctx text, p_sql text) returns text
language plpgsql as $$
declare
  v text;
  v_filas bigint;
begin
  execute format('set role %I', p_rol);
  perform set_config('app.current_tenant_id', coalesce(p_ctx, ''), true);
  begin
    if lower(left(ltrim(p_sql), 6)) = 'select' and position('release_expired' in p_sql) = 0 then
      execute p_sql into v;
      reset role;
      return coalesce(v, '<null>');
    end if;
    execute p_sql;
    get diagnostics v_filas = row_count;
    reset role;
    return 'ok ' || v_filas;
  exception when others then
    reset role;
    return 'err ' || sqlstate;
  end;
end
$$;

insert into public.tenants (id, name, slug, status, deactivated_at) values
  ('00000000-0000-0000-0000-0000000082a1', 'A', 'reservar-a', 'active', null),
  ('00000000-0000-0000-0000-0000000082b1', 'B', 'reservar-b', 'active', null),
  ('00000000-0000-0000-0000-0000000082c1', 'C', 'reservar-c', 'purging', now() - interval '100 days');
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000000082d1', '00000000-0000-0000-0000-0000000082a1', 'Ana'),
  ('00000000-0000-0000-0000-0000000082d2', '00000000-0000-0000-0000-0000000082b1', 'Beto');

-- Filas del negocio B y del negocio C (a purgar) puestas por el dueño de las tablas.
insert into public.reservas_web_ip (tenant_id, ip_hash) values
  ('00000000-0000-0000-0000-0000000082b1', repeat('b', 64)),
  ('00000000-0000-0000-0000-0000000082c1', repeat('c', 64));

-- ---------------------------------------------------------------------------
-- Privilegios y checks de la tabla
-- ---------------------------------------------------------------------------
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000082a1',
  $q$insert into public.reservas_web_ip (tenant_id, ip_hash)
     values ('00000000-0000-0000-0000-0000000082a1', repeat('a', 64))$q$), 'ok 1',
  'web_reservas registra una reserva de una IP en su negocio');  -- 1
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000082a1',
  $q$insert into public.reservas_web_ip (tenant_id, ip_hash)
     values ('00000000-0000-0000-0000-0000000082a1', '203.0.113.10')$q$), 'err 23514',
  'la IP en claro no entra: el hash tiene que ser hexadecimal de 64 caracteres');  -- 2
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000082a1',
  $q$insert into public.reservas_web_ip (tenant_id, ip_hash, created_at)
     values ('00000000-0000-0000-0000-0000000082a1', repeat('a', 64), now())$q$), 'err 42501',
  'web_reservas no escribe created_at');  -- 3
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000082a1',
  $q$insert into public.reservas_web_ip (id, tenant_id, ip_hash)
     values (gen_random_uuid(), '00000000-0000-0000-0000-0000000082a1', repeat('a', 64))$q$), 'err 42501',
  'web_reservas no escribe id');  -- 4
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000082a1',
  $q$update public.reservas_web_ip set ip_hash = repeat('d', 64)$q$), 'err 42501',
  'web_reservas no actualiza reservas_web_ip');  -- 5
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000082a1',
  $q$delete from public.reservas_web_ip$q$), 'err 42501', 'web_reservas no borra reservas_web_ip');  -- 6
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-0000000082a1',
  $q$select count(*) from public.reservas_web_ip$q$), 'err 42501', 'el enviador no lee reservas_web_ip');  -- 7
select is((select count(*) from pg_attribute a
            where a.attrelid = 'public.reservas_web_ip'::regclass and a.attnum > 0 and not a.attisdropped
              and has_column_privilege('web_reservas', a.attrelid, a.attnum, 'INSERT')),
  2::bigint, 'web_reservas inserta solo dos columnas de reservas_web_ip');  -- 8
select is_empty(
  $$select r from unnest(array['anon', 'authenticated', 'service_role']) r
     where has_table_privilege(r, 'public.reservas_web_ip', 'select, insert, update, delete')$$,
  'los roles de Supabase no tienen ningún privilegio sobre reservas_web_ip');  -- 9

-- ---------------------------------------------------------------------------
-- RLS por negocio
-- ---------------------------------------------------------------------------
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000082a1',
  $q$select count(*) from public.reservas_web_ip$q$), '1', 'con el contexto de A, web_reservas solo ve las filas de A');  -- 10
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000082a1',
  $q$select count(*) from public.reservas_web_ip where tenant_id = '00000000-0000-0000-0000-0000000082b1'$q$), '0',
  'con el contexto de A, web_reservas no ve las de B aunque las pida');  -- 11
select is(pg_temp.como('web_reservas', '',
  $q$select count(*) from public.reservas_web_ip$q$), '0', 'sin contexto de negocio no ve ninguna fila');  -- 12
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000082a1',
  $q$insert into public.reservas_web_ip (tenant_id, ip_hash)
     values ('00000000-0000-0000-0000-0000000082b1', repeat('a', 64))$q$), 'err 42501',
  'con el contexto de A, web_reservas no escribe filas de B');  -- 13
select is(pg_temp.como('web_reservas', '',
  $q$insert into public.reservas_web_ip (tenant_id, ip_hash)
     values ('00000000-0000-0000-0000-0000000082a1', repeat('a', 64))$q$), 'err 42501',
  'sin contexto de negocio no escribe');  -- 14

-- ---------------------------------------------------------------------------
-- Poda: cada fila nueva borra las de su negocio con más de una hora (y no toca las de otros)
-- ---------------------------------------------------------------------------
-- Una fila nueva borra las viejas que ya existían, no a sí misma: las viejas se insertan una por sentencia y al final.
insert into public.reservas_web_ip (tenant_id, ip_hash, created_at) values
  ('00000000-0000-0000-0000-0000000082a1', repeat('f', 64), now() - interval '30 minutes');
insert into public.reservas_web_ip (tenant_id, ip_hash, created_at) values
  ('00000000-0000-0000-0000-0000000082a1', repeat('e', 64), now() - interval '2 hours');
insert into public.reservas_web_ip (tenant_id, ip_hash, created_at) values
  ('00000000-0000-0000-0000-0000000082b1', repeat('e', 64), now() - interval '2 hours');
select is((select count(*) from public.reservas_web_ip where tenant_id = '00000000-0000-0000-0000-0000000082a1'),
  3::bigint, 'antes de reservar hay una fila vieja, una reciente y la de recién');  -- 15
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000082a1',
  $q$insert into public.reservas_web_ip (tenant_id, ip_hash)
     values ('00000000-0000-0000-0000-0000000082a1', repeat('a', 64))$q$), 'ok 1', 'una reserva más');  -- 16
select is((select count(*) from public.reservas_web_ip
            where tenant_id = '00000000-0000-0000-0000-0000000082a1' and created_at < now() - interval '1 hour'),
  0::bigint, 'la fila de más de una hora de A se borró');  -- 17
select is((select count(*) from public.reservas_web_ip where tenant_id = '00000000-0000-0000-0000-0000000082a1'),
  3::bigint, 'las de la última hora de A siguen');  -- 18
select is((select count(*) from public.reservas_web_ip
            where tenant_id = '00000000-0000-0000-0000-0000000082b1' and created_at < now() - interval '1 hour'),
  1::bigint, 'la poda de A no toca las filas de B');  -- 19

-- ---------------------------------------------------------------------------
-- Purga de un negocio
-- ---------------------------------------------------------------------------
update public.tenants set status = 'purged' where id = '00000000-0000-0000-0000-0000000082c1';
select is((select count(*) from public.reservas_web_ip where tenant_id = '00000000-0000-0000-0000-0000000082c1'),
  0::bigint, 'al purgar el negocio no queda ninguna fila de IP');  -- 20
select is((select count(*) from public.reservas_web_ip where tenant_id = '00000000-0000-0000-0000-0000000082b1'),
  2::bigint, 'la purga de un negocio no toca las filas de otros');  -- 21

-- ---------------------------------------------------------------------------
-- release_expired_pending_overlaps
-- ---------------------------------------------------------------------------
select ok(has_function_privilege('web_reservas', 'public.release_expired_pending_overlaps(uuid, tstzrange)', 'execute'),
  'web_reservas ejecuta release_expired_pending_overlaps');  -- 22
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000082a1',
  $q$select * from public.release_expired_pending_overlaps('00000000-0000-0000-0000-0000000082d1',
     tstzrange(now(), now() + interval '1 hour'))$q$), 'ok 0',
  'con el contexto de su negocio y un profesional propio la función corre y no libera nada');  -- 23
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000082a1',
  $q$select * from public.release_expired_pending_overlaps('00000000-0000-0000-0000-0000000082d2',
     tstzrange(now(), now() + interval '1 hour'))$q$), 'err 42501',
  'con el contexto de A no libera turnos de un profesional de B');  -- 24

select * from finish();
rollback;
