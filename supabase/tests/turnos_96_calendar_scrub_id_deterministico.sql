-- calendar_scrub_targets: los turnos sin id de evento guardado entran con su id determinístico (el id del turno sin
-- guiones, el mismo con el que se crea el evento), para que la limpieza de la anonimización y de la purga los pruebe en
-- Google aunque el id no se haya llegado a guardar.
--
-- Qué prueba (con calendar_scrub_targets_core, que recibe el actor ya decidido; lo que depende de session_user se
-- prueba con conexiones reales en tests/integracion/test_calendar_scrub_id_deterministico.py):
--   1. turno con id guardado: sale ese id, no el determinístico;
--   2. turno sin id guardado (confirmado, cancelado, completado, de una ficha ya anonimizada): sale el determinístico;
--   3. el turno pendiente no sale (nunca llega a Calendar) y el de otro negocio tampoco;
--   4. sin duplicados, aunque dos turnos compartan el mismo id guardado;
--   5. el profesional que tuvo conexión de Calendar y la perdió: el id sale con integration_id nulo, que es lo que el
--      llamador registra como evento sobrante pendiente de limpieza;
--   6. con el id de una ficha solo salen los turnos de esa ficha;
--   7. aislamiento y rechazos por rol, y que la función de lógica siga sin EXECUTE para ningún rol de la app.
begin;
select plan(24);

insert into public.tenants (id, name, slug, status) values
  ('00000000-0000-0000-0000-0000000096a1', 'A', 'calscrub-a', 'active'),
  ('00000000-0000-0000-0000-0000000096a2', 'B', 'calscrub-b', 'active');
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000000096b1', '00000000-0000-0000-0000-0000000096a1', 'Con Calendar'),
  ('00000000-0000-0000-0000-0000000096b2', '00000000-0000-0000-0000-0000000096a1', 'Calendar desconectado'),
  ('00000000-0000-0000-0000-0000000096b3', '00000000-0000-0000-0000-0000000096a2', 'De B');
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  ('00000000-0000-0000-0000-0000000096e1', '00000000-0000-0000-0000-0000000096a1', 'Corte A', 30, 100),
  ('00000000-0000-0000-0000-0000000096e2', '00000000-0000-0000-0000-0000000096a2', 'Corte B', 30, 100);
insert into public.end_customers (id, tenant_id, phone, name) values
  ('00000000-0000-0000-0000-0000000096c1', '00000000-0000-0000-0000-0000000096a1', '+5491100009601', 'Cliente uno'),
  ('00000000-0000-0000-0000-0000000096c2', '00000000-0000-0000-0000-0000000096a1', '+5491100009602', 'Cliente dos'),
  ('00000000-0000-0000-0000-0000000096c3', '00000000-0000-0000-0000-0000000096a2', '+5491100009603', 'Cliente de B');
insert into public.tenant_integrations (id, tenant_id, integration_type, professional_id) values
  ('00000000-0000-0000-0000-0000000096f1', '00000000-0000-0000-0000-0000000096a1', 'google_calendar', '00000000-0000-0000-0000-0000000096b1'),
  ('00000000-0000-0000-0000-0000000096f3', '00000000-0000-0000-0000-0000000096a2', 'google_calendar', '00000000-0000-0000-0000-0000000096b3');
-- El segundo profesional conectó Calendar y después la perdió: el registro de conexiones lo recuerda (turnos_98)
insert into public.tenant_integrations (id, tenant_id, integration_type, professional_id) values
  ('00000000-0000-0000-0000-0000000096f2', '00000000-0000-0000-0000-0000000096a1', 'google_calendar', '00000000-0000-0000-0000-0000000096b2');
delete from public.tenant_integrations where id = '00000000-0000-0000-0000-0000000096f2';

