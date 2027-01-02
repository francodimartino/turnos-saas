-- Desconectar a mano un Google Calendar: la revocación queda en la cola de retiros, sin borrar eventos.
--
-- Qué prueba: la conexión se borra y el retiro se anota en la misma llamada, con su credencial; no suma eventos, ni los
-- futuros, los ids de traspaso ni las limpiezas pendientes, ni los que se guarden después; al atenderlo no se revoca un permiso que usa otra
-- conexión (otro negocio, o el mismo perfil que volvió a conectar); y solo `dashboard_service` la ejecuta.
begin;
select plan(26);

-- A: Ana (1), con cuenta del panel, y Beto (2), sin cuenta. B: Carla (9), con la misma cuenta de Google que Ana.
insert into auth.users (id, email) values ('00000000-0000-0000-0000-0000013200c1', 'ana.132@ejemplo.invalid');
insert into public.tenants (id, name, slug, status) values
  ('00000000-0000-0000-0000-0000013200a1', 'A', 'cola-132-a', 'active'),
  ('00000000-0000-0000-0000-0000013200a2', 'B', 'cola-132-b', 'active');
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, is_active, aceptada_at) values
  ('00000000-0000-0000-0000-0000013200d1', '00000000-0000-0000-0000-0000013200a1',
   '00000000-0000-0000-0000-0000013200c1', false, true, now());
insert into public.professionals (id, tenant_id, name, tenant_user_id) values
  ('00000000-0000-0000-0000-0000013200b1', '00000000-0000-0000-0000-0000013200a1', 'Ana',
   '00000000-0000-0000-0000-0000013200d1'),
  ('00000000-0000-0000-0000-0000013200b2', '00000000-0000-0000-0000-0000013200a1', 'Beto', null),
  ('00000000-0000-0000-0000-0000013200b9', '00000000-0000-0000-0000-0000013200a2', 'Carla', null);

create function pg_temp.conectar(p_perfil int, p_google text default null, p_negocio int default 1)
returns void language plpgsql as $$
begin
  perform set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000013200a' || p_negocio, true);
  perform public.store_professional_integration(
    'google_calendar', ('00000000-0000-0000-0000-0000013200b' || p_perfil)::uuid,
    jsonb_strip_nulls(jsonb_build_object('calendar_id', 'primary', 'cuenta_google', p_google)), '{}');
  perform set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000013200a1', true);
end
$$;
create function pg_temp.desconectar(p_perfil int) returns uuid language sql as $$
  select public.desconectar_calendar_en_cola(('00000000-0000-0000-0000-0000013200b' || p_perfil)::uuid)
$$;

do $$ begin
  perform pg_temp.conectar(1, 'google-local');
  perform pg_temp.conectar(2);
  perform pg_temp.conectar(9, 'google-local', 2);
end $$;

-- Un turno futuro de Ana con evento, id de traspaso y una limpieza pendiente suya: ninguno es cosa del retiro.
insert into public.services (id, tenant_id, name, duration_minutes, price)
values ('00000000-0000-0000-0000-0000013200e1', '00000000-0000-0000-0000-0000013200a1', 'Corte', 30, 100);
insert into public.end_customers (id, tenant_id, name)
values ('00000000-0000-0000-0000-0000013200f1', '00000000-0000-0000-0000-0000013200a1', 'Cliente');
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                             google_calendar_event_id, calendar_id_traspaso)
values ('00000000-0000-0000-0000-000001320051', '00000000-0000-0000-0000-0000013200a1',
        '00000000-0000-0000-0000-0000013200f1', '00000000-0000-0000-0000-0000013200e1',
        '00000000-0000-0000-0000-0000013200b1', tstzrange('2031-03-01 10:00+00', '2031-03-01 10:30+00'), 'confirmed',
        'evento132', 'traspaso132');
do $$ begin
  perform public.audit_log_append('00000000-0000-0000-0000-0000013200a1', 'system', null, 'calendar_scrub_pending',
    'tenants', '00000000-0000-0000-0000-0000013200a1',
    jsonb_build_object('event_id', 'anterior132', 'professional_id', '00000000-0000-0000-0000-0000013200b1',
                       'booking_id', '00000000-0000-0000-0000-000001320051'));
end $$;

select isnt(pg_temp.desconectar(1), null, 'desconectar devuelve la integración que había');
select ok(not exists (select 1 from public.tenant_integrations
                       where professional_id = '00000000-0000-0000-0000-0000013200b1'),
  'la conexión ya no está');
