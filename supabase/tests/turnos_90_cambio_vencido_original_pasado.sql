-- Cambio de horario pendiente que vence: si el horario original del turno ya pasó, el turno se cancela (no vuelve a
-- un horario pasado) y se encolan el aviso a la persona y el aviso al negocio; si el original no pasó, vuelve como
-- siempre. Borde exacto: el original que empieza ahora mismo (now() es estable dentro de la transacción) ya pasó.
-- Cubre también: auditoría, idempotencia, aislamiento entre negocios y permisos por rol.
begin;
select plan(36);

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
  ('00000000-0000-0000-0000-0000000090a1', 'A', 'venc-orig-a'),
  ('00000000-0000-0000-0000-0000000090a2', 'B', 'venc-orig-b'),
  ('00000000-0000-0000-0000-0000000090a3', 'S', 'venc-orig-s');
update public.tenants set status = 'suspended' where id = '00000000-0000-0000-0000-0000000090a3';

insert into public.professionals (id, tenant_id, name)
select ('00000000-0000-0000-0000-0000000090b' || p.n)::uuid, p.tenant, 'P' || p.n
  from (values (1, '00000000-0000-0000-0000-0000000090a1'::uuid), (2, '00000000-0000-0000-0000-0000000090a1'::uuid),
               (3, '00000000-0000-0000-0000-0000000090a1'::uuid), (4, '00000000-0000-0000-0000-0000000090a1'::uuid),
               (5, '00000000-0000-0000-0000-0000000090a1'::uuid), (6, '00000000-0000-0000-0000-0000000090a1'::uuid),
               (7, '00000000-0000-0000-0000-0000000090a2'::uuid), (8, '00000000-0000-0000-0000-0000000090a3'::uuid))
       as p (n, tenant);
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  ('00000000-0000-0000-0000-0000000090e1', '00000000-0000-0000-0000-0000000090a1', 'Corte', 30, 100),
  ('00000000-0000-0000-0000-0000000090e2', '00000000-0000-0000-0000-0000000090a2', 'Corte', 30, 100),
  ('00000000-0000-0000-0000-0000000090e3', '00000000-0000-0000-0000-0000000090a3', 'Corte', 30, 100);
-- c1: Telegram y email; c2 (B): solo email; c3 (A): sin ningún canal; c4 (negocio suspendido): Telegram
insert into public.end_customers (id, tenant_id) values
  ('00000000-0000-0000-0000-0000000090c1', '00000000-0000-0000-0000-0000000090a1'),
  ('00000000-0000-0000-0000-0000000090c2', '00000000-0000-0000-0000-0000000090a2'),
  ('00000000-0000-0000-0000-0000000090c3', '00000000-0000-0000-0000-0000000090a1'),
  ('00000000-0000-0000-0000-0000000090c4', '00000000-0000-0000-0000-0000000090a3');
insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) values
  ('00000000-0000-0000-0000-0000000090a1', '00000000-0000-0000-0000-0000000090c1', 'telegram', 'vo-c1', now()),
  ('00000000-0000-0000-0000-0000000090a1', '00000000-0000-0000-0000-0000000090c1', 'email', 'vo-c1@example.com', now()),
  ('00000000-0000-0000-0000-0000000090a2', '00000000-0000-0000-0000-0000000090c2', 'email', 'vo-c2@example.com', now()),
  ('00000000-0000-0000-0000-0000000090a3', '00000000-0000-0000-0000-0000000090c4', 'telegram', 'vo-c4', now());

