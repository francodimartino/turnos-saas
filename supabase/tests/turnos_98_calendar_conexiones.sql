-- Registro permanente de que un profesional tuvo conexión de Calendar (tabla calendar_conexiones, alimentada por
-- disparadores sobre tenant_integrations) y su uso en calendar_scrub_targets_core: un profesional que nunca conectó
-- Calendar no genera un evento sobrante falso; el que conectó y perdió la conexión sí.
--
-- Qué prueba:
--   1. la tabla guarda solo ids y fechas (sin tokens ni datos de Google), con RLS, FORCE y la policy de aislamiento;
--   2. los disparadores: conectar registra, desconectar marca la fecha, reconectar la limpia sin duplicar la fila, una
--      integración que no es de Calendar no registra nada, y el contexto de negocio de quien escribe queda como estaba;
--   3. calendar_scrub_targets_core: profesional que nunca conectó (sin filas), que sigue conectado, que desconectó
--      (integration_id nulo), que reconectó, de otro negocio y sin duplicados;
--   4. aislamiento entre dos negocios con un rol real de la aplicación y prueba negativa por rol (ninguno tiene
--      privilegios sobre la tabla ni EXECUTE sobre el disparador).
begin;
select plan(38);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['bot_service', 'dashboard_service', 'platform_admin', 'purge_job', 'scheduler_job',
                               'web_reservas', 'enviador'] loop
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
    if lower(left(ltrim(p_sql), 6)) = 'select' then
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

insert into public.tenants (id, name, slug, status) values
  ('00000000-0000-0000-0000-0000000098a1', 'A', 'calconex-a', 'active'),
  ('00000000-0000-0000-0000-0000000098a2', 'B', 'calconex-b', 'active');
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000000098b1', '00000000-0000-0000-0000-0000000098a1', 'A nunca conectó'),
  ('00000000-0000-0000-0000-0000000098b2', '00000000-0000-0000-0000-0000000098a1', 'A conectado'),
  ('00000000-0000-0000-0000-0000000098b3', '00000000-0000-0000-0000-0000000098a1', 'A desconectó'),
  ('00000000-0000-0000-0000-0000000098b4', '00000000-0000-0000-0000-0000000098a1', 'A reconectó'),
  ('00000000-0000-0000-0000-0000000098b5', '00000000-0000-0000-0000-0000000098a2', 'B desconectó'),
  ('00000000-0000-0000-0000-0000000098b6', '00000000-0000-0000-0000-0000000098a2', 'B nunca conectó'),
  ('00000000-0000-0000-0000-0000000098b7', '00000000-0000-0000-0000-0000000098a2', 'B para el contexto');
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  ('00000000-0000-0000-0000-0000000098e1', '00000000-0000-0000-0000-0000000098a1', 'Corte A', 30, 100),
  ('00000000-0000-0000-0000-0000000098e2', '00000000-0000-0000-0000-0000000098a2', 'Corte B', 30, 100);
insert into public.end_customers (id, tenant_id, phone, name) values
  ('00000000-0000-0000-0000-0000000098c1', '00000000-0000-0000-0000-0000000098a1', '+5491100009801', 'Cliente A'),
  ('00000000-0000-0000-0000-0000000098c2', '00000000-0000-0000-0000-0000000098a2', '+5491100009802', 'Cliente B');

-- Conexiones y desconexiones (sin contexto de negocio: el disparador fija el del negocio de la fila)
insert into public.tenant_integrations (id, tenant_id, integration_type, professional_id) values
  ('00000000-0000-0000-0000-0000000098f2', '00000000-0000-0000-0000-0000000098a1', 'google_calendar', '00000000-0000-0000-0000-0000000098b2'),
  ('00000000-0000-0000-0000-0000000098f3', '00000000-0000-0000-0000-0000000098a1', 'google_calendar', '00000000-0000-0000-0000-0000000098b3'),
  ('00000000-0000-0000-0000-0000000098f4', '00000000-0000-0000-0000-0000000098a1', 'google_calendar', '00000000-0000-0000-0000-0000000098b4'),
  ('00000000-0000-0000-0000-0000000098f5', '00000000-0000-0000-0000-0000000098a2', 'google_calendar', '00000000-0000-0000-0000-0000000098b5');
