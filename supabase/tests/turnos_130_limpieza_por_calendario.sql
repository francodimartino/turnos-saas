-- La limpieza de eventos distingue en qué calendario está cada uno.
--
-- Qué prueba: el mismo id en dos calendarios son dos limpiezas; si el id a borrar es el vigente del turno en la persona
-- nueva (mismo Google), el vigente pasa a otro id y se encola su sincronización; resolver una conexión no cierra la
-- otra; y lo que toma un retiro, o se anota mientras dura, no queda pendiente.
begin;
select plan(14);

insert into public.tenants (id, name, slug, status) values ('00000000-0000-0000-0000-000001300001', 'T', 'limpieza-130', 'active');
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-00000130000a', '00000000-0000-0000-0000-000001300001', 'Una'), ('00000000-0000-0000-0000-00000130000b', '00000000-0000-0000-0000-000001300001', 'Dos'), ('00000000-0000-0000-0000-00000130000c', '00000000-0000-0000-0000-000001300001', 'Tres');
insert into public.services (id, tenant_id, name, duration_minutes, price) values ('00000000-0000-0000-0000-0000013000e1', '00000000-0000-0000-0000-000001300001', 'Corte', 30, 100);
insert into public.end_customers (id, tenant_id, phone, name) values ('00000000-0000-0000-0000-0000013000c5', '00000000-0000-0000-0000-000001300001', '+5491100013001', 'Cliente');
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                             google_calendar_event_id)
values
  ('00000000-0000-0000-0000-0000013000f1', '00000000-0000-0000-0000-000001300001', '00000000-0000-0000-0000-0000013000c5', '00000000-0000-0000-0000-0000013000e1', '00000000-0000-0000-0000-00000130000b', tstzrange(now() + interval '1 day', now() + interval '1 day 30 minutes'), 'confirmed',
   'compartido'),
  ('00000000-0000-0000-0000-0000013000f2', '00000000-0000-0000-0000-000001300001', '00000000-0000-0000-0000-0000013000c5', '00000000-0000-0000-0000-0000013000e1', '00000000-0000-0000-0000-00000130000c', tstzrange(now() + interval '2 days', now() + interval '2 days 30 minutes'), 'confirmed',
   'del-tercero');
do $$ begin perform vault.create_secret('{"refresh_token":"r"}', 'limpieza-130-a'); end $$;
insert into public.tenant_integrations (tenant_id, integration_type, professional_id, secret_id)
select '00000000-0000-0000-0000-000001300001', 'google_calendar', '00000000-0000-0000-0000-00000130000a', s.id from vault.secrets s where s.name = 'limpieza-130-a';
do $$ begin perform vault.create_secret('{"refresh_token":"r"}', 'limpieza-130-b'); end $$;
insert into public.tenant_integrations (tenant_id, integration_type, professional_id, secret_id)
select '00000000-0000-0000-0000-000001300001', 'google_calendar', '00000000-0000-0000-0000-00000130000b', s.id from vault.secrets s where s.name = 'limpieza-130-b';

-- Caso 1: dos perfiles sobre el mismo Google, el vigente adoptó el id viejo
select public.audit_log_append('00000000-0000-0000-0000-000001300001', 'system', null, 'calendar_scrub_pending', 'bookings', '00000000-0000-0000-0000-0000013000f1',
  jsonb_build_object('event_id', 'compartido', 'booking_id', '00000000-0000-0000-0000-0000013000f1'::uuid, 'professional_id', '00000000-0000-0000-0000-00000130000a'::uuid,
                     'integration_id', (select id from public.tenant_integrations where tenant_id = '00000000-0000-0000-0000-000001300001' and professional_id = '00000000-0000-0000-0000-00000130000a'), 'motivo', 'traspaso'));

