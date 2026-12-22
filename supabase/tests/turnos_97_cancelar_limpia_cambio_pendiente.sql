-- Cancelar un turno con un cambio de horario pendiente: la propuesta se descarta en la misma sentencia y nunca queda un
-- turno cancelado con propuesta. Cubre cancelar con cambio vigente, sin cambio, con cambio vencido (antes y después de
-- que corra el job de vencimiento), la secuencia de dos pedidos sobre el mismo turno (lo que pasa con dos procesos a la
-- vez, que se serializan por el candado de la fila), que los avisos de vencimiento no se dupliquen, el aislamiento
-- entre negocios y los permisos por rol.
begin;
select plan(26);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['scheduler_job', 'bot_service', 'dashboard_service', 'web_reservas', 'enviador'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

-- Ejecuta p_sql (una consulta que devuelve un único texto) con el rol p_rol y el contexto de negocio p_ctx (nulo = sin
-- contexto). Devuelve el texto o 'err <sqlstate>'. Siempre vuelve al rol original.
create function pg_temp.como(p_rol text, p_ctx uuid, p_sql text) returns text
language plpgsql as $$
declare
  v_res text;
begin
  perform set_config('app.current_tenant_id', coalesce(p_ctx::text, ''), true);
  execute format('set role %I', p_rol);
  begin
    execute p_sql into v_res;
  exception when others then
    reset role;
    perform set_config('app.current_tenant_id', '', true);
    return 'err ' || sqlstate;
  end;
  reset role;
  perform set_config('app.current_tenant_id', '', true);
  return v_res;
end
$$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000097a1', 'A', 'canc-cambio-a'),
  ('00000000-0000-0000-0000-0000000097a2', 'B', 'canc-cambio-b');
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000000097b1', '00000000-0000-0000-0000-0000000097a1', 'PA'),
  ('00000000-0000-0000-0000-0000000097b2', '00000000-0000-0000-0000-0000000097a2', 'PB');
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  ('00000000-0000-0000-0000-0000000097e1', '00000000-0000-0000-0000-0000000097a1', 'Corte', 30, 100),
  ('00000000-0000-0000-0000-0000000097e2', '00000000-0000-0000-0000-0000000097a2', 'Corte', 30, 100);
insert into public.end_customers (id, tenant_id) values
  ('00000000-0000-0000-0000-0000000097c1', '00000000-0000-0000-0000-0000000097a1'),
  ('00000000-0000-0000-0000-0000000097c2', '00000000-0000-0000-0000-0000000097a2');
insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) values
  ('00000000-0000-0000-0000-0000000097a1', '00000000-0000-0000-0000-0000000097c1', 'telegram', 'cc-c1', now());