delete from public.tenant_integrations where id = '00000000-0000-0000-0000-0000000098f3';
delete from public.tenant_integrations where id = '00000000-0000-0000-0000-0000000098f4';
insert into public.tenant_integrations (id, tenant_id, integration_type, professional_id) values
  ('00000000-0000-0000-0000-0000000098f6', '00000000-0000-0000-0000-0000000098a1', 'google_calendar', '00000000-0000-0000-0000-0000000098b4');
delete from public.tenant_integrations where id = '00000000-0000-0000-0000-0000000098f5';
-- Una integración del negocio que no es de Calendar no registra nada
insert into public.tenant_integrations (id, tenant_id, integration_type) values
  ('00000000-0000-0000-0000-0000000098f9', '00000000-0000-0000-0000-0000000098a1', 'mercadopago');

-- Turnos confirmados sin id de evento (salvo los que se indican):
--   9801 de quien nunca conectó   9802 conectado   9803 desconectó   9804 reconectó
--   9805 y 9806 desconectó, con el MISMO id guardado   9807 de quien nunca conectó pero con id guardado
--   9811 de B desconectó   9812 de B nunca conectó
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status, pending_expires_at, google_calendar_event_id) values
  ('00000000-0000-0000-0000-000000009801', '00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-0000000098c1', '00000000-0000-0000-0000-0000000098e1', '00000000-0000-0000-0000-0000000098b1', tstzrange('2030-10-01 10:00+00', '2030-10-01 10:30+00'), 'confirmed', null, null),
  ('00000000-0000-0000-0000-000000009802', '00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-0000000098c1', '00000000-0000-0000-0000-0000000098e1', '00000000-0000-0000-0000-0000000098b2', tstzrange('2030-10-02 10:00+00', '2030-10-02 10:30+00'), 'confirmed', null, null),
  ('00000000-0000-0000-0000-000000009803', '00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-0000000098c1', '00000000-0000-0000-0000-0000000098e1', '00000000-0000-0000-0000-0000000098b3', tstzrange('2030-10-03 10:00+00', '2030-10-03 10:30+00'), 'confirmed', null, null),
  ('00000000-0000-0000-0000-000000009804', '00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-0000000098c1', '00000000-0000-0000-0000-0000000098e1', '00000000-0000-0000-0000-0000000098b4', tstzrange('2030-10-04 10:00+00', '2030-10-04 10:30+00'), 'confirmed', null, null),
  ('00000000-0000-0000-0000-000000009805', '00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-0000000098c1', '00000000-0000-0000-0000-0000000098e1', '00000000-0000-0000-0000-0000000098b3', tstzrange('2030-10-05 10:00+00', '2030-10-05 10:30+00'), 'confirmed', null, 'evt-b3'),
  ('00000000-0000-0000-0000-000000009806', '00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-0000000098c1', '00000000-0000-0000-0000-0000000098e1', '00000000-0000-0000-0000-0000000098b3', tstzrange('2030-10-06 10:00+00', '2030-10-06 10:30+00'), 'confirmed', null, 'evt-b3'),
  ('00000000-0000-0000-0000-000000009807', '00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-0000000098c1', '00000000-0000-0000-0000-0000000098e1', '00000000-0000-0000-0000-0000000098b1', tstzrange('2030-10-07 10:00+00', '2030-10-07 10:30+00'), 'confirmed', null, 'evt-b1-guardado'),
  ('00000000-0000-0000-0000-000000009811', '00000000-0000-0000-0000-0000000098a2', '00000000-0000-0000-0000-0000000098c2', '00000000-0000-0000-0000-0000000098e2', '00000000-0000-0000-0000-0000000098b5', tstzrange('2030-10-11 10:00+00', '2030-10-11 10:30+00'), 'confirmed', null, null),
  ('00000000-0000-0000-0000-000000009812', '00000000-0000-0000-0000-0000000098a2', '00000000-0000-0000-0000-0000000098c2', '00000000-0000-0000-0000-0000000098e2', '00000000-0000-0000-0000-0000000098b6', tstzrange('2030-10-12 10:00+00', '2030-10-12 10:30+00'), 'confirmed', null, null);

