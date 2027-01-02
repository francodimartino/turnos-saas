-- Google Calendar: borrar los datos de un cliente alcanza los eventos que un retiro no pudo borrar.
--
-- Qué prueba: la anonimización de la base (el paso común al panel, el bot, la web y la purga) deja anotada la limpieza
-- de cada uno, con su turno; si el retiro todavía estaba pendiente, se anota al cerrarse; y con otra cuenta de Google
-- conectada queda sin conexión, a la vista, y un retiro posterior no la da por resuelta. Lo mismo el evento de un turno
-- que ya había pasado al cambiar de cuenta. Cerrar lo limpiado solo cierra la conexión dicha, y purgar el negocio no
-- deja anotaciones nuevas.
begin;
select plan(21);

insert into public.tenants (id, name, slug, status)
values ('00000000-0000-0000-0000-0000014700a1', 'A', 'borrar-alcanza-a', 'active');
insert into public.professionals (id, tenant_id, name)
select ('00000000-0000-0000-0000-0000014700b' || n)::uuid, '00000000-0000-0000-0000-0000014700a1', 'Perfil ' || n
  from generate_series(1, 3) n;
insert into public.services (id, tenant_id, name, duration_minutes, price)
values ('00000000-0000-0000-0000-0000014700e1', '00000000-0000-0000-0000-0000014700a1', 'Corte', 30, 100);
insert into public.end_customers (id, tenant_id)
select ('00000000-0000-0000-0000-0000014700f' || n)::uuid, '00000000-0000-0000-0000-0000014700a1'
  from generate_series(1, 4) n;
-- Un turno confirmado y con evento por perfil, cada uno de un cliente.
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                             google_calendar_event_id)
select ('00000000-0000-0000-0000-00000147005' || n)::uuid, '00000000-0000-0000-0000-0000014700a1',
       ('00000000-0000-0000-0000-0000014700f' || n)::uuid, '00000000-0000-0000-0000-0000014700e1',
       ('00000000-0000-0000-0000-0000014700b' || n)::uuid,
       tstzrange(now() + make_interval(days => n), now() + make_interval(days => n, mins => 30)),
       'confirmed', 'guardado147-' || n
  from generate_series(1, 3) n;
-- Otro turno futuro del perfil 1, de un cliente que recién borra la purga.
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                             google_calendar_event_id)
values ('00000000-0000-0000-0000-000001470055', '00000000-0000-0000-0000-0000014700a1',
        '00000000-0000-0000-0000-0000014700f4', '00000000-0000-0000-0000-0000014700e1',
        '00000000-0000-0000-0000-0000014700b1', tstzrange(now() + interval '9 days', now() + interval '9 days 30 minutes'),
        'confirmed', 'guardado147-5');
-- Un turno ya atendido del perfil 2, cuyo cliente es el mismo del futuro.
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                             google_calendar_event_id)
values ('00000000-0000-0000-0000-000001470054', '00000000-0000-0000-0000-0000014700a1',
        '00000000-0000-0000-0000-0000014700f2', '00000000-0000-0000-0000-0000014700e1',
        '00000000-0000-0000-0000-0000014700b2', tstzrange(now() - interval '3 days', now() - interval '3 days' + interval '30 minutes'),
        'completed', 'pasado147');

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

-- El turno pasado quedó en la cuenta anterior: no se busca en la nueva ni se da por limpio.
select is(
  (select t.integration_id from public.calendar_scrub_targets_core(
            '00000000-0000-0000-0000-0000014700a1', '00000000-0000-0000-0000-0000014700f2', 'staff') t
    where t.google_calendar_event_id = 'pasado147'),
  null::uuid, 'el evento de un turno pasado no se busca en la cuenta nueva');
select is(
  (select count(*) from public.calendar_scrubs_pending_core('00000000-0000-0000-0000-0000014700a1') c
    where c.event_id = 'pasado147' and c.integration_id is null),
  1::bigint, 'queda pendiente, sin conexion y a la vista');

