-- El enviador sincroniza Google Calendar (§6.4): leer_turno_calendar, guardar_evento_calendar y
-- registrar_fallo_calendar. Solo `enviador` las ejecuta, con contexto de tenant, y solo actúan sobre el turno que
-- nombra una fila `pending` de sincronización del outbox de ese tenant.
begin;
select plan(89);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['enviador', 'scheduler_job', 'bot_service', 'dashboard_service', 'web_reservas', 'purge_job'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

-- Ejecuta p_sql (un valor) como p_rol con el tenant p_ctx ('' = sin contexto). '<null>' si es nulo; 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_ctx text, p_sql text) returns text
language plpgsql as $$
declare
  v text;
begin
  execute format('set role %I', p_rol);
  perform set_config('app.current_tenant_id', coalesce(p_ctx, ''), true);
  begin
    execute p_sql into v;
    reset role;
    return coalesce(v, '<null>');
  exception when others then
    reset role;
    return 'err ' || sqlstate;
  end;
end
$$;

-- Datos: A (turnos confirmado, cancelado, pendiente y de una ficha anonimizada) y B (aislamiento).
insert into public.tenants (id, name, slug, status, deactivated_at) values
  ('00000000-0000-0000-0000-000000007701', 'A', 'sinc-cal-a', 'active', null),
  ('00000000-0000-0000-0000-000000007702', 'B', 'sinc-cal-b', 'active', null),
  ('00000000-0000-0000-0000-000000007703', 'Inactivo', 'sinc-cal-i', 'inactive', now() - interval '100 days');