-- ---------------------------------------------------------------------------
-- La tabla y el disparador existen con la forma esperada
-- ---------------------------------------------------------------------------
select has_table('public', 'calendar_conexiones', 'existe la tabla del registro de conexiones de Calendar');  -- 1
select is((select array_agg(column_name::text order by ordinal_position)  -- 2
             from information_schema.columns
            where table_schema = 'public' and table_name = 'calendar_conexiones'),
  array['tenant_id', 'professional_id', 'primera_conexion_at', 'ultima_conexion_at', 'desconectada_at'],
  'la tabla guarda negocio, profesional y fechas, y nada más (ni tokens ni datos de Google)');
select is((select array_agg(a.attname::text order by k.ord)  -- 3
             from pg_constraint c
             cross join lateral unnest(c.conkey) with ordinality as k(attnum, ord)
             join pg_attribute a on a.attrelid = c.conrelid and a.attnum = k.attnum
            where c.conrelid = 'public.calendar_conexiones'::regclass and c.contype = 'p'),
  array['tenant_id', 'professional_id'], 'una sola fila por (negocio, profesional)');
select ok((select relrowsecurity and relforcerowsecurity from pg_class where oid = 'public.calendar_conexiones'::regclass),  -- 4
  'la tabla tiene RLS y FORCE ROW LEVEL SECURITY');
select policies_are('public', 'calendar_conexiones', array['tenant_isolation', 'dueno_cruza_negocios'],  -- 5
  'solo la policy de aislamiento por negocio y la del dueño de la tabla (capacidad de la purga)');
select ok((select p.prosecdef and exists (select 1 from unnest(p.proconfig) c where c = 'search_path=""')  -- 6
             from pg_proc p where p.oid = 'public.calendar_conexiones_registrar()'::regprocedure),
  'el disparador es SECURITY DEFINER con search_path vacío');
select is((select count(*) from pg_trigger t  -- 7
            where t.tgrelid = 'public.tenant_integrations'::regclass and not t.tgisinternal
              and t.tgfoid = 'public.calendar_conexiones_registrar()'::regprocedure),
  2::bigint, 'hay un disparador al conectar y otro al desconectar');

-- ---------------------------------------------------------------------------
-- Disparadores: conectar, desconectar y reconectar
-- ---------------------------------------------------------------------------
select is((select count(*) from public.calendar_conexiones where tenant_id = '00000000-0000-0000-0000-0000000098a1'),  -- 8
  3::bigint, 'el negocio A tiene registrados a los tres que conectaron; la integración de Mercado Pago no suma');
select is((select count(*) from public.calendar_conexiones where professional_id = '00000000-0000-0000-0000-0000000098b1'),  -- 9
  0::bigint, 'quien nunca conectó no tiene fila');
select is((select desconectada_at is null from public.calendar_conexiones  -- 10
            where professional_id = '00000000-0000-0000-0000-0000000098b2'),
  true, 'quien sigue conectado figura sin fecha de desconexión');
select is((select desconectada_at is not null from public.calendar_conexiones  -- 11
            where professional_id = '00000000-0000-0000-0000-0000000098b3'),
  true, 'al desconectar queda la fecha de desconexión y la fila no se borra');
select is((select count(*) from public.calendar_conexiones where professional_id = '00000000-0000-0000-0000-0000000098b4'),  -- 12
  1::bigint, 'reconectar no duplica la fila');
select is((select desconectada_at is null and primera_conexion_at <= ultima_conexion_at  -- 13
             from public.calendar_conexiones where professional_id = '00000000-0000-0000-0000-0000000098b4'),
  true, 'al reconectar se limpia la fecha de desconexión');