-- Turnos confirmados (un profesional distinto cuando los horarios se pisarían).
--   901 original pasado | 902 original que empieza exactamente ahora | 903 original un microsegundo en el futuro
--   904 original futuro | 905 sin cambio pendiente (ya resuelto), original pasado | 906 cambio todavía vigente
--   907 original pasado, ficha sin canales | 908 original pasado, misma ficha que 901 y 902
--   911 negocio B, original pasado | 912 negocio B, original futuro | 921 negocio suspendido, original pasado
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status) values
  ('00000000-0000-0000-0000-000000090901', '00000000-0000-0000-0000-0000000090a1', '00000000-0000-0000-0000-0000000090c1', '00000000-0000-0000-0000-0000000090e1', '00000000-0000-0000-0000-0000000090b1', tstzrange(now() - interval '2 hours', now() - interval '90 minutes'), 'confirmed'),
  ('00000000-0000-0000-0000-000000090902', '00000000-0000-0000-0000-0000000090a1', '00000000-0000-0000-0000-0000000090c1', '00000000-0000-0000-0000-0000000090e1', '00000000-0000-0000-0000-0000000090b2', tstzrange(now(), now() + interval '30 minutes'), 'confirmed'),
  ('00000000-0000-0000-0000-000000090903', '00000000-0000-0000-0000-0000000090a1', '00000000-0000-0000-0000-0000000090c1', '00000000-0000-0000-0000-0000000090e1', '00000000-0000-0000-0000-0000000090b3', tstzrange(now() + interval '1 microsecond', now() + interval '30 minutes'), 'confirmed'),
  ('00000000-0000-0000-0000-000000090904', '00000000-0000-0000-0000-0000000090a1', '00000000-0000-0000-0000-0000000090c1', '00000000-0000-0000-0000-0000000090e1', '00000000-0000-0000-0000-0000000090b4', tstzrange('2031-02-01 10:00+00', '2031-02-01 10:30+00'), 'confirmed'),
  ('00000000-0000-0000-0000-000000090905', '00000000-0000-0000-0000-0000000090a1', '00000000-0000-0000-0000-0000000090c1', '00000000-0000-0000-0000-0000000090e1', '00000000-0000-0000-0000-0000000090b5', tstzrange(now() - interval '3 hours', now() - interval '150 minutes'), 'confirmed'),
  ('00000000-0000-0000-0000-000000090906', '00000000-0000-0000-0000-0000000090a1', '00000000-0000-0000-0000-0000000090c1', '00000000-0000-0000-0000-0000000090e1', '00000000-0000-0000-0000-0000000090b6', tstzrange(now() - interval '4 hours', now() - interval '210 minutes'), 'confirmed'),
  ('00000000-0000-0000-0000-000000090907', '00000000-0000-0000-0000-0000000090a1', '00000000-0000-0000-0000-0000000090c3', '00000000-0000-0000-0000-0000000090e1', '00000000-0000-0000-0000-0000000090b1', tstzrange(now() - interval '5 hours', now() - interval '270 minutes'), 'confirmed'),
  ('00000000-0000-0000-0000-000000090908', '00000000-0000-0000-0000-0000000090a1', '00000000-0000-0000-0000-0000000090c1', '00000000-0000-0000-0000-0000000090e1', '00000000-0000-0000-0000-0000000090b2', tstzrange(now() - interval '1 day', now() - interval '1 day' + interval '30 minutes'), 'confirmed'),
  ('00000000-0000-0000-0000-000000090911', '00000000-0000-0000-0000-0000000090a2', '00000000-0000-0000-0000-0000000090c2', '00000000-0000-0000-0000-0000000090e2', '00000000-0000-0000-0000-0000000090b7', tstzrange(now() - interval '2 hours', now() - interval '90 minutes'), 'confirmed'),
  ('00000000-0000-0000-0000-000000090912', '00000000-0000-0000-0000-0000000090a2', '00000000-0000-0000-0000-0000000090c2', '00000000-0000-0000-0000-0000000090e2', '00000000-0000-0000-0000-0000000090b7', tstzrange('2031-03-01 10:00+00', '2031-03-01 10:30+00'), 'confirmed'),
  ('00000000-0000-0000-0000-000000090921', '00000000-0000-0000-0000-0000000090a3', '00000000-0000-0000-0000-0000000090c4', '00000000-0000-0000-0000-0000000090e3', '00000000-0000-0000-0000-0000000090b8', tstzrange(now() - interval '2 hours', now() - interval '90 minutes'), 'confirmed');