-- Turnos confirmados del negocio A (días distintos del mismo profesional) y uno del negocio B:
--   971 cambio vigente | 972 sin cambio | 973 cambio vencido, original futuro | 974 cambio vencido, original pasado
--   975 cambio vencido, original futuro (primero corre el job) | 976 cambio vigente que se cancela dos veces
--   977 cambio vigente del negocio A que B intenta cancelar | 981 negocio B con cambio vigente
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status) values
  ('00000000-0000-0000-0000-000000097971', '00000000-0000-0000-0000-0000000097a1', '00000000-0000-0000-0000-0000000097c1', '00000000-0000-0000-0000-0000000097e1', '00000000-0000-0000-0000-0000000097b1', tstzrange('2031-04-01 10:00+00', '2031-04-01 10:30+00'), 'confirmed'),
  ('00000000-0000-0000-0000-000000097972', '00000000-0000-0000-0000-0000000097a1', '00000000-0000-0000-0000-0000000097c1', '00000000-0000-0000-0000-0000000097e1', '00000000-0000-0000-0000-0000000097b1', tstzrange('2031-04-02 10:00+00', '2031-04-02 10:30+00'), 'confirmed'),
  ('00000000-0000-0000-0000-000000097973', '00000000-0000-0000-0000-0000000097a1', '00000000-0000-0000-0000-0000000097c1', '00000000-0000-0000-0000-0000000097e1', '00000000-0000-0000-0000-0000000097b1', tstzrange('2031-04-03 10:00+00', '2031-04-03 10:30+00'), 'confirmed'),
  ('00000000-0000-0000-0000-000000097974', '00000000-0000-0000-0000-0000000097a1', '00000000-0000-0000-0000-0000000097c1', '00000000-0000-0000-0000-0000000097e1', '00000000-0000-0000-0000-0000000097b1', tstzrange(now() - interval '2 hours', now() - interval '90 minutes'), 'confirmed'),
  ('00000000-0000-0000-0000-000000097975', '00000000-0000-0000-0000-0000000097a1', '00000000-0000-0000-0000-0000000097c1', '00000000-0000-0000-0000-0000000097e1', '00000000-0000-0000-0000-0000000097b1', tstzrange('2031-04-05 10:00+00', '2031-04-05 10:30+00'), 'confirmed'),
  ('00000000-0000-0000-0000-000000097976', '00000000-0000-0000-0000-0000000097a1', '00000000-0000-0000-0000-0000000097c1', '00000000-0000-0000-0000-0000000097e1', '00000000-0000-0000-0000-0000000097b1', tstzrange('2031-04-06 10:00+00', '2031-04-06 10:30+00'), 'confirmed'),
  ('00000000-0000-0000-0000-000000097977', '00000000-0000-0000-0000-0000000097a1', '00000000-0000-0000-0000-0000000097c1', '00000000-0000-0000-0000-0000000097e1', '00000000-0000-0000-0000-0000000097b1', tstzrange('2031-04-07 10:00+00', '2031-04-07 10:30+00'), 'confirmed'),
  ('00000000-0000-0000-0000-000000097981', '00000000-0000-0000-0000-0000000097a2', '00000000-0000-0000-0000-0000000097c2', '00000000-0000-0000-0000-0000000097e2', '00000000-0000-0000-0000-0000000097b2', tstzrange('2031-04-01 10:00+00', '2031-04-01 10:30+00'), 'confirmed');

update public.bookings b
   set starts_at_propuesto = v.propuesto, ends_at_propuesto = v.propuesto + interval '30 minutes',
       cambio_pendiente_expira_at = v.expira
  from (values
    ('00000000-0000-0000-0000-000000097971'::uuid, '2031-05-01 10:00+00'::timestamptz, now() + interval '1 hour'),
    ('00000000-0000-0000-0000-000000097973'::uuid, '2031-05-03 10:00+00'::timestamptz, now() - interval '1 minute'),
    ('00000000-0000-0000-0000-000000097974'::uuid, '2031-05-04 10:00+00'::timestamptz, now() - interval '1 minute'),
    ('00000000-0000-0000-0000-000000097975'::uuid, '2031-05-05 10:00+00'::timestamptz, now() - interval '1 minute'),
    ('00000000-0000-0000-0000-000000097976'::uuid, '2031-05-06 10:00+00'::timestamptz, now() + interval '1 hour'),
    ('00000000-0000-0000-0000-000000097977'::uuid, '2031-05-07 10:00+00'::timestamptz, now() + interval '1 hour'),
    ('00000000-0000-0000-0000-000000097981'::uuid, '2031-05-08 10:00+00'::timestamptz, now() + interval '1 hour')
  ) as v (id, propuesto, expira)
 where b.id = v.id;

-- Cancelar como lo hacen los backends: un UPDATE de status con el rol y el contexto del negocio. Devuelve cuántas filas tocó.
create function pg_temp.cancelar(p_rol text, p_tenant uuid, p_booking uuid) returns text
language sql as $$
  select pg_temp.como(p_rol, p_tenant, format(
    $q$with u as (update public.bookings set status = 'cancelled' where id = %L returning 1) select count(*)::text from u$q$,
    p_booking));