select is((select desconectada_at is not null from public.calendar_conexiones  -- 14
            where professional_id = '00000000-0000-0000-0000-0000000098b5'),
  true, 'el otro negocio registra lo suyo');

-- El contexto de quien escribe queda como estaba, aunque el registro sea de otro negocio
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000098a1', true);
insert into public.tenant_integrations (id, tenant_id, integration_type, professional_id) values
  ('00000000-0000-0000-0000-0000000098f7', '00000000-0000-0000-0000-0000000098a2', 'google_calendar', '00000000-0000-0000-0000-0000000098b7');
select is(current_setting('app.current_tenant_id', true), '00000000-0000-0000-0000-0000000098a1',  -- 15
  'el disparador devuelve el contexto de negocio que tenía');
select is((select tenant_id from public.calendar_conexiones where professional_id = '00000000-0000-0000-0000-0000000098b7'),  -- 16
  '00000000-0000-0000-0000-0000000098a2'::uuid, 'el registro es del negocio de la integración, no del contexto');
select set_config('app.current_tenant_id', '', true);
insert into public.tenant_integrations (id, tenant_id, integration_type, professional_id) values
  ('00000000-0000-0000-0000-0000000098f8', '00000000-0000-0000-0000-0000000098a2', 'google_calendar', '00000000-0000-0000-0000-0000000098b6');
select is(current_setting('app.current_tenant_id', true), '',  -- 17
  'sin contexto previo queda sin contexto');
delete from public.tenant_integrations where id = '00000000-0000-0000-0000-0000000098f8';
-- una conexión anterior al registro (sin fila) que se desconecta queda registrada igual
delete from public.calendar_conexiones where professional_id = '00000000-0000-0000-0000-0000000098b7';
delete from public.tenant_integrations where id = '00000000-0000-0000-0000-0000000098f7';
select is((select desconectada_at is not null from public.calendar_conexiones  -- 18
            where professional_id = '00000000-0000-0000-0000-0000000098b7'),
  true, 'una conexión sin fila previa se registra como desconectada al borrarla');
-- B nunca conectó a b6 en lo que importa para los turnos: se conectó y desconectó recién; se la saca del registro
delete from public.calendar_conexiones where professional_id = '00000000-0000-0000-0000-0000000098b6';