-- Cambios pendientes vencidos hace un minuto (uno vigente: 906)
update public.bookings b
   set starts_at_propuesto = v.propuesto, ends_at_propuesto = v.propuesto + interval '30 minutes',
       cambio_pendiente_expira_at = v.expira
  from (values
    ('00000000-0000-0000-0000-000000090901'::uuid, '2031-01-01 10:00+00'::timestamptz, now() - interval '1 minute'),
    ('00000000-0000-0000-0000-000000090907'::uuid, '2031-01-02 10:00+00'::timestamptz, now() - interval '1 minute'),
    ('00000000-0000-0000-0000-000000090902'::uuid, '2031-01-03 10:00+00'::timestamptz, now() - interval '1 minute'),
    ('00000000-0000-0000-0000-000000090908'::uuid, '2031-01-04 10:00+00'::timestamptz, now() - interval '1 minute'),
    ('00000000-0000-0000-0000-000000090903'::uuid, '2031-01-05 10:00+00'::timestamptz, now() - interval '1 minute'),
    ('00000000-0000-0000-0000-000000090904'::uuid, '2031-01-06 10:00+00'::timestamptz, now() - interval '1 minute'),
    ('00000000-0000-0000-0000-000000090906'::uuid, '2031-01-07 10:00+00'::timestamptz, now() + interval '1 hour'),
    ('00000000-0000-0000-0000-000000090911'::uuid, '2031-01-08 10:00+00'::timestamptz, now() - interval '1 minute'),
    ('00000000-0000-0000-0000-000000090912'::uuid, '2031-01-09 10:00+00'::timestamptz, now() - interval '1 minute'),
    ('00000000-0000-0000-0000-000000090921'::uuid, '2031-01-10 10:00+00'::timestamptz, now() - interval '1 minute')
  ) as v (id, propuesto, expira)
 where b.id = v.id;

-- ---------------------------------------------------------------------------------------------------------------
-- Permisos: solo scheduler_job ejecuta la función; la firma, el tipo de retorno y la forma de definirla
-- ---------------------------------------------------------------------------------------------------------------
select ok(  -- 1
  has_function_privilege('scheduler_job', 'public.revert_expired_booking_changes(uuid)', 'execute'),
  'scheduler_job ejecuta revert_expired_booking_changes(uuid)');
select ok(  -- 2
  not has_function_privilege('bot_service', 'public.revert_expired_booking_changes(uuid)', 'execute')
  and not has_function_privilege('dashboard_service', 'public.revert_expired_booking_changes(uuid)', 'execute')
  and not has_function_privilege('web_reservas', 'public.revert_expired_booking_changes(uuid)', 'execute')
  and not has_function_privilege('enviador', 'public.revert_expired_booking_changes(uuid)', 'execute')
  and not has_function_privilege('anon', 'public.revert_expired_booking_changes(uuid)', 'execute')
  and not has_function_privilege('authenticated', 'public.revert_expired_booking_changes(uuid)', 'execute')
  and not has_function_privilege('service_role', 'public.revert_expired_booking_changes(uuid)', 'execute'),
  'ningún otro rol puede ejecutarla');
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000090a1',  -- 3
  $q$select count(*)::text from public.revert_expired_booking_changes('00000000-0000-0000-0000-0000000090a1')$q$),
  'err 42501', 'bot_service no puede llamarla ni con el contexto de su negocio');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000090a1',  -- 4
  $q$select count(*)::text from public.revert_expired_booking_changes('00000000-0000-0000-0000-0000000090a1')$q$),
  'err 42501', 'dashboard_service no puede llamarla ni con el contexto de su negocio');
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000090a1',  -- 5
  $q$select count(*)::text from public.revert_expired_booking_changes('00000000-0000-0000-0000-0000000090a1')$q$),
  'err 42501', 'web_reservas no puede llamarla');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-0000000090a1',  -- 6
  $q$select count(*)::text from public.revert_expired_booking_changes('00000000-0000-0000-0000-0000000090a1')$q$),
  'err 42501', 'el enviador no puede llamarla');
select ok(  -- 7
  (select p.prosecdef and coalesce(p.proconfig, '{}'::text[]) @> array['search_path=""']
     from pg_proc p where p.oid = 'public.revert_expired_booking_changes(uuid)'::regprocedure),
  'sigue siendo SECURITY DEFINER con search_path vacío');
