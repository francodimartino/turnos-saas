-- El enviador guarda el evento de Calendar y cierra una sincronización fallida solo con el reclamo vigente de la fila
-- (§6.4): guardar_evento_calendar(p_outbox_id, p_reclamo, ...) y registrar_fallo_calendar(p_outbox_id, p_reclamo, ...).
-- El token es `attempts`, el número que suma y devuelve claim_notification_outbox en cada reclamo. Una instancia que
-- perdió el arriendo (otra reclamó la fila después) recibe false y no cambia el turno, la fila ni el audit_log.
-- Qué prueba:
--   1. con el reclamo vigente guardan el id y cierran la fila;
--   2. con un reclamo viejo (la fila se reclamó otra vez) no escriben nada;
--   3. con un reclamo del futuro, nulo o negativo no escriben (los dos últimos son parámetros inválidos);
--   4. las versiones viejas (sin el token) ya no existen y EXECUTE es solo del enviador.
begin;
select plan(34);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['enviador', 'bot_service', 'dashboard_service', 'web_reservas', 'purge_job',
                               'scheduler_job'] loop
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

insert into public.tenants (id, name, slug, status) values
  ('00000000-0000-0000-0000-000001120001', 'A', 'cal-reclamo-a', 'active'),
  ('00000000-0000-0000-0000-000001120002', 'B', 'cal-reclamo-b', 'active');
insert into public.end_customers (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000011200c1', '00000000-0000-0000-0000-000001120001', 'Ana Perez'),
  ('00000000-0000-0000-0000-0000011200c2', '00000000-0000-0000-0000-000001120002', 'Cora Diaz');
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000011200d1', '00000000-0000-0000-0000-000001120001', 'Ana'),
  ('00000000-0000-0000-0000-0000011200d2', '00000000-0000-0000-0000-000001120002', 'Beto');
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  ('00000000-0000-0000-0000-0000011200e1', '00000000-0000-0000-0000-000001120001', 'Corte', 30, 100),
  ('00000000-0000-0000-0000-0000011200e2', '00000000-0000-0000-0000-000001120002', 'Tintura', 30, 100);
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                             pending_expires_at, google_calendar_event_id) values
  ('00000000-0000-0000-0000-0000011200f1', '00000000-0000-0000-0000-000001120001',
   '00000000-0000-0000-0000-0000011200c1', '00000000-0000-0000-0000-0000011200e1',
   '00000000-0000-0000-0000-0000011200d1', tstzrange('2030-10-01 10:00+00', '2030-10-01 10:30+00'),
   'confirmed', null, null),
  ('00000000-0000-0000-0000-0000011200f2', '00000000-0000-0000-0000-000001120001',
   '00000000-0000-0000-0000-0000011200c1', '00000000-0000-0000-0000-0000011200e1',
   '00000000-0000-0000-0000-0000011200d1', tstzrange('2030-10-01 11:00+00', '2030-10-01 11:30+00'),
   'confirmed', null, null),
  ('00000000-0000-0000-0000-0000011200f3', '00000000-0000-0000-0000-000001120002',
   '00000000-0000-0000-0000-0000011200c2', '00000000-0000-0000-0000-0000011200e2',
   '00000000-0000-0000-0000-0000011200d2', tstzrange('2030-10-01 10:00+00', '2030-10-01 10:30+00'),
   'confirmed', null, null);