insert into public.end_customers (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000000077c1', '00000000-0000-0000-0000-000000007701', 'Ana Perez'),
  ('00000000-0000-0000-0000-0000000077c2', '00000000-0000-0000-0000-000000007701', null),
  ('00000000-0000-0000-0000-0000000077c3', '00000000-0000-0000-0000-000000007702', 'Cora Diaz'),
  ('00000000-0000-0000-0000-0000000077c4', '00000000-0000-0000-0000-000000007703', 'Dani Ruiz');
update public.end_customers set deleted_at = now() where id = '00000000-0000-0000-0000-0000000077c2';
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000000077d1', '00000000-0000-0000-0000-000000007701', 'Ana'),
  ('00000000-0000-0000-0000-0000000077d2', '00000000-0000-0000-0000-000000007702', 'Beto'),
  ('00000000-0000-0000-0000-0000000077d3', '00000000-0000-0000-0000-000000007703', 'Eva');
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  ('00000000-0000-0000-0000-0000000077e1', '00000000-0000-0000-0000-000000007701', 'Corte', 30, 100),
  ('00000000-0000-0000-0000-0000000077e2', '00000000-0000-0000-0000-000000007702', 'Tintura', 30, 100),
  ('00000000-0000-0000-0000-0000000077e3', '00000000-0000-0000-0000-000000007703', 'Masaje', 30, 100);
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                             pending_expires_at, google_calendar_event_id) values
  -- f1: confirmado con evento; f2: confirmado sin evento; f3: cancelado con evento; f4: de la ficha anonimizada;
  -- f5: de B; f6: del negocio inactivo; f7: otro turno de A que ninguna fila nombra
  ('00000000-0000-0000-0000-0000000077f1', '00000000-0000-0000-0000-000000007701',
   '00000000-0000-0000-0000-0000000077c1', '00000000-0000-0000-0000-0000000077e1',
   '00000000-0000-0000-0000-0000000077d1', tstzrange('2030-10-01 10:00+00', '2030-10-01 10:30+00'),
   'confirmed', null, 'evento-f1'),
  ('00000000-0000-0000-0000-0000000077f2', '00000000-0000-0000-0000-000000007701',
   '00000000-0000-0000-0000-0000000077c1', '00000000-0000-0000-0000-0000000077e1',
   '00000000-0000-0000-0000-0000000077d1', tstzrange('2030-10-01 11:00+00', '2030-10-01 11:30+00'),
   'confirmed', null, null),
  ('00000000-0000-0000-0000-0000000077f3', '00000000-0000-0000-0000-000000007701',
   '00000000-0000-0000-0000-0000000077c1', '00000000-0000-0000-0000-0000000077e1',
   '00000000-0000-0000-0000-0000000077d1', tstzrange('2030-10-01 12:00+00', '2030-10-01 12:30+00'),
   'cancelled', null, 'evento-f3'),
  ('00000000-0000-0000-0000-0000000077f4', '00000000-0000-0000-0000-000000007701',
   '00000000-0000-0000-0000-0000000077c2', '00000000-0000-0000-0000-0000000077e1',
   '00000000-0000-0000-0000-0000000077d1', tstzrange('2030-10-01 13:00+00', '2030-10-01 13:30+00'),
   'confirmed', null, 'evento-f4'),
  ('00000000-0000-0000-0000-0000000077f5', '00000000-0000-0000-0000-000000007702',
   '00000000-0000-0000-0000-0000000077c3', '00000000-0000-0000-0000-0000000077e2',
   '00000000-0000-0000-0000-0000000077d2', tstzrange('2030-10-01 10:00+00', '2030-10-01 10:30+00'),
   'confirmed', null, 'evento-f5'),
  ('00000000-0000-0000-0000-0000000077f6', '00000000-0000-0000-0000-000000007703',
   '00000000-0000-0000-0000-0000000077c4', '00000000-0000-0000-0000-0000000077e3',
   '00000000-0000-0000-0000-0000000077d3', tstzrange('2030-10-01 10:00+00', '2030-10-01 10:30+00'),
   'confirmed', null, null),
  ('00000000-0000-0000-0000-0000000077f7', '00000000-0000-0000-0000-000000007701',
   '00000000-0000-0000-0000-0000000077c1', '00000000-0000-0000-0000-0000000077e1',
   '00000000-0000-0000-0000-0000000077d1', tstzrange('2030-10-01 14:00+00', '2030-10-01 14:30+00'),
   'confirmed', null, 'evento-f7'),
  -- f8: confirmado con un cambio de horario pendiente de aprobación (el horario vigente sigue siendo el original)
  ('00000000-0000-0000-0000-0000000077f8', '00000000-0000-0000-0000-000000007701',
   '00000000-0000-0000-0000-0000000077c1', '00000000-0000-0000-0000-0000000077e1',
   '00000000-0000-0000-0000-0000000077d1', tstzrange('2030-10-01 15:00+00', '2030-10-01 15:30+00'),
   'confirmed', null, 'evento-f8'),
  -- f9: confirmado sin evento; f10: cancelado con evento; f11: confirmado con evento; f12: cancelado sin evento;
  -- f13: confirmado con evento; f14: otro turno (su fila no es de Calendar). Todos de A y del profesional d1.
  ('00000000-0000-0000-0000-0000000077f9', '00000000-0000-0000-0000-000000007701',
   '00000000-0000-0000-0000-0000000077c1', '00000000-0000-0000-0000-0000000077e1',
   '00000000-0000-0000-0000-0000000077d1', tstzrange('2030-10-01 16:00+00', '2030-10-01 16:30+00'),
   'confirmed', null, null),
  ('00000000-0000-0000-0000-000000007710', '00000000-0000-0000-0000-000000007701',
   '00000000-0000-0000-0000-0000000077c1', '00000000-0000-0000-0000-0000000077e1',
   '00000000-0000-0000-0000-0000000077d1', tstzrange('2030-10-01 16:00+00', '2030-10-01 16:30+00'),
   'cancelled', null, 'evento-f10'),
  ('00000000-0000-0000-0000-000000007711', '00000000-0000-0000-0000-000000007701',
   '00000000-0000-0000-0000-0000000077c1', '00000000-0000-0000-0000-0000000077e1',
   '00000000-0000-0000-0000-0000000077d1', tstzrange('2030-10-01 17:00+00', '2030-10-01 17:30+00'),
   'confirmed', null, 'evento-f11'),
  ('00000000-0000-0000-0000-000000007712', '00000000-0000-0000-0000-000000007701',
   '00000000-0000-0000-0000-0000000077c1', '00000000-0000-0000-0000-0000000077e1',
   '00000000-0000-0000-0000-0000000077d1', tstzrange('2030-10-01 17:00+00', '2030-10-01 17:30+00'),
   'cancelled', null, null),
  ('00000000-0000-0000-0000-000000007713', '00000000-0000-0000-0000-000000007701',
   '00000000-0000-0000-0000-0000000077c1', '00000000-0000-0000-0000-0000000077e1',
   '00000000-0000-0000-0000-0000000077d1', tstzrange('2030-10-01 18:00+00', '2030-10-01 18:30+00'),
   'confirmed', null, 'evento-f13'),
  ('00000000-0000-0000-0000-000000007714', '00000000-0000-0000-0000-000000007701',
   '00000000-0000-0000-0000-0000000077c1', '00000000-0000-0000-0000-0000000077e1',
   '00000000-0000-0000-0000-0000000077d1', tstzrange('2030-10-01 19:00+00', '2030-10-01 19:30+00'),
   'confirmed', null, null);
update public.bookings
   set starts_at_propuesto = '2030-10-02 16:00+00', ends_at_propuesto = '2030-10-02 16:30+00',
       cambio_pendiente_expira_at = now() + interval '1 day'
 where id = '00000000-0000-0000-0000-0000000077f8';
