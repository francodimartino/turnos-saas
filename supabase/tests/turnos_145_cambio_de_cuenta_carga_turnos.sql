-- Google Calendar: al cambiar de cuenta de Google, los turnos futuros pasan al calendario nuevo.
--
-- Qué prueba: reemplazar la conexión por otra cuenta de Google encola una sincronización por cada turno futuro
-- confirmado del profesional, y de ninguno más (pasados, pendientes, cancelados, atendidos, de otra persona o de otro
-- negocio); la primera conexión, reconectar la misma cuenta, no conocer alguna de las dos, conectar después de
-- desconectar a mano y una conexión rechazada no encolan nada; cada cambio les da a esos turnos un id de evento nuevo,
-- que no es el que se retira del calendario anterior; y muchos turnos se reparten en el tiempo.
begin;
select plan(19);

insert into auth.users (id, email) values
  ('00000000-0000-0000-0000-0000014500c1', 'c1.145@ejemplo.invalid'),
  ('00000000-0000-0000-0000-0000014500c2', 'c2.145@ejemplo.invalid');
insert into public.tenants (id, name, slug, status) values
  ('00000000-0000-0000-0000-0000014500a1', 'A', 'carga-al-cambiar-a', 'active'),
  ('00000000-0000-0000-0000-0000014500a2', 'B', 'carga-al-cambiar-b', 'active');
-- c1 es owner en los dos negocios; c2, personal de A sin permisos.
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, is_active, aceptada_at)
select ('00000000-0000-0000-0000-0000014500d' || v.n)::uuid, ('00000000-0000-0000-0000-0000014500a' || v.t)::uuid,
       ('00000000-0000-0000-0000-0000014500c' || v.c)::uuid, v.dueno, true, now()
  from (values (1, 1, 1, true), (2, 2, 1, true), (3, 1, 2, false)) v(n, t, c, dueno);
-- b1 y b2 en A, b9 en B.
insert into public.professionals (id, tenant_id, name)
select ('00000000-0000-0000-0000-0000014500b' || v.n)::uuid, ('00000000-0000-0000-0000-0000014500a' || v.t)::uuid,
       'Perfil ' || v.n
  from (values (1, 1), (2, 1), (9, 2)) v(n, t);
insert into public.services (id, tenant_id, name, duration_minutes, price)
select ('00000000-0000-0000-0000-0000014500e' || t)::uuid, ('00000000-0000-0000-0000-0000014500a' || t)::uuid,
       'Corte', 30, 100
  from generate_series(1, 2) t;
insert into public.end_customers (id, tenant_id)
select ('00000000-0000-0000-0000-0000014500f' || t)::uuid, ('00000000-0000-0000-0000-0000014500a' || t)::uuid
  from generate_series(1, 2) t;

create function pg_temp.turno(p_n int, p_perfil int, p_inicio timestamptz, p_estado text, p_negocio int default 1)
returns void language sql as $$
  insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                               pending_expires_at)
  values (('00000000-0000-0000-0000-000001450' || lpad(p_n::text, 3, '0'))::uuid,
          ('00000000-0000-0000-0000-0000014500a' || p_negocio)::uuid,
          ('00000000-0000-0000-0000-0000014500f' || p_negocio)::uuid,
          ('00000000-0000-0000-0000-0000014500e' || p_negocio)::uuid,
          ('00000000-0000-0000-0000-0000014500b' || p_perfil)::uuid,
          tstzrange(p_inicio, p_inicio + interval '30 minutes'), p_estado,
          case when p_estado = 'pending' then now() + interval '1 hour' end)
$$;

-- A1: dos confirmados futuros (1 y 2) y uno de cada caso que no va; A2 y el negocio B, uno confirmado cada uno.
select pg_temp.turno(1, 1, '2031-03-01 10:00+00', 'confirmed');
select pg_temp.turno(2, 1, '2031-03-02 10:00+00', 'confirmed');
select pg_temp.turno(3, 1, '2020-03-01 10:00+00', 'confirmed');
select pg_temp.turno(4, 1, '2031-03-03 10:00+00', 'pending');
select pg_temp.turno(5, 1, '2031-03-04 10:00+00', 'cancelled');
select pg_temp.turno(6, 1, '2031-03-05 10:00+00', 'completed');
select pg_temp.turno(7, 2, '2031-03-01 10:00+00', 'confirmed');
select pg_temp.turno(8, 9, '2031-03-01 10:00+00', 'confirmed', 2);

create function pg_temp.conectar(p_perfil int, p_google text default null, p_negocio int default 1, p_cuenta int default 1)
returns text language plpgsql as $$
begin
  perform set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000014500a' || p_negocio, true);
  perform set_config('app.current_actor_id', '00000000-0000-0000-0000-0000014500c' || p_cuenta, true);
  begin
    perform public.store_professional_integration(
      'google_calendar', ('00000000-0000-0000-0000-0000014500b' || p_perfil)::uuid,
      jsonb_strip_nulls(jsonb_build_object('calendar_id', 'primary', 'cuenta_google', p_google)), '{}');
  exception when insufficient_privilege then
    return 'rechazada';
  end;
  perform set_config('app.current_actor_id', '', true);
  return 'ok';
end
$$;

-- Los turnos pedidos desde la última vez que se preguntó.
create function pg_temp.pedidos() returns text language plpgsql as $$
declare
  v_pedidos text;