select is(public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000001300001', 'compartido', (select id from public.tenant_integrations where tenant_id = '00000000-0000-0000-0000-000001300001' and professional_id = '00000000-0000-0000-0000-00000130000a')), 'borrar', 'se borra el anterior');
select isnt((select google_calendar_event_id from public.bookings where id = '00000000-0000-0000-0000-0000013000f1'), 'compartido',
  'el turno vigente pasa a otro id antes de que se borre ese');
select ok(exists (select 1 from public.notification_outbox where tenant_id = '00000000-0000-0000-0000-000001300001'
                   and template = 'sincronizacion_calendar' and params ->> 'booking_id' = '00000000-0000-0000-0000-0000013000f1'),
  'y se encola la sincronización que lo crea');
select is((select count(*)::int from public.calendar_scrubs_pending_core('00000000-0000-0000-0000-000001300001', 'compartido')), 2,
  'queda anotado también en la conexión de la persona nueva');

-- Caso 2: el mismo id en dos calendarios, y el turno sigue con una tercera persona
select public.audit_log_append('00000000-0000-0000-0000-000001300001', 'system', null, 'calendar_scrub_pending', 'bookings', '00000000-0000-0000-0000-0000013000f2',
  jsonb_build_object('event_id', 'repetido', 'booking_id', '00000000-0000-0000-0000-0000013000f2'::uuid, 'professional_id', '00000000-0000-0000-0000-00000130000a'::uuid,
                     'integration_id', (select id from public.tenant_integrations where tenant_id = '00000000-0000-0000-0000-000001300001' and professional_id = '00000000-0000-0000-0000-00000130000a'), 'motivo', 'traspaso'));

select public.audit_log_append('00000000-0000-0000-0000-000001300001', 'system', null, 'calendar_scrub_pending', 'bookings', '00000000-0000-0000-0000-0000013000f2',
  jsonb_build_object('event_id', 'repetido', 'booking_id', '00000000-0000-0000-0000-0000013000f2'::uuid, 'professional_id', '00000000-0000-0000-0000-00000130000b'::uuid,
                     'integration_id', (select id from public.tenant_integrations where tenant_id = '00000000-0000-0000-0000-000001300001' and professional_id = '00000000-0000-0000-0000-00000130000b'), 'motivo', 'traspaso'));

select is((select count(*)::int from public.calendar_scrubs_pending_core('00000000-0000-0000-0000-000001300001', 'repetido')), 2,
  'una anotación no tapa a la otra');
select public.record_calendar_scrub_result('00000000-0000-0000-0000-000001300001', 'repetido', true, null, (select id from public.tenant_integrations where tenant_id = '00000000-0000-0000-0000-000001300001' and professional_id = '00000000-0000-0000-0000-00000130000b'));
select is((select integration_id from public.calendar_scrubs_pending_core('00000000-0000-0000-0000-000001300001', 'repetido')), (select id from public.tenant_integrations where tenant_id = '00000000-0000-0000-0000-000001300001' and professional_id = '00000000-0000-0000-0000-00000130000a'),
  'resolver una conexión deja pendiente la otra');
select is(public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000001300001', 'repetido', (select id from public.tenant_integrations where tenant_id = '00000000-0000-0000-0000-000001300001' and professional_id = '00000000-0000-0000-0000-00000130000a')), 'borrar', 'y la otra se borra');
select public.discard_calendar_scrub('00000000-0000-0000-0000-000001300001', 'compartido', 'prueba');
select is((select count(*)::int from public.calendar_scrubs_pending_core('00000000-0000-0000-0000-000001300001', 'compartido')), 0,
  'descartar cierra todas las conexiones');

-- El retiro se lleva lo anotado, también si el evento ya estaba en él
select public.audit_log_append('00000000-0000-0000-0000-000001300001', 'system', null, 'calendar_scrub_pending', 'bookings', '00000000-0000-0000-0000-0000013000f2',
  jsonb_build_object('event_id', 'del-tercero', 'booking_id', '00000000-0000-0000-0000-0000013000f2'::uuid, 'professional_id', '00000000-0000-0000-0000-00000130000c'::uuid,
                     'integration_id', null, 'motivo', 'traspaso'));

do $$ begin perform vault.create_secret('{"refresh_token":"r"}', 'limpieza-130-c'); end $$;
insert into public.tenant_integrations (tenant_id, integration_type, professional_id, secret_id)
select '00000000-0000-0000-0000-000001300001', 'google_calendar', '00000000-0000-0000-0000-00000130000c', s.id from vault.secrets s where s.name = 'limpieza-130-c';

update public.professionals set is_active = false where id = '00000000-0000-0000-0000-00000130000c';
select ok(exists (select 1 from public.calendar_retiro_eventos where tenant_id = '00000000-0000-0000-0000-000001300001' and event_id = 'del-tercero'),
  'la baja ya tiene el evento');
set constraints all immediate;
select is((select count(*)::int from public.calendar_scrubs_pending_core('00000000-0000-0000-0000-000001300001', 'del-tercero')), 0,
  'y la limpieza anotada no queda pendiente');

-- Lo anotado mientras el retiro dura se cierra cuando termina, aunque queden eventos sin borrar
select public.audit_log_append('00000000-0000-0000-0000-000001300001', 'system', null, 'calendar_scrub_pending', 'bookings', '00000000-0000-0000-0000-0000013000f2',
  jsonb_build_object('event_id', 'tardio', 'booking_id', '00000000-0000-0000-0000-0000013000f2'::uuid, 'professional_id', '00000000-0000-0000-0000-00000130000c'::uuid,
                     'integration_id', null, 'motivo', 'traspaso'));

select is((select count(*)::int from public.calendar_scrubs_pending_core('00000000-0000-0000-0000-000001300001', 'tardio')), 1, 'pendiente mientras dura');
update public.calendar_retiros set estado = 'vencido', eventos_sin_borrar = 1 where tenant_id = '00000000-0000-0000-0000-000001300001';
select is((select count(*)::int from public.calendar_scrubs_pending_core('00000000-0000-0000-0000-000001300001', 'tardio')), 0, 'cerrado al terminar');

-- La baja de una persona no da por hecha la limpieza de otra con el mismo id
select public.audit_log_append('00000000-0000-0000-0000-000001300001', 'system', null, 'calendar_scrub_pending', 'bookings', '00000000-0000-0000-0000-0000013000f1',
  jsonb_build_object('event_id', 'de-dos', 'booking_id', '00000000-0000-0000-0000-0000013000f1'::uuid, 'professional_id', p,
                     'integration_id', (select id from public.tenant_integrations where tenant_id = '00000000-0000-0000-0000-000001300001' and professional_id = p), 'motivo', 'traspaso'))
  from unnest(array['00000000-0000-0000-0000-00000130000a', '00000000-0000-0000-0000-00000130000b']::uuid[]) as p;
update public.professionals set is_active = false where id = '00000000-0000-0000-0000-00000130000a';
select is((select array_agg(integration_id) from public.calendar_scrubs_pending_core('00000000-0000-0000-0000-000001300001', 'de-dos')),
  (select array_agg(id) from public.tenant_integrations where tenant_id = '00000000-0000-0000-0000-000001300001' and professional_id = '00000000-0000-0000-0000-00000130000b'),
  'la de la otra conexion sigue pendiente');

-- Si el turno guarda el id que la baja acaba de borrar (mismo Google), se encola su reposicion
delete from public.notification_outbox where tenant_id = '00000000-0000-0000-0000-000001300001';
update public.bookings set google_calendar_event_id = 'de-dos' where id = '00000000-0000-0000-0000-0000013000f1';
do $$ begin perform set_config('app.current_tenant_id', '00000000-0000-0000-0000-000001300001', true); end $$;
do $$ begin
  perform public.marcar_evento_retirado(r.id, r.intentos, 'de-dos') from public.calendar_retiros r
    where r.tenant_id = '00000000-0000-0000-0000-000001300001' and r.estado = 'pendiente';
end $$;
select ok(exists (select 1 from public.notification_outbox where tenant_id = '00000000-0000-0000-0000-000001300001'
                   and template = 'sincronizacion_calendar' and params ->> 'booking_id' = '00000000-0000-0000-0000-0000013000f1'),
  'y se encola la sincronizacion que lo repone');

select * from finish();
rollback;