-- f15: terminado de la ficha anonimizada c2, con evento; f16: confirmado que era de c2 y una unión de fichas pasó a la
-- ficha vigente c1; f17: confirmado con evento de la ficha vigente; f18: confirmado con evento de la ficha anonimizada
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                             pending_expires_at, google_calendar_event_id) values
  ('00000000-0000-0000-0000-000000007715', '00000000-0000-0000-0000-000000007701',
   '00000000-0000-0000-0000-0000000077c2', '00000000-0000-0000-0000-0000000077e1',
   '00000000-0000-0000-0000-0000000077d1', tstzrange('2030-10-01 20:00+00', '2030-10-01 20:30+00'),
   'completed', null, 'evento-f15'),
  ('00000000-0000-0000-0000-000000007716', '00000000-0000-0000-0000-000000007701',
   '00000000-0000-0000-0000-0000000077c2', '00000000-0000-0000-0000-0000000077e1',
   '00000000-0000-0000-0000-0000000077d1', tstzrange('2030-10-01 21:00+00', '2030-10-01 21:30+00'),
   'confirmed', null, 'evento-f16'),
  ('00000000-0000-0000-0000-000000007717', '00000000-0000-0000-0000-000000007701',
   '00000000-0000-0000-0000-0000000077c1', '00000000-0000-0000-0000-0000000077e1',
   '00000000-0000-0000-0000-0000000077d1', tstzrange('2030-10-01 22:00+00', '2030-10-01 22:30+00'),
   'confirmed', null, 'evento-f17'),
  ('00000000-0000-0000-0000-000000007718', '00000000-0000-0000-0000-000000007701',
   '00000000-0000-0000-0000-0000000077c2', '00000000-0000-0000-0000-0000000077e1',
   '00000000-0000-0000-0000-0000000077d1', tstzrange('2030-10-01 23:00+00', '2030-10-01 23:30+00'),
   'confirmed', null, 'evento-f18');
-- f19: confirmado de la ficha vigente, sin evento
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                             pending_expires_at, google_calendar_event_id) values
  ('00000000-0000-0000-0000-000000007719', '00000000-0000-0000-0000-000000007701',
   '00000000-0000-0000-0000-0000000077c1', '00000000-0000-0000-0000-0000000077e1',
   '00000000-0000-0000-0000-0000000077d1', tstzrange('2030-10-02 09:00+00', '2030-10-02 09:30+00'),
   'confirmed', null, null);
-- la unión de fichas movió f16 a la ficha vigente (la absorbida c2 queda anonimizada)
update public.bookings set end_customer_id = '00000000-0000-0000-0000-0000000077c1'
 where id = '00000000-0000-0000-0000-000000007716';

-- La integración de Google Calendar del profesional de A (sin secreto: no se lee acá)
insert into public.tenant_integrations (id, tenant_id, integration_type, professional_id) values
  ('00000000-0000-0000-0000-0000000077a9', '00000000-0000-0000-0000-000000007701', 'google_calendar',
   '00000000-0000-0000-0000-0000000077d1');

-- Filas del outbox: s1..s4 sincronizan f1..f4; s5 es de B (f5); s6, del inactivo; a1 es un aviso al negocio de f1
-- (no es de sincronización); c1 sincroniza f1 pero ya está sent.
insert into public.notification_outbox (id, tenant_id, destino, template, params, status, processed_at) values
  ('00000000-0000-0000-0000-000000770009', '00000000-0000-0000-0000-000000007702', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-0000000077f5"}', 'pending', null),
  ('00000000-0000-0000-0000-00000077000a', '00000000-0000-0000-0000-000000007701', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-0000000077f9"}', 'pending', null),
  ('00000000-0000-0000-0000-00000077000b', '00000000-0000-0000-0000-000000007701', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-000000007710"}', 'pending', null),
  ('00000000-0000-0000-0000-00000077001b', '00000000-0000-0000-0000-000000007701', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-000000007719"}', 'pending', null),
  ('00000000-0000-0000-0000-000000770015', '00000000-0000-0000-0000-000000007701', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-000000007715"}', 'pending', null),
  ('00000000-0000-0000-0000-000000770016', '00000000-0000-0000-0000-000000007701', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-000000007716"}', 'pending', null),
  ('00000000-0000-0000-0000-00000077000c', '00000000-0000-0000-0000-000000007701', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-000000007711"}', 'pending', null),
  ('00000000-0000-0000-0000-000000770001', '00000000-0000-0000-0000-000000007701', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-0000000077f1"}', 'pending', null),
  ('00000000-0000-0000-0000-000000770002', '00000000-0000-0000-0000-000000007701', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-0000000077f2"}', 'pending', null),
  ('00000000-0000-0000-0000-000000770003', '00000000-0000-0000-0000-000000007701', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-0000000077f3"}', 'pending', null),
  ('00000000-0000-0000-0000-000000770004', '00000000-0000-0000-0000-000000007701', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-0000000077f4"}', 'pending', null),
  ('00000000-0000-0000-0000-000000770005', '00000000-0000-0000-0000-000000007702', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-0000000077f5"}', 'pending', null),
  ('00000000-0000-0000-0000-000000770006', '00000000-0000-0000-0000-000000007703', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-0000000077f6"}', 'pending', null),
  ('00000000-0000-0000-0000-000000770008', '00000000-0000-0000-0000-000000007701', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-0000000077f8"}', 'pending', null),
  ('00000000-0000-0000-0000-0000000770a1', '00000000-0000-0000-0000-000000007701', 'negocio',
   'aviso_negocio_reserva', '{"booking_id": "00000000-0000-0000-0000-0000000077f1"}', 'pending', null),
  ('00000000-0000-0000-0000-0000000770c1', '00000000-0000-0000-0000-000000007701', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-0000000077f1"}', 'sent', now());

-- leer_turno_calendar ---------------------------------------------------------------------------------------------
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select concat_ws('|', booking_id, estado, profesional_id, evento_id,
                          to_char(inicio at time zone 'UTC', 'YYYY-MM-DD HH24:MI'),
                          to_char(fin at time zone 'UTC', 'YYYY-MM-DD HH24:MI'), servicio, cliente,
                          cliente_anonimizado, tenant_activo)
      from public.leer_turno_calendar('00000000-0000-0000-0000-000000770001')$$),
  '00000000-0000-0000-0000-0000000077f1|confirmed|00000000-0000-0000-0000-0000000077d1|evento-f1|'
  || '2030-10-01 10:00|2030-10-01 10:30|Corte|Ana Perez|f|t',
  'devuelve el estado vigente del turno con lo necesario para armar el evento');  -- 1
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select evento_id from public.leer_turno_calendar('00000000-0000-0000-0000-000000770002')$$),
  '<null>', 'un turno sin evento guardado devuelve el id nulo');  -- 2
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select estado from public.leer_turno_calendar('00000000-0000-0000-0000-000000770003')$$),
  'cancelled', 'devuelve el estado actual: un turno cancelado figura cancelled');  -- 3
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select cliente_anonimizado::text || ':' || coalesce(cliente, '<sin nombre>')
      from public.leer_turno_calendar('00000000-0000-0000-0000-000000770004')$$),
  'true:<sin nombre>', 'la ficha anonimizada figura anonimizada y sin nombre');  -- 4
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007703',
  $$select tenant_activo::text from public.leer_turno_calendar('00000000-0000-0000-0000-000000770006')$$),
  'false', 'un negocio inactivo figura inactivo');  -- 5
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select count(*) from public.leer_turno_calendar('00000000-0000-0000-0000-000000770005')$$),
  '0', 'con el contexto de A no lee el turno de una fila de B');  -- 6
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select count(*) from public.leer_turno_calendar('00000000-0000-0000-0000-0000000770a1')$$),
  '0', 'una fila que no es de sincronización no devuelve el turno');  -- 7
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select count(*) from public.leer_turno_calendar('00000000-0000-0000-0000-0000000770c1')$$),
  '0', 'una fila de sincronización que ya no está pending no devuelve el turno');  -- 8
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select count(*) from public.leer_turno_calendar(gen_random_uuid())$$),
  '0', 'una fila inexistente no devuelve nada');  -- 9
