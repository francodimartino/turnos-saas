-- Resultado del último cambio de horario pedido (`bookings.cambio_resultado` y `cambio_resuelto_at`): aprobado,
-- rechazado o vencido según cómo se resuelve; se borra con un pedido nuevo, un movimiento, una cancelación y al
-- anonimizar la ficha; ningún rol lo puede inventar y cada negocio ve solo el suyo.
begin;
select plan(25);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['scheduler_job', 'bot_service', 'dashboard_service', 'web_reservas'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

-- Ejecuta p_sql (una sentencia que devuelve un único texto) con el rol y el negocio dados; 'err <sqlstate>' si falla.
create function pg_temp.como(p_rol text, p_ctx uuid, p_sql text) returns text
language plpgsql as $$
declare
  v_res text;
begin
  perform set_config('app.current_tenant_id', coalesce(p_ctx::text, ''), true);
  execute format('set role %I', p_rol);
  begin
    execute p_sql into v_res;
  exception when others then
    reset role;
    perform set_config('app.current_tenant_id', '', true);
    return 'err ' || sqlstate;
  end;
  reset role;
  perform set_config('app.current_tenant_id', '', true);
  return v_res;
end
$$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000124a1', 'A', 'resultado-a'),
  ('00000000-0000-0000-0000-0000000124a2', 'B', 'resultado-b');
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  ('00000000-0000-0000-0000-0000000124b1', '00000000-0000-0000-0000-0000000124a1', 'Corte', 30, 100),
  ('00000000-0000-0000-0000-0000000124b2', '00000000-0000-0000-0000-0000000124a2', 'Corte', 30, 100);
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000000124c1', '00000000-0000-0000-0000-0000000124a1', 'Ana'),
  ('00000000-0000-0000-0000-0000000124c3', '00000000-0000-0000-0000-0000000124a1', 'Bea'),
  ('00000000-0000-0000-0000-0000000124c2', '00000000-0000-0000-0000-0000000124a2', 'Caro');
insert into public.end_customers (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000000124d1', '00000000-0000-0000-0000-0000000124a1', 'Uno'),
  ('00000000-0000-0000-0000-0000000124d2', '00000000-0000-0000-0000-0000000124a2', 'Dos'),
  ('00000000-0000-0000-0000-0000000124d3', '00000000-0000-0000-0000-0000000124a1', 'Tres');

-- Turno confirmado `p_n`, a `p_n` días, con un pedido de cambio para una hora después.
create function pg_temp.id(p_n int) returns uuid language sql immutable as
  $$ select ('00000000-0000-0000-0000-000000124' || lpad(p_n::text, 3, '0'))::uuid $$;
create function pg_temp.turno(p_n int, p_sufijo text, p_ficha text) returns void language plpgsql as $$
begin
  insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status)
  values (pg_temp.id(p_n), ('00000000-0000-0000-0000-0000000124a' || p_sufijo)::uuid,
          ('00000000-0000-0000-0000-0000000124d' || p_ficha)::uuid,
          ('00000000-0000-0000-0000-0000000124b' || p_sufijo)::uuid,
          ('00000000-0000-0000-0000-0000000124c' || p_sufijo)::uuid,
          tstzrange(now() + make_interval(days => p_n), now() + make_interval(days => p_n, mins => 30)), 'confirmed');
  perform pg_temp.pedir(p_n);
end $$;
create function pg_temp.pedir(p_n int) returns void language sql as $$
  update public.bookings
     set starts_at_propuesto = lower(time_range) + interval '1 hour',
         ends_at_propuesto = upper(time_range) + interval '1 hour',
         cambio_pendiente_expira_at = now() + interval '1 day'
   where id = pg_temp.id(p_n)
$$;
-- Las mismas sentencias con las que el dominio aprueba y descarta una propuesta.
create function pg_temp.sql_aprobar(p_n int) returns text language sql as $$
  select format($q$update public.bookings set time_range = tstzrange(starts_at_propuesto, ends_at_propuesto, '[)'),
    starts_at_propuesto = null, ends_at_propuesto = null, cambio_pendiente_expira_at = null
    where id = %L returning cambio_resultado$q$, pg_temp.id(p_n))
$$;
create function pg_temp.sql_descartar(p_n int) returns text language sql as $$
  select format($q$update public.bookings set starts_at_propuesto = null, ends_at_propuesto = null,
    cambio_pendiente_expira_at = null where id = %L returning cambio_resultado$q$, pg_temp.id(p_n))
$$;
create function pg_temp.resultado(p_n int) returns text language sql as
  $$ select coalesce(cambio_resultado, '-') from public.bookings where id = pg_temp.id(p_n) $$;

select pg_temp.turno(n, '1', '1') from generate_series(1, 8) as n;
select pg_temp.turno(9, '2', '2');
select pg_temp.turno(10, '1', '3');
select pg_temp.turno(11, '1', '3');

select is(pg_temp.resultado(1), '-', 'un pedido sin resolver no tiene resultado');

select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000124a1', pg_temp.sql_aprobar(1)),
  'aprobado', 'aprobar desde el panel deja aprobado');
select is((select cambio_resuelto_at from public.bookings where id = pg_temp.id(1)), now(),
  'con la fecha de la resolución');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000124a1', pg_temp.sql_descartar(2)),
  'rechazado', 'rechazar desde el panel deja rechazado');