select is(pg_get_function_result('public.revert_expired_booking_changes(uuid)'::regprocedure),  -- 8
  'TABLE(tenant_id uuid, booking_id uuid, outbox_id uuid)', 'devuelve lo mismo que antes: negocio, turno y fila del aviso');

-- ---------------------------------------------------------------------------------------------------------------
-- Primera corrida: solo el negocio A
-- ---------------------------------------------------------------------------------------------------------------
create temp table corrida_a as
select pg_temp.como('scheduler_job', null, $q$
  select string_agg(right(r.booking_id::text, 3) || ':' || (r.outbox_id is not null)::text, ',' order by r.booking_id)
    from public.revert_expired_booking_changes('00000000-0000-0000-0000-0000000090a1') r
$q$) as res;
select is((select res from corrida_a),  -- 9
  '901:true,902:true,903:true,904:true,907:false,908:true',
  'procesa los seis cambios vencidos del negocio; sin fila de aviso a la persona solo la ficha sin canales (907)');

select is((select status from public.bookings where id = '00000000-0000-0000-0000-000000090901'), 'cancelled',  -- 10
  'original pasado: el turno se cancela');
select is((select status from public.bookings where id = '00000000-0000-0000-0000-000000090902'), 'cancelled',  -- 11
  'borde exacto: el original que empieza ahora mismo ya pasó y se cancela');
select is((select status from public.bookings where id = '00000000-0000-0000-0000-000000090903'), 'confirmed',  -- 12
  'borde exacto: el original un microsegundo en el futuro no pasó y vuelve a su horario');
select is((select status || ':' || (lower(time_range) = now() + interval '1 microsecond')::text
             from public.bookings where id = '00000000-0000-0000-0000-000000090903'), 'confirmed:true',  -- 13
  'el turno revertido conserva exactamente su horario original');
select is((select status from public.bookings where id = '00000000-0000-0000-0000-000000090904'), 'confirmed',  -- 14
  'original futuro: vuelve a su horario como siempre');
select is((select string_agg(right(id::text, 3), ',' order by id) from public.bookings  -- 15
            where id::text like '00000000-0000-0000-0000-0000000909%' and tenant_id = '00000000-0000-0000-0000-0000000090a1'
              and starts_at_propuesto is null and ends_at_propuesto is null and cambio_pendiente_expira_at is null
              and status = any (array['confirmed', 'cancelled'])
              and id in ('00000000-0000-0000-0000-000000090901', '00000000-0000-0000-0000-000000090902',
                         '00000000-0000-0000-0000-000000090903', '00000000-0000-0000-0000-000000090904',
                         '00000000-0000-0000-0000-000000090907', '00000000-0000-0000-0000-000000090908')),
  '901,902,903,904,907,908', 'el estado del cambio se limpia en todos los procesados (cancelados o no)');
select is((select status || ':' || (starts_at_propuesto is null)::text from public.bookings  -- 16
            where id = '00000000-0000-0000-0000-000000090905'), 'confirmed:true',
  'un turno sin cambio pendiente (ya resuelto) no se toca aunque su horario haya pasado');
select is((select status || ':' || (cambio_pendiente_expira_at is not null)::text from public.bookings  -- 17
            where id = '00000000-0000-0000-0000-000000090906'), 'confirmed:true',
  'un cambio todavía vigente no se toca aunque el original haya pasado');

-- ---------------------------------------------------------------------------------------------------------------
-- Avisos: el tipo de evento nuevo para lo cancelado, el de siempre para lo revertido
-- ---------------------------------------------------------------------------------------------------------------
select is((select string_agg(right(o.params ->> 'booking_id', 3) || ':' || o.template, ',' order by o.params ->> 'booking_id')  -- 18
             from public.notification_outbox o
            where o.tenant_id = '00000000-0000-0000-0000-0000000090a1' and o.destino = 'cliente'),
  '901:cambio_horario_vencido_cancelado,902:cambio_horario_vencido_cancelado,903:cambio_horario_vencido,'
  || '904:cambio_horario_vencido,908:cambio_horario_vencido_cancelado',
  'a la persona: cambio_horario_vencido_cancelado si se canceló, cambio_horario_vencido si volvió; la ficha sin canales no recibe fila');