select is(pg_temp.como('enviador', '',
  $$select count(*) from public.leer_turno_calendar('00000000-0000-0000-0000-000000770001')$$),
  'err 42501', 'sin contexto de tenant falla');  -- 10
select is(pg_temp.como('scheduler_job', '00000000-0000-0000-0000-000000007701',
  $$select count(*) from public.leer_turno_calendar('00000000-0000-0000-0000-000000770001')$$),
  'err 42501', 'scheduler_job no la ejecuta');  -- 11
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-000000007701',
  $$select count(*) from public.leer_turno_calendar('00000000-0000-0000-0000-000000770001')$$),
  'err 42501', 'web_reservas no la ejecuta');  -- 12

select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select to_char(inicio at time zone 'UTC', 'YYYY-MM-DD HH24:MI')
      from public.leer_turno_calendar('00000000-0000-0000-0000-000000770008')$$),
  '2030-10-01 15:00', 'con un cambio de horario pendiente devuelve el horario vigente, no el propuesto');  -- 13

-- a_limpiar: la regla de la base (turno cancelado O ficha anonimizada, en cualquier estado del turno)
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select a_limpiar::text from public.leer_turno_calendar('00000000-0000-0000-0000-000000770003')$$),
  'true', 'un turno cancelado se limpia');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select a_limpiar::text from public.leer_turno_calendar('00000000-0000-0000-0000-000000770004')$$),
  'true', 'un turno confirmado de una ficha anonimizada se limpia');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select a_limpiar::text from public.leer_turno_calendar('00000000-0000-0000-0000-000000770015')$$),
  'true', 'un turno terminado de una ficha anonimizada se limpia');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select a_limpiar::text from public.leer_turno_calendar('00000000-0000-0000-0000-000000770001')$$),
  'false', 'un turno confirmado de una ficha vigente no se limpia');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select a_limpiar::text || ':' || cliente_anonimizado::text
      from public.leer_turno_calendar('00000000-0000-0000-0000-000000770016')$$),
  'false:false', 'el turno que una unión de fichas pasó a la ficha vigente no se limpia aunque la absorbida esté anonimizada');

-- guardar_evento_calendar -----------------------------------------------------------------------------------------
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.guardar_evento_calendar('00000000-0000-0000-0000-000000770002', 0, 'evento-nuevo', null)$$),
  'true', 'guarda el id del evento del turno que nombra la fila');  -- 14