-- ---------------------------------------------------------------------------
-- calendar_scrub_targets_core
-- ---------------------------------------------------------------------------
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000098a1', true);
select is((select string_agg(t.google_calendar_event_id, ',' order by t.google_calendar_event_id collate "C")  -- 19
             from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000098a1', null, 'staff') t),
  '00000000000000000000000000009802,00000000000000000000000000009803,00000000000000000000000000009804,'
  || 'evt-b1-guardado,evt-b3',
  'salen los eventos de quien sigue conectado, desconectó o reconectó; el de quien nunca conectó no');
select is((select count(*) from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000098a1', null, 'staff') t  -- 20
            where t.google_calendar_event_id = '00000000000000000000000000009801'),
  0::bigint, 'el turno de quien nunca conectó Calendar no genera un evento sobrante falso');
select is((select t.integration_id from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000098a1', null, 'staff') t  -- 21
            where t.google_calendar_event_id = '00000000000000000000000000009802'),
  '00000000-0000-0000-0000-0000000098f2'::uuid, 'quien sigue conectado sale con su integración');
select is((select count(*) from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000098a1', null, 'staff') t  -- 22
            where t.google_calendar_event_id = '00000000000000000000000000009803' and t.integration_id is null),
  1::bigint, 'quien conectó y desconectó sale con integration_id nulo: el sobrante se sigue registrando');
select is((select t.integration_id from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000098a1', null, 'staff') t  -- 23
            where t.google_calendar_event_id = '00000000000000000000000000009804'),
  '00000000-0000-0000-0000-0000000098f6'::uuid, 'quien reconectó sale con la integración nueva');
select is((select count(*) from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000098a1', null, 'staff') t  -- 24
            where t.google_calendar_event_id = 'evt-b3' and t.integration_id is null),
  1::bigint, 'dos turnos con el mismo id guardado dan una sola fila');
select is((select count(*) from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000098a1', null, 'staff')),  -- 25
  5::bigint, 'ninguna fila se repite');
select is((select count(*) from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000098a1', null, 'staff') t  -- 26
            where t.google_calendar_event_id = 'evt-b1-guardado' and t.integration_id is null),
  1::bigint, 'un turno con id de evento guardado prueba que hubo conexión aunque el registro no la tenga: sale igual');
select is((select count(*) from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000098a1',  -- 27
                                                                    '00000000-0000-0000-0000-0000000098c2', 'staff')),
  0::bigint, 'una ficha de otro negocio no devuelve nada');
select throws_ok(  -- 28
  $$select * from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000098a2', null, 'staff')$$,
  '42501', null, 'con el contexto de A no se piden los eventos de B');
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000098a2', true);
select is((select string_agg(t.google_calendar_event_id, ',' order by t.google_calendar_event_id collate "C")  -- 29
             from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000098a2', null, 'bot') t),
  '00000000000000000000000000009811', 'el otro negocio: sale quien desconectó y no quien nunca conectó');
select is((select count(*) from public.calendar_scrub_targets_core('00000000-0000-0000-0000-0000000098a2', null, 'bot') t  -- 30
            where t.integration_id is null),
  1::bigint, 'la desconexión del otro negocio también sale con integration_id nulo');

-- ---------------------------------------------------------------------------
-- Aislamiento con un rol real y prueba negativa por rol
-- ---------------------------------------------------------------------------
select is((select string_agg(r.rol || ':' || p, ',' order by r.rol, p)  -- 31
             from unnest(array['anon', 'authenticated', 'service_role', 'bot_service', 'dashboard_service', 'platform_admin',
                               'purge_job', 'scheduler_job', 'web_reservas', 'enviador']) as r(rol)
            cross join unnest(array['select', 'insert', 'update', 'delete', 'truncate', 'references', 'trigger']) as p
            where has_table_privilege(r.rol, 'public.calendar_conexiones', p)),
  null, 'ningún rol de la aplicación ni de la API tiene privilegios sobre la tabla');
select is((select string_agg(r.rol, ',' order by r.rol)  -- 32
             from unnest(array['anon', 'authenticated', 'service_role', 'bot_service', 'dashboard_service', 'platform_admin',
                               'purge_job', 'scheduler_job', 'web_reservas', 'enviador']) as r(rol)
            where has_function_privilege(r.rol, 'public.calendar_conexiones_registrar()', 'execute')),
  null, 'ningún rol ejecuta el disparador por su cuenta');
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000098a1',  -- 33
  'select count(*) from public.calendar_conexiones'), 'err 42501', 'sin privilegios, ni con su contexto de negocio se lee la tabla');

grant select on public.calendar_conexiones to bot_service;  -- solo para probar la policy; la transacción se deshace
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000098a1',  -- 34
  'select count(*) from public.calendar_conexiones'), '3', 'con contexto A (y un grant de prueba) la policy deja ver solo lo de A');
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000098a2',  -- 35
  'select count(*) from public.calendar_conexiones'), '2', 'con contexto B deja ver solo lo de B');
select is(pg_temp.como('bot_service', '',  -- 36
  'select count(*) from public.calendar_conexiones'), '0', 'sin contexto de negocio no se ve nada');
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000098a1',  -- 37
  $q$select count(*) from public.calendar_conexiones where tenant_id = '00000000-0000-0000-0000-0000000098a2'$q$),
  '0', 'con contexto A pedir las filas de B no devuelve nada');
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000098a1',  -- 38
  $q$insert into public.calendar_conexiones (tenant_id, professional_id) values
       ('00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-0000000098b1')$q$),
  'err 42501', 'ni con un grant de select se escribe: el registro lo escriben solo los disparadores');

select * from finish();
rollback;
