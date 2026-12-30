-- Enlace privado por turno (enlaces_turno), confirmación de asistencia (confirmaciones_turno) y código corto del turno
-- (bookings.codigo): grants por columna y rol, aislamiento entre negocios (también con FK cruzada), vencimiento,
-- movimiento y cancelación, unir, anonimizar, borrado reaplicado, purga y poda a los 30 días.
begin;
select plan(70);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['web_reservas', 'dashboard_service', 'bot_service', 'enviador', 'scheduler_job',
                               'purge_job', 'platform_admin', 'platform_admin_readonly'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

-- Ejecuta p_sql como p_rol (null = dueño) con el negocio p_ctx ('' = sin contexto). Un select de un valor devuelve ese
-- valor como texto ('<null>' si es nulo); cualquier otra sentencia devuelve 'ok <filas>'; un error, 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_ctx text, p_sql text) returns text
language plpgsql as $$
declare
  v text;
  v_filas bigint;
begin
  perform set_config('app.current_tenant_id', coalesce(p_ctx, ''), true);
  if p_rol is not null then
    execute format('set role %I', p_rol);
  end if;
  begin
    if lower(left(ltrim(p_sql), 6)) = 'select' then
      execute p_sql into v;
      v := coalesce(v, '<null>');
    else
      execute p_sql;
      get diagnostics v_filas = row_count;
      v := 'ok ' || v_filas;
    end if;
  exception when others then
    v := 'err ' || sqlstate;
  end;
  reset role;
  perform set_config('app.current_tenant_id', '', true);
  return v;
end
$$;

-- Ids: ...121<tipo><n>. Negocio A = a01, B = a02.
create function pg_temp.id(p text) returns uuid language sql immutable as $$
  select ('00000000-0000-0000-0000-000000121' || lpad(p, 3, '0'))::uuid
$$;
create function pg_temp.a() returns text language sql immutable as $$ select pg_temp.id('a01')::text $$;
create function pg_temp.b() returns text language sql immutable as $$ select pg_temp.id('a02')::text $$;
create function pg_temp.hash(p text) returns text language sql immutable as $$ select repeat(p, 64) $$;
-- las 15:00 de dentro de p_dias, en la zona de los negocios
create function pg_temp.inicio(p_dias int) returns timestamptz language sql stable as $$
  select ((now() at time zone 'America/Argentina/Buenos_Aires')::date + p_dias + time '15:00')
         at time zone 'America/Argentina/Buenos_Aires'
$$;
create function pg_temp.rango(p_dias int) returns tstzrange language sql stable as $$
  select tstzrange(pg_temp.inicio(p_dias), pg_temp.inicio(p_dias) + interval '30 minutes')
$$;
-- alta de un turno del negocio A (b01, c01) o B (b02, c02)
create function pg_temp.turno(p_id text, p_ficha text, p_dias int, p_estado text default 'confirmed') returns void
language sql as $$
  insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                               pending_expires_at)
  select pg_temp.id(p_id), ec.tenant_id, ec.id,
         pg_temp.id(case when ec.tenant_id = pg_temp.id('a01') then 'c01' else 'c02' end),
         pg_temp.id(case when ec.tenant_id = pg_temp.id('a01') then 'b01' else 'b02' end),
         pg_temp.rango(p_dias), p_estado, case when p_estado = 'pending' then now() + interval '1 hour' end
    from public.end_customers ec where ec.id = pg_temp.id(p_ficha)
$$;
-- sentencia del panel que crea un enlace que vence al empezar el turno
create function pg_temp.enlazar(p_turno text, p_hash text) returns text language sql stable as $$
  select format('insert into public.enlaces_turno (tenant_id, booking_id, token_hash, vence_at) '
                'values (%L, %L, %L, %L)', pg_temp.a(), pg_temp.id(p_turno), pg_temp.hash(p_hash),
                (select lower(time_range) from public.bookings where id = pg_temp.id(p_turno)))
$$;
create function pg_temp.confirmar(p_turno text) returns text language sql stable as $$
  select format('insert into public.confirmaciones_turno (booking_id) values (%L) on conflict (booking_id) do nothing',
                pg_temp.id(p_turno))
$$;

insert into public.tenants (id, name, slug) values
  (pg_temp.id('a01'), 'A', 'enlace-a'),
  (pg_temp.id('a02'), 'B', 'enlace-b');