select is((select google_calendar_event_id from public.bookings where id = '00000000-0000-0000-0000-0000000077f2'),
  'evento-nuevo', 'el turno quedó con el id');  -- 15
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.guardar_evento_calendar('00000000-0000-0000-0000-000000770002', 0, 'evento-nuevo', 'evento-nuevo')$$),
  'false', 'guardar el mismo id otra vez no cambia nada');  -- 16
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.guardar_evento_calendar('00000000-0000-0000-0000-000000770002', 0, 'otro', 'evento-viejo')$$),
  'false', 'si el turno ya no tiene el id que el enviador leyó (otro lo guardó), no lo pisa');
select is((select google_calendar_event_id from public.bookings where id = '00000000-0000-0000-0000-0000000077f2'),
  'evento-nuevo', 'y el id guardado por el otro sigue como estaba');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.guardar_evento_calendar('00000000-0000-0000-0000-000000770003', 0, null, 'evento-f3')$$),
  'true', 'con NULL borra el id del evento retirado');  -- 17
select is((select google_calendar_event_id from public.bookings where id = '00000000-0000-0000-0000-0000000077f3'),
  null, 'el turno cancelado quedó sin id');  -- 18
select is((select google_calendar_event_id from public.bookings where id = '00000000-0000-0000-0000-0000000077f7'),
  'evento-f7', 'otro turno del mismo negocio que ninguna fila nombra no se toca');  -- 19
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.guardar_evento_calendar('00000000-0000-0000-0000-000000770005', 0, 'robado', 'evento-f5')$$),
  'false', 'con el contexto de A no guarda el id de un turno de B');  -- 20
select is((select google_calendar_event_id from public.bookings where id = '00000000-0000-0000-0000-0000000077f5'),
  'evento-f5', 'el turno de B sigue con su id');  -- 21
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.guardar_evento_calendar('00000000-0000-0000-0000-0000000770a1', 0, 'otro', null)$$),
  'false', 'una fila que no es de sincronización no guarda nada');  -- 22
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.guardar_evento_calendar('00000000-0000-0000-0000-0000000770c1', 0, 'otro', null)$$),
  'false', 'una fila que ya no está pending no guarda nada');  -- 23
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.guardar_evento_calendar('00000000-0000-0000-0000-000000770001', 0, '', null)$$),
  'err 22023', 'un id vacío es un parámetro inválido');  -- 24
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.guardar_evento_calendar('00000000-0000-0000-0000-000000770001', 0, repeat('a', 1025), null)$$),
  'err 22023', 'un id de más de 1024 caracteres es un parámetro inválido');  -- 25
select is(pg_temp.como('enviador', '',
  $$select public.guardar_evento_calendar('00000000-0000-0000-0000-000000770001', 0, 'x', null)$$),
  'err 42501', 'sin contexto de tenant falla');  -- 26
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000007701',
  $$select public.guardar_evento_calendar('00000000-0000-0000-0000-000000770001', 0, 'x', null)$$),
  'err 42501', 'bot_service no la ejecuta');  -- 27

-- registrar_fallo_calendar ----------------------------------------------------------------------------------------
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-000000770001', 0, 'token_vencido')$$),
  'true', 'registra la sincronización fallida');  -- 28
select is((select concat_ws('|', actor_type, entity, entity_id, metadata ->> 'estado', metadata ->> 'motivo')
             from public.audit_log
            where action = 'calendar_sync_failed' and tenant_id = '00000000-0000-0000-0000-000000007701'),
  'system|bookings|00000000-0000-0000-0000-0000000077f1|confirmed|token_vencido',
  'queda en audit_log con el actor system, el turno, su estado y el motivo');  -- 29
select is((select count(*) from public.audit_log where action = 'calendar_scrub_failed'
                                                   and tenant_id = '00000000-0000-0000-0000-000000007701'), 0::bigint,
  'sin evento a limpiar no registra una limpieza fallida');  -- 30
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-000000770003', 0, 'error_red', 'evento-f3')$$),
  'true', 'con el evento que no se pudo borrar registra también la limpieza fallida');  -- 31
select is((select concat_ws('|', actor_type, metadata ->> 'event_id', metadata ->> 'motivo', entity is null,
                             metadata ->> 'integration_id')
             from public.audit_log where action = 'calendar_scrub_failed'
                                                  and tenant_id = '00000000-0000-0000-0000-000000007701'),
  'system|evento-f3|error_red|t|00000000-0000-0000-0000-0000000077a9',
  'la limpieza fallida lleva el id del evento, el motivo y la integración para que el reintento pueda limpiarlo');  -- 32
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-000000770001', 0, 'Con Espacios y Datos')$$),
  'err 22023', 'un motivo con texto libre es un parámetro inválido');  -- 33
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-000000770005', 0, 'error_red')$$),
  'false', 'con el contexto de A no registra el fallo de una fila de B');  -- 34
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-0000000770a1', 0, 'error_red')$$),
  'false', 'una fila que no es de sincronización no registra nada');  -- 35
select is((select count(*) from public.audit_log where action in ('calendar_sync_failed', 'calendar_scrub_failed')
                                                   and tenant_id <> '00000000-0000-0000-0000-000000007701'),
  0::bigint, 'nada quedó registrado en el audit_log de otro negocio');  -- 36