-- Cliente uno (profesional con Calendar salvo el 405):
--   401 confirmado con id guardado            402 confirmado sin id          403 cancelado sin id
--   404 cancelado con id guardado             405 confirmado sin id, profesional sin conexión
--   407 pendiente sin id (no llega a Calendar) 408 completado sin id         409 confirmado con el MISMO id guardado que el 401
-- Cliente dos: 406 confirmado sin id (la ficha se anonimiza después). Negocio B: 411 confirmado sin id y 412 con id guardado.
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status, pending_expires_at, google_calendar_event_id) values
  ('00000000-0000-0000-0000-000000009601', '00000000-0000-0000-0000-0000000096a1', '00000000-0000-0000-0000-0000000096c1', '00000000-0000-0000-0000-0000000096e1', '00000000-0000-0000-0000-0000000096b1', tstzrange('2030-10-01 10:00+00', '2030-10-01 10:30+00'), 'confirmed', null, 'evt-guardado-1'),
  ('00000000-0000-0000-0000-000000009602', '00000000-0000-0000-0000-0000000096a1', '00000000-0000-0000-0000-0000000096c1', '00000000-0000-0000-0000-0000000096e1', '00000000-0000-0000-0000-0000000096b1', tstzrange('2030-10-02 10:00+00', '2030-10-02 10:30+00'), 'confirmed', null, null),
  ('00000000-0000-0000-0000-000000009603', '00000000-0000-0000-0000-0000000096a1', '00000000-0000-0000-0000-0000000096c1', '00000000-0000-0000-0000-0000000096e1', '00000000-0000-0000-0000-0000000096b1', tstzrange('2030-10-03 10:00+00', '2030-10-03 10:30+00'), 'cancelled', null, null),
  ('00000000-0000-0000-0000-000000009604', '00000000-0000-0000-0000-0000000096a1', '00000000-0000-0000-0000-0000000096c1', '00000000-0000-0000-0000-0000000096e1', '00000000-0000-0000-0000-0000000096b1', tstzrange('2030-10-04 10:00+00', '2030-10-04 10:30+00'), 'cancelled', null, 'evt-cancelado-4'),
  ('00000000-0000-0000-0000-000000009605', '00000000-0000-0000-0000-0000000096a1', '00000000-0000-0000-0000-0000000096c1', '00000000-0000-0000-0000-0000000096e1', '00000000-0000-0000-0000-0000000096b2', tstzrange('2030-10-05 10:00+00', '2030-10-05 10:30+00'), 'confirmed', null, null),
  ('00000000-0000-0000-0000-000000009606', '00000000-0000-0000-0000-0000000096a1', '00000000-0000-0000-0000-0000000096c2', '00000000-0000-0000-0000-0000000096e1', '00000000-0000-0000-0000-0000000096b1', tstzrange('2030-10-06 10:00+00', '2030-10-06 10:30+00'), 'confirmed', null, null),
  ('00000000-0000-0000-0000-000000009607', '00000000-0000-0000-0000-0000000096a1', '00000000-0000-0000-0000-0000000096c1', '00000000-0000-0000-0000-0000000096e1', '00000000-0000-0000-0000-0000000096b1', tstzrange('2030-10-07 10:00+00', '2030-10-07 10:30+00'), 'pending', '2030-10-06 10:00+00', null),
  ('00000000-0000-0000-0000-000000009608', '00000000-0000-0000-0000-0000000096a1', '00000000-0000-0000-0000-0000000096c1', '00000000-0000-0000-0000-0000000096e1', '00000000-0000-0000-0000-0000000096b1', tstzrange('2020-01-08 10:00+00', '2020-01-08 10:30+00'), 'completed', null, null),
  ('00000000-0000-0000-0000-000000009609', '00000000-0000-0000-0000-0000000096a1', '00000000-0000-0000-0000-0000000096c1', '00000000-0000-0000-0000-0000000096e1', '00000000-0000-0000-0000-0000000096b1', tstzrange('2030-10-09 10:00+00', '2030-10-09 10:30+00'), 'confirmed', null, 'evt-guardado-1'),
  ('00000000-0000-0000-0000-000000009611', '00000000-0000-0000-0000-0000000096a2', '00000000-0000-0000-0000-0000000096c3', '00000000-0000-0000-0000-0000000096e2', '00000000-0000-0000-0000-0000000096b3', tstzrange('2030-10-11 10:00+00', '2030-10-11 10:30+00'), 'confirmed', null, null),
  ('00000000-0000-0000-0000-000000009612', '00000000-0000-0000-0000-0000000096a2', '00000000-0000-0000-0000-0000000096c3', '00000000-0000-0000-0000-0000000096e2', '00000000-0000-0000-0000-0000000096b3', tstzrange('2030-10-12 10:00+00', '2030-10-12 10:30+00'), 'confirmed', null, 'evt-guardado-b');