insert into public.professionals (id, tenant_id, name) values
  (pg_temp.id('b01'), pg_temp.id('a01'), 'Pro A'),
  (pg_temp.id('b02'), pg_temp.id('a02'), 'Pro B');
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  (pg_temp.id('c01'), pg_temp.id('a01'), 'Corte A', 30, 100),
  (pg_temp.id('c02'), pg_temp.id('a02'), 'Corte B', 30, 100);
insert into public.end_customers (id, tenant_id, name) values
  (pg_temp.id('f01'), pg_temp.id('a01'), 'Ana'),
  (pg_temp.id('f02'), pg_temp.id('a02'), 'Beto'),
  (pg_temp.id('f03'), pg_temp.id('a01'), 'Caro'),
  (pg_temp.id('f04'), pg_temp.id('a01'), 'Dani');
select pg_temp.turno('d01', 'f01', 10);
select pg_temp.turno('d02', 'f02', 10);
select pg_temp.turno('d03', 'f03', 12);
select pg_temp.turno('d04', 'f04', 14, 'pending');

-- ---------------------------------------------------------------------------
-- 1. Catálogo: RLS con FORCE y grants exactos
-- ---------------------------------------------------------------------------
select is((select count(*)::int from pg_class
            where oid in ('public.enlaces_turno'::regclass, 'public.confirmaciones_turno'::regclass)
              and relrowsecurity and relforcerowsecurity), 2, 'las dos tablas tienen RLS con FORCE');  -- 1
select is_empty(
  $$select r, t, p
      from unnest(array['bot_service', 'enviador', 'scheduler_job', 'purge_job', 'platform_admin',
                        'platform_admin_readonly', 'anon', 'authenticated', 'service_role']) r
     cross join unnest(array['public.enlaces_turno', 'public.confirmaciones_turno']) t
     cross join unnest(array['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE']) p
     where has_table_privilege(r, t, p)
        or (p in ('SELECT', 'INSERT', 'UPDATE') and has_any_column_privilege(r, t, p))$$,
  'bot, enviador, jobs, plataforma y roles de Supabase no tienen ningún privilegio');  -- 2
select results_eq(
  $$select (r.rol || ' ' || c.relname || ' ' || p.priv || ' '
            || string_agg(a.attname::text, ',' order by a.attname::text)) collate "default"
      from unnest(array['web_reservas', 'dashboard_service']) r(rol)
     cross join pg_class c
     cross join unnest(array['SELECT', 'INSERT', 'UPDATE']) p(priv)
      join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
     where c.oid in ('public.enlaces_turno'::regclass, 'public.confirmaciones_turno'::regclass)
       and has_column_privilege(r.rol, c.oid, a.attnum, p.priv)
     group by r.rol, c.relname, p.priv
     order by 1$$,
  array[
    'dashboard_service confirmaciones_turno SELECT booking_id,confirmado_at,tenant_id',
    'dashboard_service enlaces_turno INSERT booking_id,tenant_id,token_hash,vence_at',
    'dashboard_service enlaces_turno SELECT booking_id,created_at,id,revocado_at,tenant_id,vence_at',
    'dashboard_service enlaces_turno UPDATE revocado_at',
    'web_reservas confirmaciones_turno INSERT booking_id,tenant_id',
    'web_reservas confirmaciones_turno SELECT booking_id,confirmado_at,tenant_id',
    'web_reservas enlaces_turno SELECT booking_id,created_at,id,revocado_at,tenant_id,token_hash,vence_at'
  ],
  'web y panel tienen exactamente estos privilegios por columna');  -- 3
select is_empty(
  $$select r, t, p
      from unnest(array['web_reservas', 'dashboard_service']) r
     cross join unnest(array['public.enlaces_turno', 'public.confirmaciones_turno']) t
     cross join unnest(array['DELETE', 'TRUNCATE']) p
     where has_table_privilege(r, t, p)$$,
  'ni la web ni el panel borran');  -- 4

-- ---------------------------------------------------------------------------
-- 2. Enlaces: alta, vencimiento, negados y aislamiento
-- ---------------------------------------------------------------------------
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.enlazar('d01', '1')), 'ok 1',
  'el panel crea un enlace que vence al empezar el turno');  -- 5
