-- El evento del calendario anterior no queda huérfano y el tope de traspasos por día.
--
-- Qué prueba: el id solo se guarda si el turno sigue siendo de la persona en cuyo calendario se creó; lo anotado por un
-- traspaso no se da por resuelto porque el turno esté confirmado a nombre de otra persona; si la persona anterior
-- pierde su conexión, lo anotado pasa al retiro; y los traspasos de hoy se cuentan solo en el negocio del contexto.
begin;
select plan(12);

insert into auth.users (id, email) values ('00000000-0000-0000-0000-000001290002', 'uno.129@ejemplo.invalid');
insert into public.tenants (id, name, slug, status) values ('00000000-0000-0000-0000-000001290001', 'T', 'traspaso-129', 'active');
insert into public.professionals (id, tenant_id, name) values ('00000000-0000-0000-0000-0000012900b1', '00000000-0000-0000-0000-000001290001', 'Anterior'), ('00000000-0000-0000-0000-0000012900b2', '00000000-0000-0000-0000-000001290001', 'Nueva');
insert into public.services (id, tenant_id, name, duration_minutes, price) values ('00000000-0000-0000-0000-0000012900e1', '00000000-0000-0000-0000-000001290001', 'Corte', 30, 100);
insert into public.end_customers (id, tenant_id, phone, name) values ('00000000-0000-0000-0000-0000012900c5', '00000000-0000-0000-0000-000001290001', '+5491100012901', 'Cliente');
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                             google_calendar_event_id)
values
  ('00000000-0000-0000-0000-0000012900f1', '00000000-0000-0000-0000-000001290001', '00000000-0000-0000-0000-0000012900c5', '00000000-0000-0000-0000-0000012900e1', '00000000-0000-0000-0000-0000012900b2', tstzrange(now() + interval '1 day', now() + interval '1 day 30 minutes'), 'confirmed', null),
  ('00000000-0000-0000-0000-0000012900f2', '00000000-0000-0000-0000-000001290001', '00000000-0000-0000-0000-0000012900c5', '00000000-0000-0000-0000-0000012900e1', '00000000-0000-0000-0000-0000012900b1', tstzrange(now() + interval '2 days', now() + interval '2 days 30 minutes'), 'confirmed',
   'evento-actual');
do $$ begin perform vault.create_secret('{"refresh_token":"r"}', 'traspaso-129'); end $$;
insert into public.tenant_integrations (tenant_id, integration_type, professional_id, secret_id)
select '00000000-0000-0000-0000-000001290001', 'google_calendar', '00000000-0000-0000-0000-0000012900b1', s.id from vault.secrets s where s.name = 'traspaso-129';
insert into public.notification_outbox (id, tenant_id, destino, template, params, attempts) values
  ('00000000-0000-0000-0000-000001290011', '00000000-0000-0000-0000-000001290001', 'negocio', 'sincronizacion_calendar', jsonb_build_object('booking_id', '00000000-0000-0000-0000-0000012900f1'::uuid), 1);
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-000001290001', true);

-- Guardado del id
select is(public.guardar_evento_calendar('00000000-0000-0000-0000-000001290011', 1, 'creado-en-a', null, '00000000-0000-0000-0000-0000012900b1'), false,
  'si el turno cambió de persona no se guarda el id');
select is(public.guardar_evento_calendar('00000000-0000-0000-0000-000001290011', 1, 'creado-en-b', null, '00000000-0000-0000-0000-0000012900b2'), true,
  'con la misma persona se guarda');

-- Regla de la limpieza
select public.audit_log_append('00000000-0000-0000-0000-000001290001', 'system', null, 'calendar_scrub_pending', 'bookings', '00000000-0000-0000-0000-0000012900f1',
  jsonb_build_object('event_id', 'evento-de-a', 'booking_id', '00000000-0000-0000-0000-0000012900f1'::uuid, 'professional_id', '00000000-0000-0000-0000-0000012900b1'::uuid, 'motivo', 'traspaso'));

select public.audit_log_append('00000000-0000-0000-0000-000001290001', 'system', null, 'calendar_scrub_pending', 'bookings', '00000000-0000-0000-0000-0000012900f2',
  jsonb_build_object('event_id', 'evento-actual', 'booking_id', '00000000-0000-0000-0000-0000012900f2'::uuid, 'professional_id', '00000000-0000-0000-0000-0000012900b1'::uuid, 'motivo', 'traspaso'));

select public.audit_log_append('00000000-0000-0000-0000-000001290001', 'system', null, 'calendar_scrub_pending', 'bookings', '00000000-0000-0000-0000-0000012900f2',
  jsonb_build_object('event_id', 'evento-reemplazado', 'booking_id', '00000000-0000-0000-0000-0000012900f2'::uuid, 'professional_id', '00000000-0000-0000-0000-0000012900b1'::uuid, 'motivo', 'traspaso'));

select public.audit_log_append('00000000-0000-0000-0000-000001290001', 'system', null, 'calendar_scrub_pending', 'bookings', '00000000-0000-0000-0000-0000012900f1',
  jsonb_build_object('event_id', 'evento-por-conexion', 'booking_id', '00000000-0000-0000-0000-0000012900f1'::uuid, 'integration_id', (select id from public.tenant_integrations where tenant_id = '00000000-0000-0000-0000-000001290001')));

select is(public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000001290001', 'evento-de-a'), 'borrar',
  'confirmado a nombre de otra persona: el evento se borra');
select is(public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000001290001', 'evento-por-conexion'), 'borrar',
  'la persona del calendario también sale de la conexión anotada');
select is(public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000001290001', 'evento-actual'), 'vigente',
  'volvió a la misma persona con el mismo evento: no se toca');
select is(public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000001290001', 'evento-reemplazado'), 'borrar',
  'volvió a la misma persona con otro evento: el anterior se borra');
select ok(exists (select 1 from public.calendar_scrubs_pending_core('00000000-0000-0000-0000-000001290001', 'evento-de-a')),
  'lo anotado queda pendiente para la limpieza diaria');

-- La persona anterior pierde su conexión antes de que se borrara
update public.professionals set is_active = false where id = '00000000-0000-0000-0000-0000012900b1';
set constraints all immediate;
select ok(exists (select 1 from public.calendar_retiro_eventos where tenant_id = '00000000-0000-0000-0000-000001290001' and event_id = 'evento-de-a'),
  'lo anotado pasa al retiro de su calendario');
select ok(not exists (select 1 from public.calendar_scrubs_pending_core('00000000-0000-0000-0000-000001290001', 'evento-de-a')),
  'y deja de estar pendiente en la limpieza diaria');

-- Traspasos de hoy
select public.audit_log_append('00000000-0000-0000-0000-000001290001', 'system', null, 'booking_reassigned', 'bookings', '00000000-0000-0000-0000-0000012900f1', '{}'::jsonb)
  from generate_series(1, 5);
select is(public.traspasos_de_hoy('00000000-0000-0000-0000-0000012900f1'), 5, 'cuenta los de hoy del turno');
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-000001290099', true);
select is(public.traspasos_de_hoy('00000000-0000-0000-0000-0000012900f1'), 0, 'otro negocio no los ve');
select set_config('app.current_tenant_id', '', true);
select throws_ok($$select public.traspasos_de_hoy('00000000-0000-0000-0000-0000012900f1')$$, '42501', null,
  'sin contexto no responde');

select * from finish();
rollback;