select is((select o.channel || ':' || o.status || ':' || o.attempts || ':' || (o.next_attempt_at <= now())::text  -- 19
             from public.notification_outbox o
            where o.params ->> 'booking_id' = '00000000-0000-0000-0000-000000090901' and o.destino = 'cliente'),
  'telegram:pending:0:true', 'la fila de la persona nace pending, con el mejor canal verificado y primer intento inmediato');
select is((select (o.params ->> 'inicio')::timestamptz = lower(b.time_range) and (o.params ->> 'inicio_propuesto') is not null  -- 20
             from public.notification_outbox o join public.bookings b on b.id = (o.params ->> 'booking_id')::uuid
            where o.params ->> 'booking_id' = '00000000-0000-0000-0000-000000090901' and o.destino = 'cliente'),
  true, 'el aviso lleva el horario original que ya pasó y el que había pedido');
select is((select string_agg(right(o.params ->> 'booking_id', 3), ',' order by o.params ->> 'booking_id')  -- 21
             from public.notification_outbox o
            where o.tenant_id = '00000000-0000-0000-0000-0000000090a1' and o.destino = 'negocio'
              and o.template = 'aviso_negocio_cambio_vencido_cancelado'),
  '901,902,907,908', 'al negocio: un aviso por turno cancelado (también el de la ficha sin canales), ninguno por los revertidos');
select is((select count(*)::int from public.notification_outbox o  -- 22
            where o.tenant_id = '00000000-0000-0000-0000-0000000090a1' and o.destino = 'negocio'
              and o.template = 'aviso_negocio_cambio_vencido_cancelado'
              and o.end_customer_id is null and o.channel is null and o.status = 'pending' and o.attempts = 0
              and o.next_attempt_at <= now() and (o.params ->> 'inicio') is not null),
  4, 'el aviso al negocio no cuelga de ninguna ficha, nace pending, con primer intento inmediato y el horario original');
select is((select string_agg(right(o.params ->> 'booking_id', 3), ',' order by o.params ->> 'booking_id')  -- 23
             from public.notification_outbox o
            where o.tenant_id = '00000000-0000-0000-0000-0000000090a1' and o.template = 'sincronizacion_calendar'),
  '901,902,907,908', 'cada turno cancelado encola la sincronización de Calendar (el evento ya no corresponde)');

-- ---------------------------------------------------------------------------------------------------------------
-- Auditoría
-- ---------------------------------------------------------------------------------------------------------------
select is((select string_agg(right(a.entity_id::text, 3) || ':' || (a.metadata ->> 'motivo'), ',' order by a.entity_id)  -- 24
             from public.audit_log a
            where a.tenant_id = '00000000-0000-0000-0000-0000000090a1' and a.action = 'booking_change_expired'),
  '901:cambio_horario_expirado_original_pasado,902:cambio_horario_expirado_original_pasado,'
  || '903:cambio_horario_expirado,904:cambio_horario_expirado,'
  || '907:cambio_horario_expirado_original_pasado,908:cambio_horario_expirado_original_pasado',
  'cada cambio vencido deja su audit_log, con el motivo que distingue cancelado de revertido');
select is((select count(*)::int from public.audit_log a  -- 25
            where a.action = 'booking_change_expired' and a.actor_type = 'system' and a.actor_id is null
              and a.entity = 'bookings' and (a.metadata - 'motivo') = '{}'::jsonb
              and a.tenant_id = '00000000-0000-0000-0000-0000000090a1'),
  6, 'actor system, entidad bookings y metadata solo con el motivo (sin datos de la persona)');

-- ---------------------------------------------------------------------------------------------------------------
-- Aislamiento: la corrida del negocio A no tocó nada de B ni del suspendido
-- ---------------------------------------------------------------------------------------------------------------
select is((select count(*)::int from public.bookings  -- 26
            where id in ('00000000-0000-0000-0000-000000090911', '00000000-0000-0000-0000-000000090912',
                         '00000000-0000-0000-0000-000000090921')
              and status = 'confirmed' and cambio_pendiente_expira_at is not null),
  3, 'los turnos de B y del negocio suspendido siguen con su cambio pendiente');