-- s1 y s2 de A (turnos f1 y f2) reclamadas dos veces (attempts = 2); s3 de B reclamada una vez
insert into public.notification_outbox (id, tenant_id, destino, template, params, attempts) values
  ('00000000-0000-0000-0000-000001120011', '00000000-0000-0000-0000-000001120001', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-0000011200f1"}', 2),
  ('00000000-0000-0000-0000-000001120012', '00000000-0000-0000-0000-000001120001', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-0000011200f2"}', 2),
  ('00000000-0000-0000-0000-000001120013', '00000000-0000-0000-0000-000001120002', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-0000011200f3"}', 1);

-- guardar_evento_calendar ------------------------------------------------------------------------------------------
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000001120001',
  $$select public.guardar_evento_calendar('00000000-0000-0000-0000-000001120011', 1, 'evento-lento', null)$$),
  'false', 'una instancia con un reclamo viejo no guarda el id del evento');  -- 1
select is((select google_calendar_event_id from public.bookings where id = '00000000-0000-0000-0000-0000011200f1'),
  null, 'y el turno queda como estaba');  -- 2
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000001120001',
  $$select public.guardar_evento_calendar('00000000-0000-0000-0000-000001120011', 3, 'evento-futuro', null)$$),
  'false', 'un reclamo del futuro tampoco guarda');  -- 3
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000001120001',
  $$select public.guardar_evento_calendar('00000000-0000-0000-0000-000001120011', null, 'x', null)$$),
  'err 22023', 'un reclamo nulo es un parámetro inválido');  -- 4
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000001120001',
  $$select public.guardar_evento_calendar('00000000-0000-0000-0000-000001120011', -1, 'x', null)$$),
  'err 22023', 'un reclamo negativo es un parámetro inválido');  -- 5
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000001120001',
  $$select public.guardar_evento_calendar('00000000-0000-0000-0000-000001120011', 2, 'evento-vigente', null)$$),
  'true', 'con el reclamo vigente guarda el id del evento');  -- 6
select is((select google_calendar_event_id from public.bookings where id = '00000000-0000-0000-0000-0000011200f1'),
  'evento-vigente', 'el turno quedó con el id');  -- 7
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000001120001',
  $$select public.guardar_evento_calendar('00000000-0000-0000-0000-000001120013', 1, 'robado', null)$$),
  'false', 'con el reclamo vigente pero el contexto de otro negocio no guarda el id de un turno ajeno');  -- 8
select is((select google_calendar_event_id from public.bookings where id = '00000000-0000-0000-0000-0000011200f3'),
  null, 'el turno de B sigue sin id');  -- 9

-- registrar_fallo_calendar -----------------------------------------------------------------------------------------
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000001120001',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-000001120012', 1, 'error_red')$$),
  'false', 'una instancia con un reclamo viejo no cierra la fila ni registra el fallo');  -- 10
select is((select status from public.notification_outbox where id = '00000000-0000-0000-0000-000001120012'),
  'pending', 'la fila sigue pending');  -- 11
select is((select count(*) from public.audit_log where tenant_id = '00000000-0000-0000-0000-000001120001'
                                                   and action in ('calendar_sync_failed', 'calendar_scrub_failed')),
  0::bigint, 'y no quedó ningún registro de fallo de Calendar');  -- 12
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000001120001',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-000001120012', 9, 'error_red')$$),
  'false', 'un reclamo del futuro tampoco cierra');  -- 13
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000001120001',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-000001120012', null, 'error_red')$$),
  'err 22023', 'un reclamo nulo es un parámetro inválido');  -- 14
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000001120001',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-000001120012', 2, 'error_red')$$),
  'true', 'con el reclamo vigente cierra la fila y registra el fallo');  -- 15
select is((select status from public.notification_outbox where id = '00000000-0000-0000-0000-000001120012'),
  'failed', 'la fila quedó failed');  -- 16
select is((select count(*) from public.audit_log where tenant_id = '00000000-0000-0000-0000-000001120001'
                                                   and action = 'calendar_sync_failed'),
  1::bigint, 'con su registro en audit_log');  -- 17

-- grants -----------------------------------------------------------------------------------------------------------
select hasnt_function('public', 'guardar_evento_calendar', array['uuid', 'text', 'text'],
  'la versión sin el reclamo ya no existe');  -- 18
select hasnt_function('public', 'registrar_fallo_calendar', array['uuid', 'text', 'text', 'boolean'],
  'la versión sin el reclamo ya no existe (registrar_fallo_calendar)');  -- 19
select is((select string_agg(distinct r.rolname, ',')
             from pg_proc p
            cross join lateral aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
            join pg_roles r on r.oid = a.grantee
            where p.pronamespace = 'public'::regnamespace
              and p.proname in ('guardar_evento_calendar', 'registrar_fallo_calendar')
              and a.privilege_type = 'EXECUTE' and a.grantee <> p.proowner),
  'enviador', 'solo el enviador ejecuta las dos');  -- 20
