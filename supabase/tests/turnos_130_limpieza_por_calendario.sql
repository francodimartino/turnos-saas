-- La limpieza de eventos distingue en qué calendario está cada uno.
--
-- Qué prueba: el mismo id en dos calendarios son dos limpiezas; si el id a borrar es el vigente del turno en la persona
-- nueva (mismo Google), el vigente pasa a otro id y se encola su sincronización; resolver una conexión no cierra la
-- otra; descartar una conexión tampoco; y lo que toma un retiro, o se anota mientras dura, no queda pendiente.
begin;
select plan(23);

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
  'descartar sin indicar la conexión cierra todas');

-- Descartar por conexión
create function pg_temp.conexion(p_persona text) returns uuid language sql as $$
  select id from public.tenant_integrations
   where tenant_id = '00000000-0000-0000-0000-000001300001'
     and professional_id = ('00000000-0000-0000-0000-00000130000' || p_persona)::uuid
$$;
create function pg_temp.anotar(p_evento text, p_persona text, p_conexion uuid) returns void language sql as $$
  select public.audit_log_append('00000000-0000-0000-0000-000001300001', 'system', null, 'calendar_scrub_pending',
    'bookings', '00000000-0000-0000-0000-0000013000f2',
    jsonb_build_object('event_id', p_evento, 'booking_id', '00000000-0000-0000-0000-0000013000f2'::uuid,
      'professional_id', ('00000000-0000-0000-0000-00000130000' || p_persona)::uuid,
      'integration_id', p_conexion, 'motivo', 'traspaso'))
$$;
create function pg_temp.pendientes(p_evento text) returns text language sql as $$
  select coalesce(string_agg(coalesce(integration_id::text, 'sin'), ',' order by integration_id::text nulls first), '')
    from public.calendar_scrubs_pending_core('00000000-0000-0000-0000-000001300001', p_evento)
$$;
create function pg_temp.descartar(p_evento text, p_conexion uuid) returns void language sql as $$
  select public.discard_calendar_scrub('00000000-0000-0000-0000-000001300001', p_evento, 'prueba', p_conexion, true)
$$;

do $$ begin
  perform pg_temp.anotar('por-conexion', 'a', pg_temp.conexion('a'));
  perform pg_temp.anotar('por-conexion', 'b', pg_temp.conexion('b'));
  perform pg_temp.descartar('por-conexion', pg_temp.conexion('a'));
end $$;
select is(pg_temp.pendientes('por-conexion'), pg_temp.conexion('b')::text, 'descartar una conexión deja la otra');
select throws_ok($$select pg_temp.descartar('por-conexion', pg_temp.conexion('a'))$$, 'P0002', null,
  'y la descartada no se descarta dos veces');
do $$ begin perform pg_temp.descartar('por-conexion', pg_temp.conexion('b')); end $$;
select is(pg_temp.pendientes('por-conexion'), '', 'la otra se descarta aparte');

do $$ begin
  perform pg_temp.anotar('sin-conexion', 'c', null);
  perform pg_temp.anotar('sin-conexion', 'a', pg_temp.conexion('a'));
  perform pg_temp.descartar('sin-conexion', null);
end $$;
select is(pg_temp.pendientes('sin-conexion'), pg_temp.conexion('a')::text,
  'descartar la que no tiene conexión no tapa la de un calendario conocido');

-- Una anotación sin conexión de un evento que guarda el turno de Dos se cuenta en su conexión, y se va con ella.
update public.bookings set google_calendar_event_id = 'plegado' where id = '00000000-0000-0000-0000-0000013000f1';
do $$ begin
  perform pg_temp.anotar('plegado', 'c', null);
  perform pg_temp.anotar('plegado', 'a', pg_temp.conexion('a'));
  perform pg_temp.descartar('plegado', pg_temp.conexion('b'));
end $$;
select is(pg_temp.pendientes('plegado'), pg_temp.conexion('a')::text,
  'descartar una conexión se lleva lo anotado sin conexión que se contaba en ella');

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


-- Borrar un id vigente le pone otro solo a un turno confirmado, futuro y de alguien con calendario conectado.
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-00000130000d', '00000000-0000-0000-0000-000001300001', 'Sin calendario'),
  ('00000000-0000-0000-0000-00000130000e', '00000000-0000-0000-0000-000001300001', 'Otro calendario');
insert into public.tenant_integrations (tenant_id, integration_type, professional_id)
values ('00000000-0000-0000-0000-000001300001', 'google_calendar', '00000000-0000-0000-0000-00000130000e');
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                             google_calendar_event_id)
select ('00000000-0000-0000-0000-0000013000f' || v.n)::uuid, '00000000-0000-0000-0000-000001300001',
       '00000000-0000-0000-0000-0000013000c5', '00000000-0000-0000-0000-0000013000e1',
       ('00000000-0000-0000-0000-00000130000' || v.p)::uuid,
       tstzrange(now() + make_interval(days => v.dias), now() + make_interval(days => v.dias, mins => 30)),
       v.estado, v.evento
  from (values (3, 'b', -10, 'confirmed', 'ya-pasado'), (4, 'b', 10, 'cancelled', 'anulado'),
               (5, 'd', 11, 'confirmed', 'sin-calendario')) v(n, p, dias, estado, evento);
do $$ begin
  perform public.audit_log_append('00000000-0000-0000-0000-000001300001', 'system', null, 'calendar_scrub_pending',
    'bookings', b.id, jsonb_build_object('event_id', b.google_calendar_event_id, 'booking_id', b.id,
      'professional_id', b.professional_id, 'integration_id', pg_temp.conexion('e'), 'motivo', 'traspaso'))
    from public.bookings b
   where b.google_calendar_event_id in ('ya-pasado', 'anulado', 'sin-calendario');
end $$;
select is(public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000001300001', 'ya-pasado',
  pg_temp.conexion('e')), 'borrar', 'turno pasado: se borra el id');
select is(public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000001300001', 'anulado',
  pg_temp.conexion('e')), 'borrar', 'turno cancelado: se borra el id');
select is(public.calendar_scrub_debe_limpiarse('00000000-0000-0000-0000-000001300001', 'sin-calendario',
  pg_temp.conexion('e')), 'borrar', 'persona sin calendario: se borra el id');
select set_eq(
  $$select google_calendar_event_id from public.bookings where id in
      ('00000000-0000-0000-0000-0000013000f3', '00000000-0000-0000-0000-0000013000f4',
       '00000000-0000-0000-0000-0000013000f5')$$,
  $$values ('ya-pasado'), ('anulado'), ('sin-calendario')$$,
  'y ninguno de esos turnos cambia de id');
select * from finish();
rollback;