select is((select tenant_id from public.enlaces_turno where token_hash = pg_temp.hash('1')), pg_temp.id('a01'),
  'el negocio sale del turno');  -- 6
select is(pg_temp.como('dashboard_service', pg_temp.a(), format(
  'insert into public.enlaces_turno (tenant_id, booking_id, token_hash, vence_at) values (%L, %L, %L, %L)',
  pg_temp.a(), pg_temp.id('d01'), pg_temp.hash('2'), pg_temp.inicio(10) + interval '1 second')), 'err 23514',
  'no vence después del inicio del turno');  -- 7
select is(pg_temp.como('dashboard_service', pg_temp.a(), format(
  'insert into public.enlaces_turno (tenant_id, booking_id, token_hash, vence_at) values (%L, %L, %L, %L)',
  pg_temp.a(), pg_temp.id('d01'), pg_temp.hash('2'), now() - interval '1 minute')), 'err 23514',
  'no nace vencido');  -- 8
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.enlazar('d03', '1')), 'err 23505',
  'el hash del token es único');  -- 9
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.enlazar('d02', '3')), 'err 23503',
  'un negocio no crea un enlace para el turno de otro');  -- 10
select is(pg_temp.como(null, pg_temp.a(), format(
  'insert into public.enlaces_turno (tenant_id, booking_id, token_hash, vence_at) values (%L, %L, %L, %L)',
  pg_temp.b(), pg_temp.id('d01'), pg_temp.hash('3'), now() + interval '1 day')), 'ok 1',
  'el negocio pedido se ignora: lo fija el turno');  -- 11
select is((select tenant_id from public.enlaces_turno where token_hash = pg_temp.hash('3')), pg_temp.id('a01'),
  'sin FK cruzada');  -- 12
select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.enlazar('d01', '4')), 'err 42501',
  'la web no crea enlaces');  -- 13
select is(pg_temp.como('web_reservas', pg_temp.a(), 'update public.enlaces_turno set revocado_at = now()'), 'err 42501',
  'la web no los revoca');  -- 14
select is(pg_temp.como('dashboard_service', pg_temp.a(), 'select token_hash from public.enlaces_turno limit 1'),
  'err 42501', 'el panel no lee el hash');  -- 15
select is(pg_temp.como('bot_service', pg_temp.a(), 'select count(*) from public.enlaces_turno'), 'err 42501',
  'el bot no lee enlaces');  -- 16
select is(pg_temp.como('web_reservas', pg_temp.a(), format(
  'select count(*) from public.enlaces_turno where token_hash = %L', pg_temp.hash('1'))), '1',
  'la web lee el enlace por su hash');  -- 17
select is(pg_temp.como('web_reservas', pg_temp.b(), 'select count(*) from public.enlaces_turno'), '0',
  'otro negocio no lo ve');  -- 18
select is(pg_temp.como('web_reservas', '', 'select count(*) from public.enlaces_turno'), '0',
  'sin negocio en el contexto no se ve nada');  -- 19
select is(pg_temp.como('dashboard_service', pg_temp.b(), 'update public.enlaces_turno set revocado_at = now()'), 'ok 0',
  'otro negocio no lo revoca');  -- 20

-- ---------------------------------------------------------------------------
-- 3. Confirmación de asistencia
-- ---------------------------------------------------------------------------
select is(pg_temp.como('web_reservas', pg_temp.b(), pg_temp.confirmar('d01')), 'err 23503',
  'un negocio no confirma el turno de otro');  -- 21
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.confirmar('d01')), 'err 42501',
  'el panel no confirma por el cliente');  -- 22
select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.confirmar('d01')), 'ok 1', 'la web confirma');  -- 23
select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.confirmar('d01')), 'ok 0',
  'repetirlo no cambia nada');  -- 24
select is((select status from public.bookings where id = pg_temp.id('d01')), 'confirmed',
  'el estado del turno no cambia');  -- 25
select is(pg_temp.como('dashboard_service', pg_temp.a(), 'select count(*) from public.confirmaciones_turno'), '1',
  'el panel lee la confirmación');  -- 26
select is(pg_temp.como('dashboard_service', pg_temp.b(), 'select count(*) from public.confirmaciones_turno'), '0',
  'otro negocio no la ve');  -- 27