select is((select count(*)::int from public.notification_outbox  -- 27
            where tenant_id in ('00000000-0000-0000-0000-0000000090a2', '00000000-0000-0000-0000-0000000090a3')),
  0, 'la corrida de A no encoló nada en otros negocios');
-- con roles reales: un negocio no ve ni modifica los turnos del otro
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000090a1',  -- 28
  $q$select count(*)::text from public.bookings where tenant_id = '00000000-0000-0000-0000-0000000090a2'$q$),
  '0', 'dashboard_service con el contexto de A no ve ningún turno de B');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000090a1',  -- 29
  $q$with u as (update public.bookings set status = 'cancelled'
                 where id = '00000000-0000-0000-0000-000000090911' returning 1) select count(*)::text from u$q$),
  '0', 'dashboard_service con el contexto de A no puede modificar un turno de B');
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000090a2',  -- 30
  $q$select count(*)::text from public.bookings where tenant_id = '00000000-0000-0000-0000-0000000090a1'$q$),
  '0', 'bot_service con el contexto de B no ve ningún turno de A');

-- ---------------------------------------------------------------------------------------------------------------
-- Idempotencia: una segunda corrida del mismo negocio no repite nada
-- ---------------------------------------------------------------------------------------------------------------
create temp table antes as
select (select count(*) from public.notification_outbox where tenant_id = '00000000-0000-0000-0000-0000000090a1') as filas,
       (select count(*) from public.audit_log where tenant_id = '00000000-0000-0000-0000-0000000090a1'
           and action = 'booking_change_expired') as auditorias;
select is(pg_temp.como('scheduler_job', null,  -- 31
  $q$select count(*)::text from public.revert_expired_booking_changes('00000000-0000-0000-0000-0000000090a1')$q$),
  '0', 'una segunda corrida no encuentra nada para vencer');
select is((select (select count(*) from public.notification_outbox where tenant_id = '00000000-0000-0000-0000-0000000090a1') = filas
                  and (select count(*) from public.audit_log where tenant_id = '00000000-0000-0000-0000-0000000090a1'
                          and action = 'booking_change_expired') = auditorias
             from antes),
  true, 'una segunda corrida no agrega avisos ni auditoría: sale un solo aviso por turno');

-- ---------------------------------------------------------------------------------------------------------------
-- Los demás negocios, uno por vez, como los recorre el job
-- ---------------------------------------------------------------------------------------------------------------
select is(pg_temp.como('scheduler_job', null, $q$
  select string_agg(right(r.booking_id::text, 3) || ':' || (r.outbox_id is not null)::text, ',' order by r.booking_id)
    from public.tenants_con_vencimientos() t cross join lateral public.revert_expired_booking_changes(t.tenant_id) r
   where r.booking_id::text like '00000000-0000-0000-0000-000000090%'
$q$), '911:true,912:true,921:false',  -- 33
  'el resto de los negocios vence cada uno con lo suyo; el suspendido se cancela y audita sin avisar a nadie');

select is((select string_agg(right(id::text, 3) || ':' || status, ',' order by id) from public.bookings
            where id in ('00000000-0000-0000-0000-000000090911', '00000000-0000-0000-0000-000000090912',
                         '00000000-0000-0000-0000-000000090921')),
  '911:cancelled,912:confirmed,921:cancelled', 'B y el negocio suspendido: cancelado el de original pasado, revertido el futuro');
select is((select count(*)::int from public.notification_outbox where tenant_id = '00000000-0000-0000-0000-0000000090a3'),
  0, 'el negocio suspendido no recibe ningún aviso');

select is((select count(*)::int from public.audit_log a join public.bookings b on b.id = a.entity_id  -- 34
            where a.action = 'booking_change_expired' and a.tenant_id is distinct from b.tenant_id
              and b.id::text like '00000000-0000-0000-0000-000000090%'),
  0, 'cada fila de auditoría lleva el negocio de su propio turno');

select * from finish();
rollback;