begin
  with borradas as (
    delete from public.notification_outbox o
     where o.tenant_id in ('00000000-0000-0000-0000-0000014500a1', '00000000-0000-0000-0000-0000014500a2')
       and o.destino = 'negocio' and o.template = 'sincronizacion_calendar'
    returning right(o.params ->> 'booking_id', 3)::int as n, right(o.tenant_id::text, 1) as negocio
  )
  select coalesce(string_agg(negocio || ':' || n, ' ' order by negocio, n), '') into v_pedidos from borradas;
  return v_pedidos;
end
$$;

-- Los turnos con id de evento renovado desde que se crearon.
create function pg_temp.renovados() returns text language sql as $$
  select coalesce(string_agg(right(b.id::text, 3)::int::text, ' ' order by b.id), '') from public.bookings b
   where b.tenant_id in ('00000000-0000-0000-0000-0000014500a1', '00000000-0000-0000-0000-0000014500a2')
     and b.calendar_id_traspaso ~ '^[0-9a-f]{32}$'
$$;

do $$ begin
  perform pg_temp.conectar(1, 'google-uno');
  perform pg_temp.conectar(2, 'google-dos-a');
  perform pg_temp.conectar(9, 'google-uno', 2);
end $$;
select is(pg_temp.pedidos(), '', 'la primera conexion no carga lo ya agendado');
do $$ begin perform pg_temp.conectar(1, 'google-uno'); end $$;
select is(pg_temp.pedidos(), '', 'reconectar la misma cuenta tampoco');
select is(pg_temp.renovados(), '', 'ni cambia ningun id de evento');
select is(pg_temp.conectar(1, 'google-nueva'), 'ok', 'se cambia de cuenta de Google');
select is(pg_temp.pedidos(), '1:1 1:2',
  'se piden los confirmados futuros de ese perfil, una vez cada uno, y de nadie mas');
select is((select count(*) from public.calendar_retiro_eventos e join public.calendar_retiros r on r.id = e.retiro_id
            where r.cuenta_google = 'google-uno'), 2::bigint, 'y el retiro del calendario anterior tiene los mismos');
select is(pg_temp.renovados(), '1 2', 'solo esos turnos pasan a un id de evento nuevo');
select set_eq(
  $$select e.event_id from public.calendar_retiro_eventos e join public.calendar_retiros r on r.id = e.retiro_id
     where r.cuenta_google = 'google-uno'$$,
  $$values ('00000000000000000000000001450001'), ('00000000000000000000000001450002')$$,
  'del calendario anterior se retiran los ids de antes, no los nuevos');
create temp table antes as
  select id, calendar_id_traspaso from public.bookings
   where tenant_id = '00000000-0000-0000-0000-0000014500a1' and calendar_id_traspaso is not null;
do $$ begin perform pg_temp.conectar(1, 'google-uno'); end $$;
select is((select count(*) from antes a join public.bookings b using (id)
            where b.calendar_id_traspaso is distinct from a.calendar_id_traspaso), 2::bigint,
  'volver a la cuenta anterior tambien les da un id nuevo');
select ok(not exists (select 1 from public.bookings b
                       where b.tenant_id = '00000000-0000-0000-0000-0000014500a1'
                         and b.calendar_id_traspaso = replace(b.id::text, '-', '')),
  'que no es el que se borro de esa cuenta');
select is(pg_temp.pedidos(), '1:1 1:2', 'y los vuelve a pedir');

-- Sin conocer alguna de las dos no se sabe si es la misma: cargar podria repetir eventos.
do $$ begin perform pg_temp.conectar(1); end $$;
select is(pg_temp.pedidos(), '', 'si no se conoce la cuenta nueva no se carga nada');
do $$ begin perform pg_temp.conectar(1, 'google-tres'); end $$;
select is(pg_temp.pedidos(), '', 'si no se conoce la anterior tampoco');

-- Desconectar a mano deja los eventos en el calendario anterior: la conexión siguiente cuenta como primera.
do $$ begin
  perform set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000014500a1', true);
  perform public.desconectar_calendar_en_cola('00000000-0000-0000-0000-0000014500b1');
  perform pg_temp.conectar(1, 'google-cuatro');
end $$;
select is(pg_temp.pedidos(), '', 'conectar despues de desconectar a mano no carga nada');

select is(pg_temp.conectar(1, 'google-cinco', 1, 2), 'rechazada', 'quien no puede conectar no cambia la cuenta');
select is(pg_temp.pedidos(), '', 'y no deja nada encolado');

do $$ begin perform pg_temp.conectar(9, 'google-otra', 2); end $$;
select is(pg_temp.pedidos(), '2:8', 'el cambio en un negocio solo pide lo de ese negocio');

-- Muchos turnos: 2 que ya estaban y 10 más, de a 5 por segundo, los más próximos primero.
select pg_temp.turno(100 + n, 1, '2031-04-01 10:00+00'::timestamptz + n * interval '1 day', 'confirmed')
  from generate_series(1, 10) n;
do $$ begin perform pg_temp.conectar(1, 'google-seis'); end $$;
select is((select string_agg(s::text, ' ' order by s) from (
             select extract(epoch from o.next_attempt_at - now())::int as s
               from public.notification_outbox o
              where o.tenant_id = '00000000-0000-0000-0000-0000014500a1'
                and o.template = 'sincronizacion_calendar') x),
  '0 0 0 0 0 1 1 1 1 1 2 2', 'los pedidos se reparten en el tiempo');
select results_eq(
  $$select right(o.params ->> 'booking_id', 3)::int from public.notification_outbox o
     where o.tenant_id = '00000000-0000-0000-0000-0000014500a1' and o.template = 'sincronizacion_calendar'
       and o.next_attempt_at = now() order by 1$$,
  $$values (1), (2), (101), (102), (103)$$, 'primero los turnos mas proximos');
select * from finish();
rollback;