select is(pg_temp.como('web_reservas', pg_temp.a(), 'update public.confirmaciones_turno set confirmado_at = now()'),
  'err 42501', 'la web no modifica una confirmación');  -- 28

-- ---------------------------------------------------------------------------
-- 4. Mover y cancelar (cualquier canal: el bot no tiene permisos sobre las tablas nuevas)
-- ---------------------------------------------------------------------------
insert into public.enlaces_turno (booking_id, token_hash, vence_at)
  values (pg_temp.id('d01'), pg_temp.hash('5'), now() + interval '1 day');
select is(pg_temp.como('bot_service', pg_temp.a(), format(
  'update public.bookings set time_range = %L where id = %L', pg_temp.rango(8), pg_temp.id('d01'))), 'ok 1',
  'el bot adelanta el turno');  -- 29
select is((select count(*)::int from public.confirmaciones_turno where booking_id = pg_temp.id('d01')), 0,
  'mover el turno borra la confirmación');  -- 30
select is((select vence_at from public.enlaces_turno where token_hash = pg_temp.hash('1')), pg_temp.inicio(8),
  'el enlace que vencía al inicio sigue al turno');  -- 31
select is((select vence_at from public.enlaces_turno where token_hash = pg_temp.hash('5')),
  now() + interval '1 day', 'el que vencía antes queda igual');  -- 32
select is(pg_temp.como('web_reservas', pg_temp.a(), format(
  'update public.bookings set time_range = %L where id = %L', pg_temp.rango(20), pg_temp.id('d01'))), 'ok 1',
  'la web lo atrasa');  -- 33
select is((select vence_at from public.enlaces_turno where token_hash = pg_temp.hash('1')), pg_temp.inicio(20),
  'y el enlace lo acompaña');  -- 34
select is((select count(*)::int from public.enlaces_turno where booking_id = pg_temp.id('d01') and revocado_at is null), 3,
  'mover no revoca');  -- 35
select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.confirmar('d01')), 'ok 1', 'se vuelve a confirmar');  -- 36
select is(pg_temp.como('dashboard_service', pg_temp.a(), format(
  'update public.bookings set status = %L where id = %L', 'cancelled', pg_temp.id('d01'))), 'ok 1',
  'el panel cancela');  -- 37
select is((select count(*)::int from public.enlaces_turno where booking_id = pg_temp.id('d01') and revocado_at is null), 0,
  'cancelar revoca los enlaces');  -- 38
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.enlazar('d01', '6')), 'err 23514',
  'no hay enlace para un turno cancelado');  -- 39
select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.confirmar('d01')), 'err 23514',
  'ni se confirma');  -- 40
select is(pg_temp.como('dashboard_service', pg_temp.a(), 'update public.enlaces_turno set revocado_at = null'),
  'err 23514', 'una revocación no se deshace');  -- 41

-- ---------------------------------------------------------------------------
-- 5. Código corto
-- ---------------------------------------------------------------------------
select is_empty(
  $$select codigo from public.bookings where codigo !~ '^[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{4}$'$$,
  'todos los turnos tienen un código del alfabeto');  -- 42
select is(pg_temp.como('web_reservas', pg_temp.a(), format(
  'update public.bookings set codigo = %L where id = %L', 'ZZZZ', pg_temp.id('d03'))), 'err 23514',
  'el código no se cambia');  -- 43
-- con la misma semilla el primer sorteo del segundo turno choca con el del primero
select setseed(0.25);
select pg_temp.turno('e11', 'f03', 30);
select setseed(0.25);
select pg_temp.turno('e12', 'f03', 31);
select isnt((select codigo from public.bookings where id = pg_temp.id('e12')),
            (select codigo from public.bookings where id = pg_temp.id('e11')),
  'si el código sorteado está tomado se genera otro');  -- 44
select setseed(0.25);
select pg_temp.turno('e13', 'f02', 30);
select is((select codigo from public.bookings where id = pg_temp.id('e13')),
          (select codigo from public.bookings where id = pg_temp.id('e11')),
  'otro negocio puede tener el mismo código');  -- 45
select setseed(0.5);
select pg_temp.turno('e14', 'f03', -40);
select setseed(0.5);
select pg_temp.turno('e15', 'f03', 32);
select is((select codigo from public.bookings where id = pg_temp.id('e15')),
          (select codigo from public.bookings where id = pg_temp.id('e14')),
  'el código de un turno terminado se puede repetir');  -- 46