select is((select count(*)::int from public.calendar_retiros r join vault.secrets s on s.id = r.secret_id
            where r.professional_id = '00000000-0000-0000-0000-0000013200b1' and r.estado = 'pendiente'
              and r.sin_eventos and r.cuenta_google = 'google-local' and r.proximo_intento_at <= now()), 1,
  'queda anotada la revocación, con su credencial, para la próxima pasada');
set constraints all immediate;
update public.bookings set google_calendar_event_id = 'guardado132'
 where id = '00000000-0000-0000-0000-000001320051';
select is((select count(*)::int from public.calendar_retiro_eventos), 0,
  'no suma eventos: ni futuros, ni ids de traspaso, ni limpiezas pendientes, ni los que se guardan después');
select is((select google_calendar_event_id from public.bookings
            where id = '00000000-0000-0000-0000-000001320051'), 'guardado132', 'el turno conserva su evento');
select is(pg_temp.desconectar(1), null, 'repetir no encuentra nada');
select is((select count(*)::int from public.calendar_retiros), 1, 'ni anota otra vez');

create temp table reclamo as select * from public.reclamar_retiro_calendar(600);
create function pg_temp.en_uso() returns boolean language sql as $$
  select public.retiro_calendar_permiso_en_uso(r.id, r.intentos) from reclamo r
$$;

select is(pg_temp.en_uso(), true, 'otro negocio usa la misma cuenta de Google: no se revoca');
delete from public.tenant_integrations where professional_id = '00000000-0000-0000-0000-0000013200b9';
select is(pg_temp.en_uso(), false, 'sin otra conexión, se revoca');
-- Un retiro pendiente de otro negocio con la misma cuenta de Google, con eventos por borrar, también la usa.
insert into public.calendar_retiros (id, tenant_id, professional_id, cuenta_google, proximo_intento_at, vence_at)
values ('00000000-0000-0000-0000-000001320091', '00000000-0000-0000-0000-0000013200a2',
        '00000000-0000-0000-0000-0000013200b9', 'google-local', now() + interval '1 hour', now() + interval '1 day');
insert into public.calendar_retiro_eventos (retiro_id, tenant_id, booking_id, event_id)
values ('00000000-0000-0000-0000-000001320091', '00000000-0000-0000-0000-0000013200a2', gen_random_uuid(), 'de-b-132');
select is(pg_temp.en_uso(), true, 'otro negocio tiene un retiro pendiente de esa cuenta con eventos: no se revoca');
delete from public.calendar_retiro_eventos where retiro_id = '00000000-0000-0000-0000-000001320091';
select is(pg_temp.en_uso(), false, 'sin eventos por borrar, ese retiro ya no lo impide');
delete from public.calendar_retiros where id = '00000000-0000-0000-0000-000001320091';
-- Un retiro de la misma cuenta del panel pero de otra cuenta de Google no la usa, aunque le queden eventos.
insert into public.calendar_retiros (id, tenant_id, professional_id, cuenta, cuenta_google, proximo_intento_at,
                                     vence_at)
values ('00000000-0000-0000-0000-000001320092', '00000000-0000-0000-0000-0000013200a2',
        '00000000-0000-0000-0000-0000013200b9', '00000000-0000-0000-0000-0000013200c1', 'google-ajeno',
        now() + interval '1 hour', now() + interval '1 day');
insert into public.calendar_retiro_eventos (retiro_id, tenant_id, booking_id, event_id)
values ('00000000-0000-0000-0000-000001320092', '00000000-0000-0000-0000-0000013200a2', gen_random_uuid(), 'ajeno-132');
select is(pg_temp.en_uso(), false, 'un retiro de otra cuenta de Google con eventos no impide revocar');
delete from public.calendar_retiros where id = '00000000-0000-0000-0000-000001320092';
do $$ begin perform pg_temp.conectar(1, 'google-local'); end $$;
select is(pg_temp.en_uso(), true, 'volvió a conectar la misma cuenta antes de atenderlo: no se revoca');
do $$ begin perform pg_temp.desconectar(1); perform pg_temp.conectar(1); end $$;
select is(pg_temp.en_uso(), true, 'y sin saber qué cuenta conectó, tampoco');
do $$ begin perform pg_temp.desconectar(1); perform pg_temp.conectar(1, 'google-otro'); end $$;
select is(pg_temp.en_uso(), false, 'volvió a conectar otra cuenta de Google: el permiso anterior se revoca');
delete from public.tenant_integrations where professional_id = '00000000-0000-0000-0000-0000013200b1';

select is(
  (select public.cerrar_retiro_calendar(r.id, r.intentos, false) from reclamo r), 0, 'se cierra sin eventos pendientes');