update public.bookings set cambio_pendiente_expira_at = now() - interval '2 minutes' where id = pg_temp.id(3);
select public.revert_expired_booking_changes('00000000-0000-0000-0000-0000000124a1');
select is(pg_temp.resultado(3), 'vencido', 'lo que revierte el job de vencimiento queda vencido');
select is((select cambio_resuelto_at from public.bookings where id = pg_temp.id(3)), now() - interval '2 minutes',
  'vencido toma el momento en que venció, no el del job');

update public.bookings set cambio_pendiente_expira_at = now() - interval '1 minute' where id = pg_temp.id(4);
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000124a1', pg_temp.sql_descartar(4)),
  'vencido', 'descartar desde la web una propuesta vencida la deja vencida');
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000124a1', pg_temp.sql_descartar(5)),
  'rechazado', 'el rol del bot también puede resolver');

-- Reemplazar o quitar el resultado.
select pg_temp.pedir(2);
select is(pg_temp.resultado(2), '-', 'un pedido nuevo quita el resultado anterior');
update public.bookings set time_range = tstzrange(lower(time_range) + interval '2 hours',
  upper(time_range) + interval '2 hours') where id = pg_temp.id(1);
select is(pg_temp.resultado(1), '-', 'mover el turno quita el resultado');
update public.bookings set professional_id = '00000000-0000-0000-0000-0000000124c3' where id = pg_temp.id(3);
select is(pg_temp.resultado(3), '-', 'cambiar de profesional también');
update public.bookings set status = 'cancelled' where id = pg_temp.id(4);
select is(pg_temp.resultado(4), '-', 'un turno cancelado no conserva resultado');
update public.bookings set status = 'cancelled' where id = pg_temp.id(6);
select is(pg_temp.resultado(6), '-', 'cancelar con un pedido pendiente no deja resultado');

-- Ningún rol lo inventa ni lo cambia.
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000124a1', format(
  $q$update public.bookings set cambio_resultado = 'aprobado', cambio_resuelto_at = now() where id = %L
     returning coalesce(cambio_resultado, '-')$q$, pg_temp.id(1))), '-', 'no se puede inventar un resultado');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000124a1', format(
  $q$update public.bookings set cambio_resultado = 'aprobado' where id = %L returning cambio_resultado$q$,
  pg_temp.id(5))), 'rechazado', 'ni cambiar uno guardado');

-- Vencimiento con el original ya pasado: el turno se cancela y no se muestra resultado.
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status)
values (pg_temp.id(12), '00000000-0000-0000-0000-0000000124a1', '00000000-0000-0000-0000-0000000124d1',
        '00000000-0000-0000-0000-0000000124b1', '00000000-0000-0000-0000-0000000124c1',
        tstzrange(now() - interval '2 hours', now() - interval '90 minutes'), 'confirmed');
select pg_temp.pedir(12);
update public.bookings set cambio_pendiente_expira_at = now() - interval '1 minute' where id = pg_temp.id(12);
select public.revert_expired_booking_changes('00000000-0000-0000-0000-0000000124a1');
select is((select status || ' ' || pg_temp.resultado(12) from public.bookings where id = pg_temp.id(12)),
  'cancelled -', 'vencido con el original pasado: cancelado y sin resultado');

-- Aislamiento: cada negocio lee solo el suyo.
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000124a2', pg_temp.sql_descartar(9)),
  'rechazado', 'el negocio B resuelve el suyo');
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000124a1', format(
  $q$select count(*)::text from public.bookings where id = %L$q$, pg_temp.id(9))), '0',
  'el negocio A no lee el resultado de un turno de B');

-- Anonimizar borra el resultado de los turnos de la ficha (los confirmados se conservan) y no toca los demás.
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000124a1', pg_temp.sql_descartar(10)),
  'rechazado', 'la ficha que se va a anonimizar tiene un resultado');
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000124a1', true);
select lives_ok(
  $$select public.anonymize_end_customer_core('00000000-0000-0000-0000-0000000124d3', 'system', null)$$,
  'se anonimiza la ficha');
select is((select status || ' ' || pg_temp.resultado(10) from public.bookings where id = pg_temp.id(10)),
  'confirmed -', 'anonimizar borra el resultado y conserva el turno');
select is(pg_temp.resultado(5), 'rechazado', 'y no toca el de otra persona');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000124a1', format(
  $q$update public.bookings set starts_at_propuesto = null, ends_at_propuesto = null,
     cambio_pendiente_expira_at = null where id = %L returning coalesce(cambio_resultado, '-')$q$, pg_temp.id(11))),
  '-', 'una propuesta que se resuelve después de anonimizar no guarda resultado');

select ok(not has_function_privilege('web_reservas', 'public.bookings_resultado_cambio()', 'execute')
  and not has_function_privilege('dashboard_service',
    'public.borrar_resultados_de_cambio_de_ficha_anonimizada()', 'execute'),
  'ningún rol de la aplicación ejecuta las funciones de los disparadores');
select ok((select relrowsecurity and relforcerowsecurity from pg_class where oid = 'public.bookings'::regclass),
  'bookings sigue con RLS forzada');

select * from finish();
rollback;