update public.bookings set time_range = pg_temp.rango(33) where id = pg_temp.id('e14');
select isnt((select codigo from public.bookings where id = pg_temp.id('e14')),
            (select codigo from public.bookings where id = pg_temp.id('e15')),
  'un turno terminado que vuelve al futuro con el código tomado recibe otro');  -- 47
select is_empty(
  $$select tenant_id, codigo from public.bookings where upper(time_range) > now()
     group by tenant_id, codigo having count(*) > 1$$,
  'no hay códigos repetidos entre los turnos que no terminaron de un negocio');  -- 48

-- ---------------------------------------------------------------------------
-- 6. Unir fichas
-- ---------------------------------------------------------------------------
insert into public.enlaces_turno (booking_id, token_hash, vence_at) values
  (pg_temp.id('d03'), pg_temp.hash('7'), pg_temp.inicio(12)),
  (pg_temp.id('d04'), pg_temp.hash('8'), pg_temp.inicio(14));
select is(left(pg_temp.como(null, pg_temp.a(), format(
  'select public.unir_end_customers_core(%L, %L, %L, %L)::text',
  pg_temp.id('f03'), pg_temp.id('f04'), 'staff', pg_temp.id('e01'))), 1), '{', 'la unión se completa');  -- 49
select is((select revocado_at is not null from public.enlaces_turno where token_hash = pg_temp.hash('8')), true,
  'los enlaces de los turnos de la absorbida quedan revocados');  -- 50
select is((select revocado_at from public.enlaces_turno where token_hash = pg_temp.hash('7')), null,
  'los de la principal siguen');  -- 51

-- ---------------------------------------------------------------------------
-- 7. Anonimizar y reaplicar un borrado
-- ---------------------------------------------------------------------------
select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.confirmar('d03')), 'ok 1', 'la web confirma otro turno');  -- 52
create temp table copia_enlaces as select * from public.enlaces_turno where booking_id = pg_temp.id('d03');
create temp table copia_confirmaciones as
  select * from public.confirmaciones_turno where booking_id = pg_temp.id('d03');
select ok((select count(*) from copia_enlaces) > 0 and (select count(*) from copia_confirmaciones) > 0,
  'hay enlace y confirmación antes de anonimizar');  -- 53
select is(pg_temp.como(null, pg_temp.a(), format(
  'select public.anonymize_end_customer_core(%L, %L, %L)::text', pg_temp.id('f03'), 'staff', pg_temp.id('e01')))
  like 'err %', false, 'la ficha se anonimiza');  -- 54
select is((select count(*)::int from public.enlaces_turno e join public.bookings b on b.id = e.booking_id
            where b.end_customer_id = pg_temp.id('f03')), 0, 'anonimizar borra los enlaces');  -- 55
select is((select count(*)::int from public.confirmaciones_turno where booking_id = pg_temp.id('d03')), 0,
  'y las confirmaciones');  -- 56
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.enlazar('d03', '9')), 'err 23514',
  'no hay enlace nuevo para una ficha anonimizada');  -- 57
select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.confirmar('d03')), 'err 23514',
  'ni se confirma un turno de una ficha anonimizada');  -- 58
-- una restauración trae las filas de vuelta: repetir el borrado las vuelve a borrar
set local session_replication_role = replica;
insert into public.enlaces_turno select * from copia_enlaces;
insert into public.confirmaciones_turno select * from copia_confirmaciones;
reset session_replication_role;
select is(pg_temp.como(null, pg_temp.a(), format(
  'select public.anonymize_end_customer_core(%L, %L, %L)::text', pg_temp.id('f03'), 'staff', pg_temp.id('e01')))
  like 'err %', false, 'reaplicar el borrado no falla');  -- 59
select is((select count(*)::int from public.enlaces_turno where booking_id = pg_temp.id('d03'))
        + (select count(*)::int from public.confirmaciones_turno where booking_id = pg_temp.id('d03')), 0,
  'reaplicar borra lo que volvió');  -- 60

