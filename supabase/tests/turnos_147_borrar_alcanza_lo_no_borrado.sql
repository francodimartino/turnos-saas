-- Google Calendar: borrar los datos de un cliente alcanza los eventos que un retiro no pudo borrar.
--
-- Qué prueba: la anonimización de la base (el paso común al panel, el bot, la web y la purga) deja anotada la limpieza
-- de cada uno, con su turno; si el retiro todavía estaba pendiente, se anota al cerrarse; y con otra cuenta de Google
-- conectada queda sin conexión, a la vista, y un retiro posterior no la da por resuelta.
begin;
select plan(9);

insert into public.tenants (id, name, slug, status)
values ('00000000-0000-0000-0000-0000014700a1', 'A', 'borrar-alcanza-a', 'active');
insert into public.professionals (id, tenant_id, name)
select ('00000000-0000-0000-0000-0000014700b' || n)::uuid, '00000000-0000-0000-0000-0000014700a1', 'Perfil ' || n
  from generate_series(1, 3) n;
insert into public.services (id, tenant_id, name, duration_minutes, price)
values ('00000000-0000-0000-0000-0000014700e1', '00000000-0000-0000-0000-0000014700a1', 'Corte', 30, 100);
insert into public.end_customers (id, tenant_id)
select ('00000000-0000-0000-0000-0000014700f' || n)::uuid, '00000000-0000-0000-0000-0000014700a1'
  from generate_series(1, 3) n;
-- Un turno confirmado y con evento por perfil, cada uno de un cliente.
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                             google_calendar_event_id)
select ('00000000-0000-0000-0000-00000147005' || n)::uuid, '00000000-0000-0000-0000-0000014700a1',
       ('00000000-0000-0000-0000-0000014700f' || n)::uuid, '00000000-0000-0000-0000-0000014700e1',
       ('00000000-0000-0000-0000-0000014700b' || n)::uuid,
       tstzrange(now() + make_interval(days => n), now() + make_interval(days => n, mins => 30)),
       'confirmed', 'guardado147-' || n
  from generate_series(1, 3) n;

create function pg_temp.conectar(p_perfil int, p_cuenta text) returns void language plpgsql as $$
begin
  perform public.store_professional_integration(
    'google_calendar', ('00000000-0000-0000-0000-0000014700b' || p_perfil)::uuid,
    jsonb_build_object('calendar_id', 'primary', 'cuenta_google', p_cuenta), '{}');
end $$;
create function pg_temp.cerrar_retiros() returns void language plpgsql as $$
declare
  c record;
begin
  update public.calendar_retiros set proximo_intento_at = now() - interval '1 second'
   where tenant_id = '00000000-0000-0000-0000-0000014700a1' and estado = 'pendiente';
  loop
    select * into c from public.reclamar_retiro_calendar(600);
    exit when not found;
    perform public.cerrar_retiro_calendar(c.id, c.intentos);
  end loop;
end $$;
-- Lo pendiente de un turno: cada id con la conexión desde la que hay que limpiarlo.
create function pg_temp.pendientes(p_turno int) returns table (evento text, conexion uuid) language sql as $$
  select c.event_id, c.integration_id
    from public.calendar_scrubs_pending_core('00000000-0000-0000-0000-0000014700a1') c
   where c.event_id in (select e.event_id from public.calendar_retiro_eventos e
                         where e.booking_id = ('00000000-0000-0000-0000-00000147005' || p_turno)::uuid)
$$;
create function pg_temp.conexion(p_perfil int) returns uuid language sql as $$
  select id from public.tenant_integrations
   where professional_id = ('00000000-0000-0000-0000-0000014700b' || p_perfil)::uuid
$$;

do $$ begin
  perform set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000014700a1', true);
  perform pg_temp.conectar(1, 'cuenta-uno');
  perform pg_temp.conectar(2, 'cuenta-uno');
  perform pg_temp.conectar(3, 'cuenta-uno');
end $$;
update public.professionals set is_active = false where tenant_id = '00000000-0000-0000-0000-0000014700a1';
set constraints all immediate;
update public.professionals set is_active = true where tenant_id = '00000000-0000-0000-0000-0000014700a1';
-- El 1 y el 3 vuelven con la misma cuenta; el 2, con otra.
do $$ begin
  perform pg_temp.conectar(1, 'cuenta-uno');
  perform pg_temp.conectar(2, 'cuenta-dos');
  perform pg_temp.conectar(3, 'cuenta-uno');
end $$;

select lives_ok(
  $$select public.anonymize_end_customer_core('00000000-0000-0000-0000-0000014700f3', 'staff', null)$$,
  'se borran los datos con el retiro todavia pendiente');
select is_empty('select * from pg_temp.pendientes(3)', 'todavia no se anota nada: lo borra el retiro');
do $$ begin perform pg_temp.cerrar_retiros(); end $$;
select set_eq(
  'select * from pg_temp.pendientes(3)',
  $$select e.event_id, pg_temp.conexion(3) from public.calendar_retiro_eventos e
     where e.booking_id = '00000000-0000-0000-0000-000001470053'$$,
  'el retiro no pudo borrarlos: al cerrarse quedan anotados');

do $$ begin
  perform public.anonymize_end_customer_core('00000000-0000-0000-0000-0000014700f1', 'web', null);
  perform public.anonymize_end_customer_core('00000000-0000-0000-0000-0000014700f2', 'web', null);
end $$;
select set_eq(
  'select * from pg_temp.pendientes(1)',
  $$select e.event_id, pg_temp.conexion(1) from public.calendar_retiro_eventos e
     where e.booking_id = '00000000-0000-0000-0000-000001470051'$$,
  'borrar desde la web anota cada id que el retiro no borro');
select ok(
  (select count(*) = 2 and bool_and(public.calendar_scrub_debe_limpiarse(
            '00000000-0000-0000-0000-0000014700a1', p.evento, p.conexion) = 'borrar')
     from pg_temp.pendientes(1) p),
  'la tarea diaria los borra: tienen el turno anotado');
select set_eq(
  'select * from pg_temp.pendientes(2)',
  $$select e.event_id, null::uuid from public.calendar_retiro_eventos e
     where e.booking_id = '00000000-0000-0000-0000-000001470052'$$,
  'con otra cuenta conectada quedan pendientes y sin conexion');
select is(
  (select count(*) from public.calendar_scrub_targets_core(
            '00000000-0000-0000-0000-0000014700a1', '00000000-0000-0000-0000-0000014700f2', 'staff') t
    where t.integration_id is not null and t.google_calendar_event_id in (
            select e.event_id from public.calendar_retiro_eventos e
             where e.booking_id = '00000000-0000-0000-0000-000001470052')),
  0::bigint, 'y no se buscan en la cuenta nueva');

-- Otro retiro del mismo perfil no da por resuelto lo de la cuenta anterior.
update public.professionals set is_active = false where id = '00000000-0000-0000-0000-0000014700b2';
select is((select count(*) from pg_temp.pendientes(2) where conexion is null), 2::bigint,
  'retirar la cuenta nueva no los resuelve');
do $$ begin perform pg_temp.cerrar_retiros(); end $$;
-- Ese retiro tampoco borra: suma el id que el turno tenía en la cuenta nueva, que ya no está conectada.
select is((select count(*) from pg_temp.pendientes(2) where conexion is null), 3::bigint,
  'ni al cerrarse ese retiro, que anota el suyo');
select * from finish();
rollback;