select is(pg_temp.como('enviador', '',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-000000770001', 0, 'error_red')$$),
  'err 42501', 'sin contexto de tenant falla');  -- 37
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000007701',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-000000770001', 0, 'error_red')$$),
  'err 42501', 'dashboard_service no la ejecuta');  -- 38

-- inferencia con la ficha anonimizada: el evento guardado de un turno confirmado o terminado se registra
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-000000770004', 0, 'plazo_agotado', null, true)$$),
  'true', 'infiere el evento de un turno confirmado de una ficha anonimizada');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-000000770015', 0, 'plazo_agotado', null, true)$$),
  'true', 'infiere el evento de un turno terminado de una ficha anonimizada');
select is((select string_agg(metadata ->> 'event_id' || '/' || (metadata ->> 'integration_id'), ',' order by metadata ->> 'event_id')
             from public.audit_log
            where tenant_id = '00000000-0000-0000-0000-000000007701' and action = 'calendar_scrub_failed'
              and metadata ->> 'motivo' = 'plazo_agotado' and metadata ->> 'event_id' in ('evento-f4', 'evento-f15')),
  'evento-f15/00000000-0000-0000-0000-0000000077a9,evento-f4/00000000-0000-0000-0000-0000000077a9',
  'las dos limpiezas llevan el id del evento y la integración');

-- registrar_fallo_calendar cierra la fila y registra en la misma transacción
select is((select status || ':' || last_error || ':' || (processed_at is not null)::text
             from public.notification_outbox where id = '00000000-0000-0000-0000-000000770001'),
  'failed:token_vencido:true', 'cierra la fila failed con el motivo, junto con el registro');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-000000770001', 0, 'error_red')$$),
  'false', 'una fila que ya no está pending no se vuelve a registrar');
-- B no tiene Calendar conectado: un id que el turno no guardó no pudo crearse y no deja una limpieza imposible
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007702',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-000000770005', 0, 'error_red', 'evento-que-nunca-existio')$$),
  'true', 'sin Calendar conectado registra el fallo');
select is((select count(*) filter (where action = 'calendar_sync_failed') || ':'
                  || count(*) filter (where action = 'calendar_scrub_failed')
             from public.audit_log where tenant_id = '00000000-0000-0000-0000-000000007702'),
  '1:0', 'pero no deja una limpieza para un id que no pudo crearse');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007702',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-000000770009', 0, 'sin_integracion', 'evento-f5')$$),
  'true', 'el id que el turno sí guardó se registra aunque el negocio ya no tenga Calendar');
select is((select count(*) || ':' || count(*) filter (where metadata ? 'integration_id')
             from public.audit_log
            where tenant_id = '00000000-0000-0000-0000-000000007702' and action = 'calendar_scrub_failed'),
  '1:0', 'sin integración en la metadata: es un evento real de un calendario desconectado');
-- inferencia del evento (cuando el enviador no sabe en qué estado quedó el turno)
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-00000077000a', 0, 'plazo_agotado', null, true)$$),
  'true', 'infiere el evento de un turno confirmado sin evento guardado');
select is((select metadata ->> 'event_id' from public.audit_log
            where tenant_id = '00000000-0000-0000-0000-000000007701' and action = 'calendar_scrub_failed'
              and metadata ->> 'motivo' = 'plazo_agotado' and metadata ->> 'event_id' like '%f9'),
  '000000000000000000000000000077f9', 'es el id determinístico del turno (su id sin guiones)');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-00000077000b', 0, 'plazo_agotado', null, true)$$),
  'true', 'infiere el evento de un turno cancelado');
select is((select count(*) from public.audit_log
            where tenant_id = '00000000-0000-0000-0000-000000007701' and action = 'calendar_scrub_failed'
              and metadata ->> 'event_id' = 'evento-f10'),
  1::bigint, 'y es el que el turno tenía guardado');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-00000077000c', 0, 'plazo_agotado', null, true)$$),
  'true', 'registra el fallo de un turno confirmado que ya tiene su evento');
select is((select count(*) from public.audit_log
            where tenant_id = '00000000-0000-0000-0000-000000007701' and action = 'calendar_scrub_failed'
              and metadata ->> 'event_id' = 'evento-f11'),
  0::bigint, 'pero no una limpieza: el evento está al día y guardado');

-- Las tres son SECURITY DEFINER con search_path vacío y EXECUTE solo para el enviador
select is((select count(*) from pg_proc p
            where p.pronamespace = 'public'::regnamespace
              and p.proname in ('leer_turno_calendar', 'guardar_evento_calendar', 'registrar_fallo_calendar')
              and p.prosecdef
              and exists (select 1 from unnest(coalesce(p.proconfig, '{}')) c where c in ('search_path=""', 'search_path='))),
  3::bigint, 'son SECURITY DEFINER con search_path vacío');  -- 39