-- ---------------------------------------------------------------------------
-- 8. Purgar un negocio
-- ---------------------------------------------------------------------------
insert into public.enlaces_turno (booking_id, token_hash, vence_at)
  values (pg_temp.id('d02'), pg_temp.hash('a'), pg_temp.inicio(10));
insert into public.confirmaciones_turno (booking_id) values (pg_temp.id('d02'));
update public.tenants set status = 'inactive', deactivated_at = now() - interval '400 days' where id = pg_temp.id('a02');
select is(pg_temp.como('purge_job', '', format('select count(*) from public.purge_tenant_data(%L)', pg_temp.b()))
  like 'err %', false, 'la purga del negocio B corre');  -- 61
select is((select count(*)::int from public.enlaces_turno where tenant_id = pg_temp.id('a02'))
        + (select count(*)::int from public.confirmaciones_turno where tenant_id = pg_temp.id('a02')), 0,
  'la purga borra sus enlaces y confirmaciones');  -- 62
select ok((select count(*) from public.enlaces_turno where tenant_id = pg_temp.id('a01')) > 0,
  'la purga de B no toca a A');  -- 63

-- ---------------------------------------------------------------------------
-- 9. Poda a los 30 días de la fecha del turno
-- ---------------------------------------------------------------------------
delete from public.enlaces_turno;
delete from public.confirmaciones_turno;
select pg_temp.turno('e31', 'f01', -31);
select pg_temp.turno('e32', 'f01', -30);
set local session_replication_role = replica;
insert into public.enlaces_turno (tenant_id, booking_id, token_hash, created_at, vence_at)
  select b.tenant_id, b.id, pg_temp.hash(v.h), lower(b.time_range) - interval '1 day', lower(b.time_range)
    from (values ('e31', 'b'), ('e32', 'c')) v(t, h) join public.bookings b on b.id = pg_temp.id(v.t);
insert into public.confirmaciones_turno (tenant_id, booking_id) values
  (pg_temp.id('a01'), pg_temp.id('e31')), (pg_temp.id('a01'), pg_temp.id('e32'));
reset session_replication_role;
select is_empty(
  $$select r from unnest(array['web_reservas', 'dashboard_service', 'bot_service', 'enviador', 'purge_job',
                               'platform_admin', 'platform_admin_readonly', 'anon', 'authenticated', 'service_role']) r
     where has_function_privilege(r, 'public.podar_enlaces_turno_vencidos()', 'EXECUTE')$$,
  'solo scheduler_job poda');  -- 64
select is(pg_temp.como('scheduler_job', '',
  $$select enlaces || '|' || confirmaciones from public.podar_enlaces_turno_vencidos()$$), '1|1',
  'borra lo de turnos de hace más de 30 días');  -- 65
select results_eq('select booking_id from public.enlaces_turno', array[pg_temp.id('e32')],
  'queda el enlace del turno de hace 30 días');  -- 66
select results_eq('select booking_id from public.confirmaciones_turno', array[pg_temp.id('e32')],
  'y su confirmación');  -- 67
select is(pg_temp.como('scheduler_job', '',
  $$select enlaces || '|' || confirmaciones from public.podar_enlaces_turno_vencidos()$$), '0|0',
  'una segunda poda no encuentra nada');  -- 68

-- ---------------------------------------------------------------------------
-- 10. Funciones de disparador: search_path fijo y sin EXECUTE para la aplicación
-- ---------------------------------------------------------------------------
create temp view disparadores as
  select p.oid, p.proname, p.proconfig from pg_proc p
   where p.pronamespace = 'public'::regnamespace
     and p.proname in ('bookings_poner_codigo', 'enlaces_turno_validar', 'enlaces_turno_revocacion_unica',
                       'confirmaciones_turno_validar', 'bookings_cuidar_enlaces',
                       'borrar_enlaces_de_ficha_anonimizada');
select is((select count(*)::int from disparadores d
            where exists (select 1 from unnest(d.proconfig) c where c in ('search_path=""', 'search_path='))), 6,
  'las seis fijan search_path vacío');  -- 69
select is_empty(
  $$select d.proname, r from disparadores d
     cross join unnest(array['web_reservas', 'dashboard_service', 'bot_service', 'anon', 'authenticated']) r
     where has_function_privilege(r, d.oid, 'EXECUTE')$$,
  'ningún rol las ejecuta directo');  -- 70

select * from finish();
rollback;