-- Un envío que se agota anota el mismo evento con la cuenta nueva, y ahí Google contesta que no existe.
do $$ begin
  perform public.audit_log_append('00000000-0000-0000-0000-0000014700a1', 'system', null, 'calendar_scrub_failed', 'tenants', '00000000-0000-0000-0000-0000014700a1',
    jsonb_build_object('event_id', 'pasado147', 'integration_id', pg_temp.conexion(2), 'motivo', 'error_red'));
  perform public.record_calendar_scrub_result('00000000-0000-0000-0000-0000014700a1', 'pasado147', true, null, pg_temp.conexion(2));
end $$;
select is(
  (select string_agg(coalesce(c.integration_id::text, 'sin conexion'), ',')
     from public.calendar_scrubs_pending_core('00000000-0000-0000-0000-0000014700a1') c where c.event_id = 'pasado147'),
  'sin conexion', 'lo hecho en la cuenta nueva no cierra lo de la cuenta anterior');

-- Otro retiro del mismo perfil no da por resuelto lo de la cuenta anterior.
update public.professionals set is_active = false where id = '00000000-0000-0000-0000-0000014700b2';
select is((select count(*) from pg_temp.pendientes(2) where conexion is null), 2::bigint,
  'retirar la cuenta nueva no los resuelve');
do $$ begin perform pg_temp.cerrar_retiros(); end $$;
-- Ese retiro tampoco borra: suma el id que el turno tenía en la cuenta nueva, que ya no está conectada.
select is((select count(*) from pg_temp.pendientes(2) where conexion is null), 3::bigint,
  'ni al cerrarse ese retiro, que anota el suyo');
-- Cerrar lo limpiado: solo la conexión dicha.
-- Un fallo del panel se anota con la conexión en la que probó: reescribirlo después lo cierra aunque el turno ya no
-- guarde ese id.
do $$ begin
  perform public.audit_log_append('00000000-0000-0000-0000-0000014700a1', 'staff', null, 'calendar_scrub_failed', 'tenants', '00000000-0000-0000-0000-0000014700a1',
    jsonb_build_object('event_id', 'guardado147-1', 'integration_id', pg_temp.conexion(1), 'motivo', 'token_vencido'));
end $$;
select throws_ok(
  $$select public.calendar_cerrar_limpiados_core(null, '{}', '{}', 'staff')$$,
  '22023', null, 'sin negocio no se cierra nada');
select lives_ok(
  $$select public.calendar_cerrar_limpiados_core('00000000-0000-0000-0000-0000014700a1',
      array[(select id from public.tenant_integrations
              where professional_id = '00000000-0000-0000-0000-0000014700b1')],
      array['guardado147-1'], 'staff')$$,
  'el panel cierra lo que limpio');
select throws_ok(
  $$select public.calendar_cerrar_limpiados('00000000-0000-0000-0000-0000014700a1', '{}', '{}')$$,
  '42501', null, 'un rol que no es de la aplicacion no cierra nada');
select is((select count(*) from pg_temp.pendientes(1) where evento = 'guardado147-1'), 0::bigint,
  'la limpieza hecha deja de estar pendiente');
select is((select count(*) from pg_temp.pendientes(1)), 1::bigint, 'la que no se limpio sigue');

-- Volver a la cuenta anterior recupera la limpieza de un turno pasado que conserva su id.
insert into public.professionals (id, tenant_id, name)
values ('00000000-0000-0000-0000-0000014700b4', '00000000-0000-0000-0000-0000014700a1', 'Perfil 4');
insert into public.end_customers (id, tenant_id)
values ('00000000-0000-0000-0000-0000014700f5', '00000000-0000-0000-0000-0000014700a1');
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                             google_calendar_event_id)
values ('00000000-0000-0000-0000-000001470057', '00000000-0000-0000-0000-0000014700a1',
        '00000000-0000-0000-0000-0000014700f5', '00000000-0000-0000-0000-0000014700e1',
        '00000000-0000-0000-0000-0000014700b4', tstzrange(now() - interval '5 days', now() - interval '5 days' + interval '30 minutes'),
        'completed', 'vuelve147');