select is((select string_agg(distinct r.rolname, ',')
             from pg_proc p
            cross join lateral aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
            join pg_roles r on r.oid = a.grantee
            where p.pronamespace = 'public'::regnamespace
              and p.proname in ('leer_turno_calendar', 'guardar_evento_calendar', 'registrar_fallo_calendar')
              and a.privilege_type = 'EXECUTE' and a.grantee <> p.proowner),
  'enviador', 'solo el enviador las ejecuta');  -- 40
select is((select count(*) from pg_proc p
            cross join lateral aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
            where p.pronamespace = 'public'::regnamespace
              and p.proname in ('leer_turno_calendar', 'guardar_evento_calendar', 'registrar_fallo_calendar')
              and a.privilege_type = 'EXECUTE' and a.grantee = 0),
  0::bigint, 'ninguna tiene EXECUTE para PUBLIC');  -- 41

-- si registrar una fila de Calendar falla, esa fila no se cierra y las demás (y los avisos de todos) siguen su camino
create function public.zz_falla_el_registro() returns trigger language plpgsql as $$
begin
  raise exception 'falla de prueba';
end
$$;
create trigger zz_falla_el_registro before insert on public.audit_log
  for each row when (new.entity_id = '00000000-0000-0000-0000-000000007717') execute function public.zz_falla_el_registro();