-- La ficha del cliente dos ya está anonimizada
update public.end_customers set deleted_at = now() where id = '00000000-0000-0000-0000-0000000096c2';

select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000096a1', true);

-- ---------------------------------------------------------------------------
-- Todo el negocio A: exactamente estos eventos, sin duplicados
-- ---------------------------------------------------------------------------
select is((select string_agg(t.google_calendar_event_id, ',' order by t.google_calendar_event_id collate "C")  -- 1
             from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a1', null, 'staff') t),
  '00000000000000000000000000009602,00000000000000000000000000009603,00000000000000000000000000009605,'
  || '00000000000000000000000000009606,00000000000000000000000000009608,evt-cancelado-4,evt-guardado-1',
  'sin id guardado sale el determinístico (confirmado, cancelado, completado, ficha anonimizada, sin conexión); con id guardado, ese id');
select is((select count(*) from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a1', null, 'staff')),  -- 2
  7::bigint, 'dos turnos con el mismo id guardado dan una sola fila, y el pendiente no suma');
select is((select count(*) from (select distinct t.integration_id, t.google_calendar_event_id
                                    from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a1', null, 'staff') t) d),  -- 3
  7::bigint, 'ninguna fila se repite');

select is((select count(*) from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a1', null, 'staff') t  -- 4
            where t.google_calendar_event_id = 'evt-guardado-1'),
  1::bigint, 'el turno con id guardado sale una vez con ese id');
select is((select count(*) from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a1', null, 'staff') t  -- 5
            where t.google_calendar_event_id = '00000000000000000000000000009601'),
  0::bigint, 'el turno con id guardado no suma además su id determinístico');
select is((select t.google_calendar_event_id from public.calendar_scrub_targets_core(  -- 6
              '00000000-0000-0000-0000-0000000096a1', null, 'staff') t
            where t.google_calendar_event_id = replace('00000000-0000-0000-0000-000000009602', '-', '')),
  '00000000000000000000000000009602', 'el determinístico es el id del turno sin guiones, en minúsculas');
select is((select count(*) from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a1', null, 'staff') t  -- 7
            where t.google_calendar_event_id = '00000000000000000000000000009607'),
  0::bigint, 'el turno pendiente sin id no se prueba: nunca llegó a Calendar');
select is((select count(*) from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a1', null, 'staff') t  -- 8
            where t.google_calendar_event_id in ('00000000000000000000000000009603', 'evt-cancelado-4')),
  2::bigint, 'los turnos cancelados entran, con id guardado o sin él');
select is((select count(*) from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a1', null, 'staff') t  -- 9
            where t.google_calendar_event_id = '00000000000000000000000000009606'),
  1::bigint, 'el turno de una ficha ya anonimizada entra');

-- ---------------------------------------------------------------------------
-- La conexión de Calendar del profesional desapareció
-- ---------------------------------------------------------------------------
select is((select count(*) from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a1', null, 'staff') t  -- 10
            where t.google_calendar_event_id = '00000000000000000000000000009605' and t.integration_id is null),
  1::bigint, 'sin conexión de Calendar el turno sale con integration_id nulo: queda como evento sobrante pendiente de limpieza');
select is((select count(*) from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a1', null, 'staff') t  -- 11
            where t.google_calendar_event_id <> '00000000000000000000000000009605' and t.integration_id is null),
  0::bigint, 'los demás salen con la integración de su profesional');
select is((select t.integration_id from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a1', null, 'staff') t  -- 12
            where t.google_calendar_event_id = '00000000000000000000000000009602'),
  '00000000-0000-0000-0000-0000000096f1'::uuid, 'el determinístico viaja con la integración del profesional del turno');

-- ---------------------------------------------------------------------------
-- Con el id de una ficha
-- ---------------------------------------------------------------------------
select is((select string_agg(t.google_calendar_event_id, ',' order by t.google_calendar_event_id collate "C")  -- 13
             from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a1',
                                                     '00000000-0000-0000-0000-0000000096c2', 'staff') t),
  '00000000000000000000000000009606', 'con end_customer_id solo salen los turnos de esa ficha (la ya anonimizada)');
select is((select count(*) from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a1',  -- 14
                                                                    '00000000-0000-0000-0000-0000000096c1', 'bot')),
  6::bigint, 'el borrado de mis datos de la ficha uno trae sus seis eventos distintos');
select is((select count(*) from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a1',  -- 15
                                                                    '00000000-0000-0000-0000-0000000096c3', 'staff')),
  0::bigint, 'una ficha de otro negocio no devuelve nada');

-- ---------------------------------------------------------------------------
-- Aislamiento entre negocios y rechazos
-- ---------------------------------------------------------------------------
select throws_ok(  -- 16
  $$select * from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a2', null, 'staff')$$,
  '42501', null, 'con el contexto de A no se piden los eventos de B');
select is((select count(*) from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a1', null, 'staff') t  -- 17
            where t.google_calendar_event_id in ('00000000000000000000000000009611', 'evt-guardado-b')),
  0::bigint, 'los turnos de B, con o sin id guardado, no salen en el resultado de A');
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000096a2', true);
select is((select string_agg(t.google_calendar_event_id, ',' order by t.google_calendar_event_id collate "C")  -- 18
             from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a2', null, 'bot') t),
  '00000000000000000000000000009611,evt-guardado-b', 'con el contexto de B salen solo los de B');
select throws_ok(  -- 19
  $$select * from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a1', null, 'bot')$$,
  '42501', null, 'con el contexto de B no se piden los eventos de A');
select set_config('app.current_tenant_id', '', true);
select throws_ok(  -- 20
  $$select * from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000096a1', null, 'staff')$$,
  '42501', null, 'sin contexto de negocio se rechaza');

-- ---------------------------------------------------------------------------
-- Prueba negativa por rol
-- ---------------------------------------------------------------------------
select is((select string_agg(r, ',' order by r) from unnest(array['anon', 'authenticated', 'service_role', 'scheduler_job',
            'platform_admin_readonly', 'web_reservas', 'enviador']) r
            where has_function_privilege(r, 'public.calendar_scrub_targets(uuid, uuid)', 'execute')),
  null, 'ni los roles de la API ni los de lectura, web o enviador ejecutan calendar_scrub_targets');  -- 21
select is((select string_agg(r.rolname::text, ',' order by r.rolname) from pg_roles r
            where r.rolname in ('bot_service', 'dashboard_service', 'platform_admin', 'purge_job')
              and has_function_privilege(r.rolname, 'public.calendar_scrub_targets(uuid, uuid)', 'execute')),
  'bot_service,dashboard_service,platform_admin,purge_job', 'los cuatro roles previstos siguen con EXECUTE');  -- 22
select is((select string_agg(r.rolname::text, ',') from pg_roles r  -- 23
            where r.rolname in ('bot_service', 'dashboard_service', 'platform_admin', 'purge_job', 'anon', 'authenticated',
                                'service_role', 'enviador', 'web_reservas')
              and has_function_privilege(r.rolname, 'public.calendar_scrub_targets_core(uuid, uuid, text)', 'execute')),
  null, 'la función de lógica sigue sin EXECUTE para ningún rol de la aplicación');
select throws_ok(  -- 24
  $$select * from public.calendar_scrub_targets('00000000-0000-0000-0000-0000000096a1', null)$$,
  '42501', null, 'la función pública rechaza un session_user que no es de aplicación');

select * from finish();
rollback;