do $$ begin
  perform pg_temp.conectar(4, 'cuenta-uno');
  perform pg_temp.conectar(4, 'cuenta-dos');
end $$;
-- Toda la prueba es una transacción: se adelanta el primer retiro para que quede antes que el de la vuelta.
update public.calendar_retiros set creado_at = now() - interval '1 day'
 where professional_id = '00000000-0000-0000-0000-0000014700b4';
do $$ begin
  perform public.anonymize_end_customer_core('00000000-0000-0000-0000-0000014700f5', 'staff', null);
end $$;
select is(
  (select string_agg(coalesce(c.integration_id::text, 'sin conexion'), ',')
     from public.calendar_scrubs_pending_core('00000000-0000-0000-0000-0000014700a1') c where c.event_id = 'vuelve147'),
  'sin conexion', 'con la otra cuenta, el turno pasado queda pendiente sin conexion');
do $$ begin
  perform pg_temp.conectar(4, 'cuenta-uno');
end $$;
select is(
  (select string_agg(coalesce(c.integration_id::text, 'sin conexion'), ',')
     from public.calendar_scrubs_pending_core('00000000-0000-0000-0000-0000014700a1') c where c.event_id = 'vuelve147'),
  pg_temp.conexion(4)::text, 'al volver a la cuenta anterior la limpieza recupera su conexion');

-- Purgar el negocio no anota de nuevo lo de las fichas que borra.
create temp table antes_de_purgar as select count(*) as n from public.audit_log
 where tenant_id = '00000000-0000-0000-0000-0000014700a1' and action = 'calendar_scrub_pending';
insert into public.platform_settings (key, value) values ('tenant_deletion_grace_period_days', '90')
on conflict (key) do update set value = excluded.value;
update public.tenants set status = 'inactive' where id = '00000000-0000-0000-0000-0000014700a1';
update public.tenants set deactivated_at = now() - interval '400 days'
 where id = '00000000-0000-0000-0000-0000014700a1';
-- Un fallo anotado sin conexión de un turno que guarda su id: la purga, al reescribirlo, lo cierra.
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                             google_calendar_event_id)
values ('00000000-0000-0000-0000-000001470056', '00000000-0000-0000-0000-0000014700a1',
        '00000000-0000-0000-0000-0000014700f4', '00000000-0000-0000-0000-0000014700e1',
        '00000000-0000-0000-0000-0000014700b1', tstzrange(now() + interval '20 days', now() + interval '20 days 30 minutes'),
        'confirmed', 'guardado147-6');
do $$ begin
  perform public.audit_log_append('00000000-0000-0000-0000-0000014700a1', 'staff', null, 'calendar_scrub_failed', 'tenants', '00000000-0000-0000-0000-0000014700a1',
    jsonb_build_object('event_id', 'guardado147-6', 'motivo', 'token_vencido'));
  perform public.begin_tenant_purge('00000000-0000-0000-0000-0000014700a1');
  perform public.calendar_cerrar_limpiados_core('00000000-0000-0000-0000-0000014700a1', array[pg_temp.conexion(1)], array['guardado147-6'], 'system');
  perform public.purge_tenant_data('00000000-0000-0000-0000-0000014700a1');
end $$;
select is(
  (select count(*) from public.audit_log
    where tenant_id = '00000000-0000-0000-0000-0000014700a1' and action = 'calendar_scrub_pending'),
  (select n from antes_de_purgar), 'la purga no deja anotaciones nuevas');
select is(
  (select count(*) from public.calendar_scrubs_pending_core('00000000-0000-0000-0000-0000014700a1') c where c.event_id = 'guardado147-6'),
  0::bigint, 'la purga cierra el fallo que el panel anoto sin conexion');
select * from finish();
rollback;
