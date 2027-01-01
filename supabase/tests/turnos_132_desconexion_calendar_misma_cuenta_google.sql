-- Desconectar a mano un Google Calendar: la cuenta de Google compartida dentro del negocio.
--
-- Qué prueba: el panel conoce la cuenta de Google de una conexión de su negocio sin poder leer `config`, y no la de
-- otro negocio; sabe, solo sí o no, si alguna conexión de cualquier negocio, o un retiro pendiente con eventos por
-- borrar, usa esa misma cuenta; y solo `dashboard_service` ejecuta las dos funciones.
begin;
select plan(14);

-- A: Ana (1) y Beto (2). B: Carla (9), con la misma cuenta de Google que Ana.
insert into public.tenants (id, name, slug, status) values
  ('00000000-0000-0000-0000-0000013200a1', 'A', 'mismo-google-a', 'active'),
  ('00000000-0000-0000-0000-0000013200a2', 'B', 'mismo-google-b', 'active');
insert into public.professionals (id, tenant_id, name)
select ('00000000-0000-0000-0000-0000013200b' || v.n)::uuid, ('00000000-0000-0000-0000-0000013200a' || v.t)::uuid,
       'Perfil ' || v.n
  from (values (1, 1), (2, 1), (9, 2)) v(n, t);

create function pg_temp.conectar(p_perfil int, p_google text default null, p_negocio int default 1)
returns void language plpgsql as $$
begin
  perform set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000013200a' || p_negocio, true);
  perform public.store_professional_integration(
    'google_calendar', ('00000000-0000-0000-0000-0000013200b' || p_perfil)::uuid,
    jsonb_strip_nulls(jsonb_build_object('calendar_id', 'primary', 'cuenta_google', p_google)), '{}');
end
$$;

do $$ begin
  perform pg_temp.conectar(1, 'google-local');
  perform pg_temp.conectar(2);
  perform pg_temp.conectar(9, 'google-local', 2);
  perform set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000013200a1', true);
end $$;

select is(public.calendar_cuenta_google_de('00000000-0000-0000-0000-0000013200b1'), 'google-local',
  'da la cuenta de Google de una conexión del negocio');
select is(public.calendar_cuenta_google_de('00000000-0000-0000-0000-0000013200b2'), null,
  'de una conexión sin cuenta guardada no hay dato');
select is(public.calendar_cuenta_google_de('00000000-0000-0000-0000-0000013200b9'), null,
  'de la conexión de otro negocio, tampoco');
select is(public.calendar_cuenta_google_en_uso('google-local'), true, 'una conexión del negocio la usa');
delete from public.tenant_integrations where professional_id = '00000000-0000-0000-0000-0000013200b1';
select is(public.calendar_cuenta_google_en_uso('google-local'), true,
  'sin conexiones en el negocio sigue en uso si otro negocio la tiene conectada');
delete from public.tenant_integrations where professional_id = '00000000-0000-0000-0000-0000013200b9';
select is(public.calendar_cuenta_google_en_uso('google-local'), false, 'sin ninguna conexión, no');
do $$ begin perform pg_temp.conectar(2, 'google-local'); end $$;
select is(public.calendar_cuenta_google_en_uso('google-local'), true, 'la misma cuenta en otra persona del negocio');
delete from public.tenant_integrations where professional_id = '00000000-0000-0000-0000-0000013200b2';

-- Un retiro pendiente de esa cuenta todavía necesita el permiso mientras le queden eventos.
insert into public.calendar_retiros (id, tenant_id, professional_id, cuenta_google, proximo_intento_at, vence_at)
values ('00000000-0000-0000-0000-000001320071', '00000000-0000-0000-0000-0000013200a1',
        '00000000-0000-0000-0000-0000013200b1', 'google-local', now(), now() + interval '1 day');
select is(public.calendar_cuenta_google_en_uso('google-local'), false, 'un retiro sin eventos no la retiene');
insert into public.services (id, tenant_id, name, duration_minutes, price)
values ('00000000-0000-0000-0000-0000013200e1', '00000000-0000-0000-0000-0000013200a1', 'Corte', 30, 100);
insert into public.end_customers (id, tenant_id, name)
values ('00000000-0000-0000-0000-0000013200f1', '00000000-0000-0000-0000-0000013200a1', 'Cliente');
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status)
values ('00000000-0000-0000-0000-000001320051', '00000000-0000-0000-0000-0000013200a1',
        '00000000-0000-0000-0000-0000013200f1', '00000000-0000-0000-0000-0000013200e1',
        '00000000-0000-0000-0000-0000013200b1', tstzrange('2031-03-01 10:00+00', '2031-03-01 10:30+00'), 'confirmed');
insert into public.calendar_retiro_eventos (retiro_id, tenant_id, booking_id, event_id)
values ('00000000-0000-0000-0000-000001320071', '00000000-0000-0000-0000-0000013200a1',
        '00000000-0000-0000-0000-000001320051', 'evento-132');
select is(public.calendar_cuenta_google_en_uso('google-local'), true, 'con eventos por borrar, sí');

-- Sin negocio en el contexto no se contesta.
do $$ begin perform set_config('app.current_tenant_id', '', true); end $$;
select throws_ok($$select public.calendar_cuenta_google_en_uso('google-local')$$, '42501', null,
  'sin negocio en el contexto no responde si está en uso');
select throws_ok($$select public.calendar_cuenta_google_de('00000000-0000-0000-0000-0000013200b1')$$, '42501', null,
  'ni qué cuenta es');

-- Solo el panel
select ok(has_function_privilege('dashboard_service', f.firma, 'execute'), 'el panel ejecuta ' || f.firma)
  from (values ('public.calendar_cuenta_google_de(uuid)'), ('public.calendar_cuenta_google_en_uso(text)')) f(firma);
select is(
  (select count(*) from (values ('anon'), ('authenticated'), ('service_role'), ('bot_service'), ('web_reservas'),
                                ('enviador'), ('platform_admin'), ('purge_job'), ('scheduler_job')) r(rol),
                        (values ('public.calendar_cuenta_google_de(uuid)'),
                                ('public.calendar_cuenta_google_en_uso(text)')) f(firma)
    where has_function_privilege(r.rol, f.firma, 'execute')), 0::bigint, 'y ningún otro rol');
select * from finish();
rollback;