select ok(exists (select 1 from public.calendar_retiros r join reclamo c on c.id = r.id
                   where r.estado = 'completo' and r.secret_id is null), 'completo y sin credencial');
select is((select count(*)::int from public.calendar_scrubs_pending_core('00000000-0000-0000-0000-0000013200a1')
            where event_id = 'anterior132'), 1, 'la limpieza pendiente sigue pendiente');

-- Sin cuenta del panel ni de Google conocidas, una conexión nueva del perfil impide revocar.
delete from public.calendar_retiros where estado = 'pendiente';  -- que quede uno solo para reclamar
do $$ begin perform pg_temp.desconectar(2); perform pg_temp.conectar(2); end $$;
select is((select public.retiro_calendar_permiso_en_uso(c.id, c.intentos)
             from public.reclamar_retiro_calendar(600) c
             join public.calendar_retiros r on r.id = c.id
            where r.professional_id = '00000000-0000-0000-0000-0000013200b2'), true,
  'reconectado sin datos: no se revoca');

-- Dos owners sobre un perfil sin cuenta: el segundo vuelve a conectar, sin dato de Google, antes de que se atienda.
delete from public.calendar_retiros where estado = 'pendiente';
insert into auth.users (id, email) values
  ('00000000-0000-0000-0000-0000013200c2', 'uno.132@ejemplo.invalid'),
  ('00000000-0000-0000-0000-0000013200c3', 'dos.132@ejemplo.invalid');
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, is_active, aceptada_at) values
  ('00000000-0000-0000-0000-0000013200d2', '00000000-0000-0000-0000-0000013200a1',
   '00000000-0000-0000-0000-0000013200c2', true, true, now()),
  ('00000000-0000-0000-0000-0000013200d3', '00000000-0000-0000-0000-0000013200a1',
   '00000000-0000-0000-0000-0000013200c3', true, true, now());
insert into public.professionals (id, tenant_id, name)
values ('00000000-0000-0000-0000-0000013200b3', '00000000-0000-0000-0000-0000013200a1', 'Dani');
do $$ begin
  perform set_config('app.current_actor_id', '00000000-0000-0000-0000-0000013200c2', true);
  perform pg_temp.conectar(3, 'google-dani');
  perform pg_temp.desconectar(3);
  perform set_config('app.current_actor_id', '00000000-0000-0000-0000-0000013200c3', true);
  perform pg_temp.conectar(3);
  perform set_config('app.current_actor_id', '', true);
end $$;
select results_eq(
  $$select cuenta, cuenta_vinculada from public.calendar_retiros
     where professional_id = '00000000-0000-0000-0000-0000013200b3'$$,
  $$values ('00000000-0000-0000-0000-0000013200c2'::uuid, null::uuid)$$,
  'el retiro es de quien había conectado');
select is((select public.retiro_calendar_permiso_en_uso(c.id, c.intentos)
             from public.reclamar_retiro_calendar(600) c
             join public.calendar_retiros r on r.id = c.id
            where r.professional_id = '00000000-0000-0000-0000-0000013200b3'), true,
  'otro owner volvió a conectar el perfil sin decir con qué cuenta de Google: no se revoca');

do $$ begin perform set_config('app.current_tenant_id', '', true); end $$;
select throws_ok($$select public.desconectar_calendar_en_cola('00000000-0000-0000-0000-0000013200b2')$$, '42501', null,
  'sin negocio en el contexto no desconecta');

select ok(has_function_privilege('dashboard_service', 'public.desconectar_calendar_en_cola(uuid)', 'execute'),
  'la ejecuta el panel');
select is(
  (select count(*) from (values ('anon'), ('authenticated'), ('service_role'), ('bot_service'), ('web_reservas'),
                                ('enviador'), ('platform_admin'), ('purge_job'), ('scheduler_job')) r(rol)
    where has_function_privilege(r.rol, 'public.desconectar_calendar_en_cola(uuid)', 'execute')), 0::bigint,
  'y ningún otro rol');
select ok(has_column_privilege('dashboard_service', 'public.calendar_retiros', 'sin_eventos', 'select')
          and not has_column_privilege('dashboard_service', 'public.calendar_retiros', 'secret_id', 'select'),
  'el panel distingue el retiro automático sin ver la credencial');
select ok(to_regprocedure('public.calendar_cuenta_google_en_uso(text)') is null
          and to_regprocedure('public.calendar_cuenta_google_de(uuid)') is null,
  'el panel ya no tiene cómo preguntar por una cuenta de Google');

select * from finish();
rollback;
