-- El id con el que se crea el evento de un turno pasado a otra persona (`bookings.calendar_id_traspaso`).
--
-- Qué prueba: sin id guardado, los eventos a borrar de un negocio usan esa columna (con id guardado, el guardado; sin
-- ninguno, el del turno); y el retiro de una conexión se lleva los de los turnos futuros confirmados de ese perfil, que
-- pueden estar creándose, y no los de turnos pasados, sin confirmar, cancelados o de otro perfil.
begin;
select plan(8);

insert into public.tenants (id, name, slug, status)
values ('00000000-0000-0000-0000-0000013300a1', 'T', 'traspaso-133', 'active');
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000013300b1', '00000000-0000-0000-0000-0000013300a1', 'Una'),
  ('00000000-0000-0000-0000-0000013300b2', '00000000-0000-0000-0000-0000013300a1', 'Dos');
insert into public.services (id, tenant_id, name, duration_minutes, price)
values ('00000000-0000-0000-0000-0000013300e1', '00000000-0000-0000-0000-0000013300a1', 'Corte', 30, 100);
insert into public.end_customers (id, tenant_id, name)
values ('00000000-0000-0000-0000-0000013300f1', '00000000-0000-0000-0000-0000013300a1', 'Cliente');

create function pg_temp.turno(p_turno int, p_dias int, p_estado text, p_traspaso text, p_evento text default null,
                              p_perfil int default 1)
returns void language sql as $$
  insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                               pending_expires_at, calendar_id_traspaso, google_calendar_event_id)
  values (('00000000-0000-0000-0000-00000133005' || p_turno)::uuid, '00000000-0000-0000-0000-0000013300a1',
          '00000000-0000-0000-0000-0000013300f1', '00000000-0000-0000-0000-0000013300e1',
          ('00000000-0000-0000-0000-0000013300b' || p_perfil)::uuid,
          tstzrange(now() + make_interval(days => p_dias), now() + make_interval(days => p_dias, mins => 30)),
          p_estado, case when p_estado = 'pending' then now() + interval '1 hour' end, p_traspaso, p_evento)
$$;

do $$ begin
  perform vault.create_secret('{"refresh_token":"r"}', 'traspaso-133');
  perform pg_temp.turno(1, 1, 'confirmed', 'tr133-sin-guardar');
  perform pg_temp.turno(2, 2, 'confirmed', 'tr133-con-otro', 'guardado133');
  perform pg_temp.turno(3, 3, 'confirmed', null);
  perform pg_temp.turno(4, -3, 'confirmed', 'tr133-pasado');
  perform pg_temp.turno(5, 5, 'pending', 'tr133-pendiente');
  perform pg_temp.turno(6, 6, 'cancelled', 'tr133-cancelado');
  perform pg_temp.turno(7, 7, 'confirmed', 'tr133-de-otro', null, 2);
  perform pg_temp.turno(8, 8, 'confirmed', null, 'comun133');
end $$;
insert into public.tenant_integrations (tenant_id, integration_type, professional_id, secret_id)
select '00000000-0000-0000-0000-0000013300a1', 'google_calendar', '00000000-0000-0000-0000-0000013300b1', s.id
  from vault.secrets s where s.name = 'traspaso-133';
do $$ begin perform set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000013300a1', true); end $$;

create temp table a_borrar as
  select google_calendar_event_id as evento
    from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000013300a1', null, 'staff');

select ok(exists (select 1 from a_borrar where evento = 'tr133-sin-guardar')
          and not exists (select 1 from a_borrar where evento = '00000000000000000000000001330051'),
  'sin id guardado se borra el de la columna, no el del turno');
select ok(exists (select 1 from a_borrar where evento = 'guardado133')
          and not exists (select 1 from a_borrar where evento = 'tr133-con-otro'),
  'con id guardado, el guardado');
select ok(exists (select 1 from a_borrar where evento = '00000000000000000000000001330053'),
  'sin ninguno de los dos, el del turno');

update public.professionals set is_active = false where id = '00000000-0000-0000-0000-0000013300b1';
set constraints all immediate;

select is(
  (select array_agg(e.event_id order by e.event_id) from public.calendar_retiro_eventos e
    where e.tenant_id = '00000000-0000-0000-0000-0000013300a1' and e.event_id like 'tr133-%'),
  array['tr133-con-otro', 'tr133-sin-guardar'],
  'el retiro toma los ids de traspaso de los turnos futuros confirmados del perfil, y solo esos');
select ok(exists (select 1 from public.calendar_retiro_eventos
                   where tenant_id = '00000000-0000-0000-0000-0000013300a1' and event_id = 'guardado133'),
  'además del id guardado');
select set_eq(
  $$select event_id from public.calendar_retiro_eventos where booking_id = '00000000-0000-0000-0000-000001330058'$$,
  array['comun133', substr(encode(sha256(convert_to(replace('00000000-0000-0000-0000-000001330058', '-', '') || ':comun133', 'UTF8')), 'hex'), 1, 32)],
  'de un turno común, el guardado y el que lo reemplaza si se borró a mano');
select ok(exists (select 1 from public.calendar_retiro_eventos
                   where booking_id = '00000000-0000-0000-0000-000001330052'
                     and event_id = substr(encode(sha256(convert_to(replace('00000000-0000-0000-0000-000001330052', '-', '') || ':guardado133', 'UTF8')), 'hex'), 1, 32)),
  'y de uno traspasado, también el derivado del guardado');

-- Al cerrar sin haber borrado nada se cuentan los turnos (1, 2, 3 y 8), no los ids anotados.
update public.calendar_retiros set proximo_intento_at = now() - interval '1 second';
select is((select public.cerrar_retiro_calendar(c.id, c.intentos) from public.reclamar_retiro_calendar(600) c), 4,
  'quedan cuatro turnos con un evento posible');

select * from finish();
rollback;
