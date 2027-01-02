-- Google Calendar: retirar un calendario les da a sus turnos un id de evento nuevo.
--
-- Qué prueba: los turnos que entran al retiro cambian `calendar_id_traspaso` y el retiro se lleva los ids anteriores, no
-- los nuevos; los pasados, sin confirmar, cancelados sin evento, de otro perfil y de otro negocio no cambian; y volver a
-- conectar no encola nada. Lo que el retiro no pudo borrar queda anotado y anonimizar lo alcanza por la conexión nueva.
begin;
select plan(9);

insert into public.tenants (id, name, slug, status) values
  ('00000000-0000-0000-0000-0000014600a1', 'A', 'id-al-retirar-a', 'active'),
  ('00000000-0000-0000-0000-0000014600a2', 'B', 'id-al-retirar-b', 'active');
insert into public.professionals (id, tenant_id, name)
select ('00000000-0000-0000-0000-0000014600b' || v.n)::uuid, ('00000000-0000-0000-0000-0000014600a' || v.t)::uuid,
       'Perfil ' || v.n
  from (values (1, 1), (2, 1), (9, 2)) v(n, t);
insert into public.services (id, tenant_id, name, duration_minutes, price)
select ('00000000-0000-0000-0000-0000014600e' || t)::uuid, ('00000000-0000-0000-0000-0000014600a' || t)::uuid,
       'Corte', 30, 100
  from generate_series(1, 2) t;
insert into public.end_customers (id, tenant_id)
select ('00000000-0000-0000-0000-0000014600f' || t)::uuid, ('00000000-0000-0000-0000-0000014600a' || t)::uuid
  from generate_series(1, 2) t;

create function pg_temp.turno(p_n int, p_perfil int, p_dias int, p_estado text, p_evento text default null,
                              p_traspaso text default null, p_negocio int default 1)
returns void language sql as $$
  insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                               pending_expires_at, google_calendar_event_id, calendar_id_traspaso)
  values (('00000000-0000-0000-0000-00000146005' || p_n)::uuid,
          ('00000000-0000-0000-0000-0000014600a' || p_negocio)::uuid,
          ('00000000-0000-0000-0000-0000014600f' || p_negocio)::uuid,
          ('00000000-0000-0000-0000-0000014600e' || p_negocio)::uuid,
          ('00000000-0000-0000-0000-0000014600b' || p_perfil)::uuid,
          tstzrange(now() + make_interval(days => p_dias), now() + make_interval(days => p_dias, mins => 30)),
          p_estado, case when p_estado = 'pending' then now() + interval '1 hour' end, p_evento, p_traspaso)
$$;

-- A1: confirmados con evento (1, traspasado) y sin él (2); pasado (3), sin confirmar (4) y cancelado (5).
do $$ begin
  perform pg_temp.turno(1, 1, 1, 'confirmed', 'guardado146', 'tr146-uno');
  perform pg_temp.turno(2, 1, 2, 'confirmed');
  perform pg_temp.turno(3, 1, -3, 'confirmed', null, 'tr146-pasado');
  perform pg_temp.turno(4, 1, 4, 'pending', null, 'tr146-pendiente');
  perform pg_temp.turno(5, 1, 5, 'cancelled', null, 'tr146-cancelado');
  perform pg_temp.turno(6, 2, 6, 'confirmed', null, 'tr146-de-otro');
  perform pg_temp.turno(7, 9, 7, 'confirmed', null, 'tr146-otro-negocio', 2);
  perform vault.create_secret('{"refresh_token":"r"}', 'id-al-retirar-146');
end $$;
insert into public.tenant_integrations (tenant_id, integration_type, professional_id, secret_id)
select '00000000-0000-0000-0000-0000014600a1', 'google_calendar', '00000000-0000-0000-0000-0000014600b1', s.id
  from vault.secrets s where s.name = 'id-al-retirar-146';

create temp table antes as select id, calendar_id_traspaso from public.bookings
 where tenant_id in ('00000000-0000-0000-0000-0000014600a1', '00000000-0000-0000-0000-0000014600a2');

update public.professionals set is_active = false where id = '00000000-0000-0000-0000-0000014600b1';
set constraints all immediate;

select is(
  (select string_agg(right(b.id::text, 1), ' ' order by b.id) from public.bookings b join antes a using (id)
    where b.calendar_id_traspaso is distinct from a.calendar_id_traspaso),
  '1 2', 'solo cambian de id los turnos que entran al retiro');
select ok((select bool_and(calendar_id_traspaso ~ '^[0-9a-f]{32}$') and count(distinct calendar_id_traspaso) = 2
             from public.bookings where id in ('00000000-0000-0000-0000-000001460051',
                                               '00000000-0000-0000-0000-000001460052')),
  'cada uno con un id propio que Google acepta');
select set_eq(
  $$select event_id from public.calendar_retiro_eventos
     where tenant_id = '00000000-0000-0000-0000-0000014600a1'$$,
  $$values ('guardado146'),
           (substr(encode(sha256(convert_to(replace('00000000-0000-0000-0000-000001460051', '-', '') || ':guardado146', 'UTF8')), 'hex'), 1, 32)),
           ('tr146-uno'), ('00000000000000000000000001460052')$$,
  'el retiro se lleva los ids anteriores y ninguno de los nuevos');
select ok(not exists (select 1 from public.calendar_retiro_eventos e join public.bookings b
                          on b.id = e.booking_id and b.calendar_id_traspaso = e.event_id),
  'lo que se cree despues no esta anotado para borrar');

update public.professionals set is_active = true where id = '00000000-0000-0000-0000-0000014600b1';
do $$ begin
  perform set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000014600a1', true);
  perform public.store_professional_integration(
    'google_calendar', '00000000-0000-0000-0000-0000014600b1', '{"calendar_id": "primary"}', '{}');
end $$;
select is((select count(*) from public.notification_outbox
            where tenant_id = '00000000-0000-0000-0000-0000014600a1' and template = 'sincronizacion_calendar'), 0::bigint,
  'volver a conectar no carga lo ya agendado');
select is(
  (select count(*) from public.bookings b join antes a using (id)
    where b.calendar_id_traspaso is distinct from a.calendar_id_traspaso), 2::bigint,
  'ni vuelve a cambiar ids');
-- El retiro se cierra sin haber podido borrar nada, con la cuenta ya vuelta a conectar.
update public.calendar_retiros set proximo_intento_at = now() - interval '1 second'
 where tenant_id = '00000000-0000-0000-0000-0000014600a1';
select is((select public.cerrar_retiro_calendar(c.id, c.intentos) from public.reclamar_retiro_calendar(600) c), 2,
  'quedan dos turnos con su evento sin borrar');
select is((select count(*) from public.calendar_retiro_eventos
            where tenant_id = '00000000-0000-0000-0000-0000014600a1'), 4::bigint, 'y sus ids siguen anotados');
select ok((select count(*) = 4 from public.calendar_scrub_targets_core(
             '00000000-0000-0000-0000-0000014600a1', '00000000-0000-0000-0000-0000014600f1', 'staff') t
            join public.tenant_integrations ti on ti.id = t.integration_id
           where ti.professional_id = '00000000-0000-0000-0000-0000014600b1'
             and t.google_calendar_event_id in ('guardado146', 'tr146-uno', '00000000000000000000000001460052',
               substr(encode(sha256(convert_to(replace('00000000-0000-0000-0000-000001460051', '-', '') || ':guardado146', 'UTF8')), 'hex'), 1, 32))),
  'anonimizar al cliente alcanza los eventos viejos por la conexion nueva');
select * from finish();
rollback;