$$;

create function pg_temp.estado(p_booking uuid) returns text
language sql as $$
  select status || ':' || (starts_at_propuesto is null)::text || ':' || (ends_at_propuesto is null)::text
         || ':' || (cambio_pendiente_expira_at is null)::text
    from public.bookings where id = p_booking;
$$;

-- ---------------------------------------------------------------------------------------------------------------
-- Cancelar con cambio vigente, sin cambio, con cambio vencido
-- ---------------------------------------------------------------------------------------------------------------
select is(pg_temp.estado('00000000-0000-0000-0000-000000097971'), 'confirmed:false:false:false',  -- 1
  'punto de partida: el turno 971 tiene un cambio pendiente');
select is(pg_temp.cancelar('dashboard_service', '00000000-0000-0000-0000-0000000097a1', '00000000-0000-0000-0000-000000097971'), '1',  -- 2
  'el negocio cancela un turno con cambio pendiente vigente');
select is(pg_temp.estado('00000000-0000-0000-0000-000000097971'), 'cancelled:true:true:true',  -- 3
  'cancelar descarta el cambio pendiente completo (las tres columnas)');
select is(pg_temp.cancelar('dashboard_service', '00000000-0000-0000-0000-0000000097a1', '00000000-0000-0000-0000-000000097972'), '1',  -- 4
  'cancelar un turno sin cambio pendiente sigue funcionando');
select is(pg_temp.estado('00000000-0000-0000-0000-000000097972'), 'cancelled:true:true:true',  -- 5
  'sin cambio pendiente: cancelado y sin propuesta');
select is(pg_temp.cancelar('web_reservas', '00000000-0000-0000-0000-0000000097a1', '00000000-0000-0000-0000-000000097973'), '1',  -- 6
  'la web cancela un turno con cambio vencido que el job todavía no revirtió');
select is(pg_temp.estado('00000000-0000-0000-0000-000000097973'), 'cancelled:true:true:true',  -- 7
  'con cambio vencido: cancelado y sin propuesta');
select is(pg_temp.cancelar('bot_service', '00000000-0000-0000-0000-0000000097a1', '00000000-0000-0000-0000-000000097974'), '1',  -- 8
  'el bot cancela un turno con cambio vencido y horario original pasado');
select is(pg_temp.estado('00000000-0000-0000-0000-000000097974'), 'cancelled:true:true:true',  -- 9
  'original pasado y cambio vencido: cancelado y sin propuesta');

-- ---------------------------------------------------------------------------------------------------------------
-- El job de vencimiento después de cancelar: no vuelve a procesarlos ni duplica avisos
-- ---------------------------------------------------------------------------------------------------------------
create temp table corrida as
select pg_temp.como('scheduler_job', null, $q$
  select coalesce(string_agg(right(r.booking_id::text, 3), ',' order by r.booking_id), '')
    from public.revert_expired_booking_changes('00000000-0000-0000-0000-0000000097a1') r
$q$) as res;
select is((select res from corrida), '975',  -- 10
  'el job solo procesa el cambio vencido que sigue confirmado (973 y 974 ya estaban cancelados por el pedido de la persona)');
select is((select count(*)::int from public.notification_outbox o  -- 11
            where o.params ->> 'booking_id' in ('00000000-0000-0000-0000-000000097973', '00000000-0000-0000-0000-000000097974')),
  0, 'los turnos cancelados a mano antes del job no reciben ningún aviso de cambio vencido');
select is((select count(*)::int from public.audit_log  -- 12
            where action = 'booking_change_expired' and entity_id in ('00000000-0000-0000-0000-000000097973', '00000000-0000-0000-0000-000000097974')),
  0, 'ni dejan fila de auditoría de vencimiento');
select is((select count(*)::int from public.notification_outbox o  -- 13
            where o.params ->> 'booking_id' = '00000000-0000-0000-0000-000000097975'),
  1, 'el turno que sí procesa el job recibe un solo aviso de vencimiento');