insert into public.notification_outbox (id, tenant_id, destino, template, params, attempts) values
  ('00000000-0000-0000-0000-000000770017', '00000000-0000-0000-0000-000000007701', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-000000007717"}', 5),
  ('00000000-0000-0000-0000-000000770018', '00000000-0000-0000-0000-000000007701', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-000000007718"}', 5);
select ok(pg_temp.como('enviador', '', $$select count(*) from public.claim_notification_outbox(50, 300, 5)$$) ~ '^[0-9]+$',
  'el reclamo no se aborta aunque registrar una fila de Calendar falle');
select is((select status from public.notification_outbox where id = '00000000-0000-0000-0000-000000770017'),
  'pending', 'la fila cuyo registro falló no se cerró');
select is((select status from public.notification_outbox where id = '00000000-0000-0000-0000-000000770018'),
  'failed', 'otra fila de Calendar sí se dio de baja');
select is((select metadata ->> 'event_id' || '/' || (metadata ->> 'integration_id') from public.audit_log
            where action = 'calendar_scrub_failed' and metadata ->> 'event_id' = 'evento-f18'),
  'evento-f18/00000000-0000-0000-0000-0000000077a9',
  'la de la ficha anonimizada dejó su limpieza con el evento guardado y la integración');
drop trigger zz_falla_el_registro on public.audit_log;
update public.notification_outbox set next_attempt_at = now() where id = '00000000-0000-0000-0000-000000770017';
select ok(pg_temp.como('enviador', '', $$select count(*) from public.claim_notification_outbox(50, 300, 5)$$) ~ '^[0-9]+$',
  'el reclamo siguiente retoma la fila que había quedado sin cerrar');
select is((select status from public.notification_outbox where id = '00000000-0000-0000-0000-000000770017'),
  'failed', 'y la cierra con su registro');

-- calendar_scrub_debe_limpiarse: el job de purga vuelve a evaluar la regla antes de tocar un evento
-- los reclamos de arriba también tomaron esta fila: se fija su reclamo vigente para registrar con él
update public.notification_outbox set attempts = 7 where id = '00000000-0000-0000-0000-00000077001b';
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-00000077001b', 7, 'error_red', '00000000000000000000000000007719')$$),
  'true', 'un fallo final en un turno confirmado de una ficha vigente registra el evento posible');
select is((select metadata ->> 'booking_id' from public.audit_log
            where action = 'calendar_scrub_failed' and metadata ->> 'event_id' = '00000000000000000000000000007719'),
  '00000000-0000-0000-0000-000000007719', 'y la limpieza guarda el turno para reevaluar la regla');
select is(pg_temp.como('purge_job', '',
  $$select public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000000007701', '00000000000000000000000000007719')$$),
  'vigente', 'mientras el turno sigue confirmado y la ficha vigente, no se le toca el evento');
update public.bookings set status = 'cancelled' where id = '00000000-0000-0000-0000-000000007719';
select is(pg_temp.como('purge_job', '',
  $$select public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000000007701', '00000000000000000000000000007719')$$),
  'borrar', 'si después se cancela el turno, se borra el evento');
select is(pg_temp.como('purge_job', '',
  $$select public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000000007701', 'evento-f4')$$),
  'anonimizar', 'si la ficha está anonimizada, se anonimiza el evento');
do $$
begin
  perform public.audit_log_append('00000000-0000-0000-0000-000000007701', 'system', null, 'calendar_scrub_failed', null,
    null, '{"event_id": "de-la-anonimizacion", "motivo": "http_500"}'::jsonb);
  perform public.audit_log_append('00000000-0000-0000-0000-000000007701', 'system', null, 'calendar_scrub_failed', null,
    null, '{"event_id": "de-un-turno-borrado", "motivo": "http_500",
            "booking_id": "00000000-0000-0000-0000-000000007799"}'::jsonb);
end
$$;
select is(pg_temp.como('purge_job', '',
  $$select public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000000007701', 'de-la-anonimizacion')$$),
  'anonimizar', 'una limpieza sin turno en el registro (la de una anonimización) se anonimiza');
select is(pg_temp.como('purge_job', '',
  $$select public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000000007701', 'de-un-turno-borrado')$$),
  'anonimizar', 'si el turno ya no existe se anonimiza: el criterio de privacidad');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000000007701',
  $$select public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000000007701', '00000000000000000000000000007719')$$),
  'err 42501', 'solo el job de purga la ejecuta');

-- calendar_scrub_debe_limpiarse (segunda parte): idempotencia, turno terminado, aislamiento entre negocios y roles
select is(pg_temp.como('purge_job', '',
  $$select public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000000007701', '00000000000000000000000000007719')$$),
  'borrar', 'preguntar de nuevo por un turno cancelado da lo mismo (idempotente)');
update public.bookings set status = 'completed' where id = '00000000-0000-0000-0000-0000000077f4';
select is(pg_temp.como('purge_job', '',
  $$select public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000000007701', 'evento-f4')$$),
  'anonimizar', 'un turno terminado de una ficha anonimizada se anonimiza, no se borra');
select is(pg_temp.como('purge_job', '',
  $$select public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000000007702', '00000000000000000000000000007719')$$),
  'anonimizar', 'otro negocio no ve el turno cancelado de A: el evento no figura en su registro');
do $$
begin
  perform public.audit_log_append('00000000-0000-0000-0000-000000007702', 'system', null, 'calendar_scrub_failed', null,
    null, '{"event_id": "de-b-con-turno-de-a", "motivo": "http_500",
            "booking_id": "00000000-0000-0000-0000-000000007719"}'::jsonb);
end
$$;
select is(pg_temp.como('purge_job', '',
  $$select public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000000007702', 'de-b-con-turno-de-a')$$),
  'anonimizar', 'un registro de B que nombra un turno cancelado de A no lo ve: nunca borra por el estado de otro negocio');
select is(pg_temp.como('scheduler_job', '',
  $$select public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000000007701', '00000000000000000000000000007719')$$),
  'err 42501', 'el job de vencimiento no la ejecuta');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000007701',
  $$select public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000000007701', '00000000000000000000000000007719')$$),
  'err 42501', 'el dashboard no la ejecuta');
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-000000007701',
  $$select public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000000007701', '00000000000000000000000000007719')$$),
  'err 42501', 'la web de reservas no la ejecuta');

-- claim_notification_outbox: una fila de Calendar que agota los reclamos deja su registro; las demás, igual que antes
insert into public.notification_outbox (id, tenant_id, destino, template, params, attempts) values
  ('00000000-0000-0000-0000-00000077000d', '00000000-0000-0000-0000-000000007701', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-000000007712"}', 5),
  ('00000000-0000-0000-0000-00000077000e', '00000000-0000-0000-0000-000000007701', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-000000007713"}', 5),
  ('00000000-0000-0000-0000-00000077000f', '00000000-0000-0000-0000-000000007701', 'negocio',
   'aviso_negocio_reserva', '{"booking_id": "00000000-0000-0000-0000-000000007714"}', 5);
select ok(pg_temp.como('enviador', '', $$select count(*) from public.claim_notification_outbox(50, 300, 5)$$) ~ '^[0-9]+$',
  'el enviador reclama y da de baja las filas que agotaron los reclamos');
select is((select string_agg(status || ':' || last_error, ',' order by id) from public.notification_outbox
            where id in ('00000000-0000-0000-0000-00000077000d', '00000000-0000-0000-0000-00000077000e',
                         '00000000-0000-0000-0000-00000077000f')),
  'failed:intentos agotados sin confirmacion de envio,failed:intentos agotados sin confirmacion de envio,'
  || 'failed:intentos agotados sin confirmacion de envio', 'las tres pasan a failed con el mismo motivo de siempre');
select is((select count(*) from public.audit_log
            where action = 'calendar_sync_failed' and metadata ->> 'motivo' = 'reclamos_agotados'
              and entity_id in ('00000000-0000-0000-0000-000000007712', '00000000-0000-0000-0000-000000007713')),
  2::bigint, 'las dos filas de Calendar dejan calendar_sync_failed');
select is((select string_agg(metadata ->> 'event_id' || '/' || coalesce(metadata ->> 'integration_id', '-'), ',')
             from public.audit_log
            where action = 'calendar_scrub_failed' and metadata ->> 'motivo' = 'reclamos_agotados'
              and metadata ->> 'event_id' in ('00000000000000000000000000007712', 'evento-f13')),
  '00000000000000000000000000007712/00000000-0000-0000-0000-0000000077a9',
  'la cancelada sin evento deja la limpieza del id determinístico, con su integración; la confirmada con evento, ninguna');
select is((select count(*) from public.audit_log where entity_id = '00000000-0000-0000-0000-000000007714'), 0::bigint,
  'la fila que no es de Calendar no deja ningún registro: se trata igual que antes');

select * from finish();
rollback;