select is((select count(*) from pg_proc p
            cross join lateral aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
            where p.pronamespace = 'public'::regnamespace
              and p.proname in ('guardar_evento_calendar', 'registrar_fallo_calendar')
              and a.privilege_type = 'EXECUTE' and a.grantee = 0),
  0::bigint, 'ninguna tiene EXECUTE para PUBLIC');  -- 21
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000001120001',
  $$select public.guardar_evento_calendar('00000000-0000-0000-0000-000001120011', 2, 'x', null)$$),
  'err 42501', 'bot_service no guarda eventos');  -- 22
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000001120001',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-000001120012', 2, 'error_red')$$),
  'err 42501', 'dashboard_service no registra fallos');  -- 23
select is(pg_temp.como('enviador', '',
  $$select public.registrar_fallo_calendar('00000000-0000-0000-0000-000001120012', 2, 'error_red')$$),
  'err 42501', 'sin contexto de tenant falla');  -- 24

-- calendar_reclamo_vigente: la señal explícita del reclamo y el estado del turno aunque la fila esté cerrada ---------------------------------------------------------
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000001120001',
  $$select (public.calendar_reclamo_vigente('00000000-0000-0000-0000-000001120011', 2)).vigente$$),
  'true', 'con el reclamo vigente de una fila pending es true');  -- 25
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000001120001',
  $$select (public.calendar_reclamo_vigente('00000000-0000-0000-0000-000001120011', 1)).vigente$$),
  'false', 'con un reclamo viejo es false');  -- 26
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000001120001',
  $$select (public.calendar_reclamo_vigente('00000000-0000-0000-0000-000001120012', 2)).vigente$$),
  'false', 'una fila que ya se cerró no tiene reclamo vigente');  -- 27
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000001120002',
  $$select (public.calendar_reclamo_vigente('00000000-0000-0000-0000-000001120011', 2)).vigente$$),
  '<null>', 'con el contexto de otro negocio no devuelve nada');  -- 28
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000001120001',
  $$select (public.calendar_reclamo_vigente('00000000-0000-0000-0000-000001120012', 2)).estado$$),
  'confirmed', 'trae el estado del turno aunque la fila ya esté cerrada');  -- 29
update public.bookings set status = 'cancelled' where id = '00000000-0000-0000-0000-0000011200f2';
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000001120001',
  $$select (public.calendar_reclamo_vigente('00000000-0000-0000-0000-000001120012', 2)).a_limpiar$$),
  'true', 'y marca para limpiar el turno cancelado');  -- 30

-- registrar_sobrante_calendar: deja el evento para la limpieza diaria sin exigir el reclamo vigente y sin que el turno
-- guarde el id ni haya integración conectada (el evento recién creado cuando Calendar se desconectó)
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000001120001',
  $$select public.registrar_sobrante_calendar('00000000-0000-0000-0000-000001120012', 'evento-sin-guardar', 'reclamo_perdido')$$),
  'true', 'registra el sobrante de una fila que ya no es de esta instancia');  -- 31
select is((select count(*) from public.audit_log where action = 'calendar_scrub_failed'
                                                    and metadata ->> 'event_id' = 'evento-sin-guardar'
                                                    and metadata ->> 'booking_id' = '00000000-0000-0000-0000-0000011200f2'),
  1::bigint, 'y queda el calendar_scrub_failed con ese id aunque el turno no lo guarde ni haya integración');  -- 32
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-000001120002',
  $$select public.registrar_sobrante_calendar('00000000-0000-0000-0000-000001120012', 'evento-ajeno', 'reclamo_perdido')$$),
  'false', 'con el contexto de otro negocio no registra nada');  -- 33
select is((select count(*) from public.audit_log where metadata ->> 'event_id' = 'evento-ajeno'),
  0::bigint, 'y no deja nada en audit_log');  -- 34

select * from finish();
rollback;