create temp table corrida2 as
select pg_temp.como('scheduler_job', null, $q$
  select coalesce(string_agg(right(r.booking_id::text, 3), ',' order by r.booking_id), '')
    from public.revert_expired_booking_changes('00000000-0000-0000-0000-0000000097a1') r
$q$) as res;
select is((select res from corrida2), '',  -- 14
  'una segunda corrida del job no encuentra nada que procesar');
select is((select count(*)::int from public.notification_outbox o  -- 15
            where o.params ->> 'booking_id' = '00000000-0000-0000-0000-000000097975'),
  1, 'la segunda corrida no duplica el aviso');

-- ---------------------------------------------------------------------------------------------------------------
-- Dos pedidos sobre el mismo turno (en producción se serializan por el candado de la fila: el segundo ve el resultado
-- del primero y no cambia nada)
-- ---------------------------------------------------------------------------------------------------------------
select is(pg_temp.estado('00000000-0000-0000-0000-000000097975'), 'confirmed:true:true:true',  -- 16
  'después del job, el turno revertido sigue confirmado y sin propuesta');
select is(pg_temp.cancelar('dashboard_service', '00000000-0000-0000-0000-0000000097a1', '00000000-0000-0000-0000-000000097975'), '1',  -- 17
  'cancelar después de que el job revirtió el cambio funciona');
select is(pg_temp.cancelar('dashboard_service', '00000000-0000-0000-0000-0000000097a1', '00000000-0000-0000-0000-000000097976'), '1',  -- 18
  'primer pedido de cancelación sobre el turno 976');
select is(pg_temp.cancelar('web_reservas', '00000000-0000-0000-0000-0000000097a1', '00000000-0000-0000-0000-000000097976'), '1',  -- 19
  'el segundo pedido sobre el mismo turno es idempotente (cancelado a cancelado no es transición): no falla ni deja nada a medias');
select is(pg_temp.estado('00000000-0000-0000-0000-000000097976'), 'cancelled:true:true:true',  -- 20
  'el turno queda cancelado y sin propuesta');

-- ---------------------------------------------------------------------------------------------------------------
-- Un cancelado no admite un cambio pendiente: lo impide el constraint
-- ---------------------------------------------------------------------------------------------------------------
select throws_ok($$update public.bookings set starts_at_propuesto = '2031-06-01 10:00+00',
    ends_at_propuesto = '2031-06-01 10:30+00', cambio_pendiente_expira_at = now() + interval '1 hour'
  where id = '00000000-0000-0000-0000-000000097971'$$,  -- 21
  '23514', null, 'un turno cancelado no puede volver a tener un cambio pendiente');

-- ---------------------------------------------------------------------------------------------------------------
-- Aislamiento entre negocios y permisos por rol
-- ---------------------------------------------------------------------------------------------------------------
select is(pg_temp.cancelar('dashboard_service', '00000000-0000-0000-0000-0000000097a2', '00000000-0000-0000-0000-000000097977'), '0',  -- 22
  'desde el negocio B no se puede cancelar el turno de A (no lo ve)');
select is(pg_temp.estado('00000000-0000-0000-0000-000000097977'), 'confirmed:false:false:false',  -- 23
  'el turno de A conserva su estado y su cambio pendiente');
select is(pg_temp.cancelar('dashboard_service', null, '00000000-0000-0000-0000-000000097977'), '0',  -- 24
  'sin contexto de negocio tampoco se cancela nada');
select is(pg_temp.cancelar('enviador', '00000000-0000-0000-0000-0000000097a1', '00000000-0000-0000-0000-000000097977'), 'err 42501',  -- 25
  'el enviador no tiene permiso para modificar turnos');
select is(pg_temp.estado('00000000-0000-0000-0000-000000097981'), 'confirmed:false:false:false',  -- 26
  'el turno del negocio B no se tocó en ninguna de las pruebas');

select * from finish();
rollback;
