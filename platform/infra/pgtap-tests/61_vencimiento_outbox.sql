-- Vencimiento + outbox (§6.4): expire_pending_bookings encola el aviso en la misma sentencia que cancela el turno,
-- para toda ficha vigente con algun canal verificado y con el primer intento inmediato (lo envia el enviador), y
-- resolve_outbox_delivery entrega a quien envia lo necesario para enviar una fila reclamada.
begin;
select plan(15);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['bot_service', 'dashboard_service', 'platform_admin',
                               'platform_admin_readonly', 'purge_job', 'scheduler_job', 'enviador'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

-- Ejecuta una consulta (un unico texto) como un rol. Devuelve el texto o 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_sql text) returns text
language plpgsql as $$
declare
  v text;
begin
  execute format('set role %I', p_rol);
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

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000061a1', 'A', 'venc-outbox-a'),
  ('00000000-0000-0000-0000-0000000061a2', 'B', 'venc-outbox-b');
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000000061b1', '00000000-0000-0000-0000-0000000061a1', 'Ana'),
  ('00000000-0000-0000-0000-0000000061b2', '00000000-0000-0000-0000-0000000061a2', 'Beto');
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  ('00000000-0000-0000-0000-0000000061e1', '00000000-0000-0000-0000-0000000061a1', 'Corte', 30, 100),
  ('00000000-0000-0000-0000-0000000061e2', '00000000-0000-0000-0000-0000000061a2', 'Corte', 30, 100);
-- c1: solo Telegram; c2: sin ningún canal; c3: solo email; c4: Telegram y email; c5: anonimizada con Telegram;
-- c6: solo WhatsApp; c7: un email sin verificar (un Telegram sin verificar ya no puede existir); c8 (tenant B): solo Telegram
insert into public.end_customers (id, tenant_id) values
  ('00000000-0000-0000-0000-0000000061c1', '00000000-0000-0000-0000-0000000061a1');
insert into public.end_customers (id, tenant_id) values
  ('00000000-0000-0000-0000-0000000061c2', '00000000-0000-0000-0000-0000000061a1'),
  ('00000000-0000-0000-0000-0000000061c3', '00000000-0000-0000-0000-0000000061a1'),
  ('00000000-0000-0000-0000-0000000061c4', '00000000-0000-0000-0000-0000000061a1'),
  ('00000000-0000-0000-0000-0000000061c5', '00000000-0000-0000-0000-0000000061a1'),
  ('00000000-0000-0000-0000-0000000061c6', '00000000-0000-0000-0000-0000000061a1'),
  ('00000000-0000-0000-0000-0000000061c7', '00000000-0000-0000-0000-0000000061a1'),
  ('00000000-0000-0000-0000-0000000061c8', '00000000-0000-0000-0000-0000000061a2');
insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) values
  ('00000000-0000-0000-0000-0000000061a1', '00000000-0000-0000-0000-0000000061c1', 'telegram', 'v-c1', now()),
  ('00000000-0000-0000-0000-0000000061a1', '00000000-0000-0000-0000-0000000061c3', 'email', 'c3@example.com', now()),
  ('00000000-0000-0000-0000-0000000061a1', '00000000-0000-0000-0000-0000000061c4', 'email', 'c4@example.com', now()),
  ('00000000-0000-0000-0000-0000000061a1', '00000000-0000-0000-0000-0000000061c4', 'telegram', 'v-c4', now()),
  ('00000000-0000-0000-0000-0000000061a1', '00000000-0000-0000-0000-0000000061c5', 'telegram', 'v-c5', now()),
  ('00000000-0000-0000-0000-0000000061a1', '00000000-0000-0000-0000-0000000061c6', 'whatsapp', 'v-c6', now()),
  ('00000000-0000-0000-0000-0000000061a1', '00000000-0000-0000-0000-0000000061c7', 'email', 'c7@example.com', null),
  ('00000000-0000-0000-0000-0000000061a2', '00000000-0000-0000-0000-0000000061c8', 'telegram', 'v-c8', now());
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                             pending_expires_at) values
  ('00000000-0000-0000-0000-000000006101', '00000000-0000-0000-0000-0000000061a1',
   '00000000-0000-0000-0000-0000000061c1', '00000000-0000-0000-0000-0000000061e1',
   '00000000-0000-0000-0000-0000000061b1', tstzrange('2030-10-01 10:00+00', '2030-10-01 10:30+00'),
   'pending', now() - interval '1 minute'),
  ('00000000-0000-0000-0000-000000006102', '00000000-0000-0000-0000-0000000061a1',
   '00000000-0000-0000-0000-0000000061c2', '00000000-0000-0000-0000-0000000061e1',
   '00000000-0000-0000-0000-0000000061b1', tstzrange('2030-10-02 10:00+00', '2030-10-02 10:30+00'),
   'pending', now() - interval '1 minute'),
  ('00000000-0000-0000-0000-000000006103', '00000000-0000-0000-0000-0000000061a1',
   '00000000-0000-0000-0000-0000000061c3', '00000000-0000-0000-0000-0000000061e1',
   '00000000-0000-0000-0000-0000000061b1', tstzrange('2030-10-03 10:00+00', '2030-10-03 10:30+00'),
   'pending', now() - interval '1 minute'),
  ('00000000-0000-0000-0000-000000006104', '00000000-0000-0000-0000-0000000061a1',
   '00000000-0000-0000-0000-0000000061c4', '00000000-0000-0000-0000-0000000061e1',
   '00000000-0000-0000-0000-0000000061b1', tstzrange('2030-10-04 10:00+00', '2030-10-04 10:30+00'),
   'pending', now() - interval '1 minute'),
  ('00000000-0000-0000-0000-000000006105', '00000000-0000-0000-0000-0000000061a1',
   '00000000-0000-0000-0000-0000000061c5', '00000000-0000-0000-0000-0000000061e1',
   '00000000-0000-0000-0000-0000000061b1', tstzrange('2030-10-05 10:00+00', '2030-10-05 10:30+00'),
   'pending', now() - interval '1 minute'),
  ('00000000-0000-0000-0000-000000006106', '00000000-0000-0000-0000-0000000061a1',
   '00000000-0000-0000-0000-0000000061c6', '00000000-0000-0000-0000-0000000061e1',
   '00000000-0000-0000-0000-0000000061b1', tstzrange('2030-10-06 10:00+00', '2030-10-06 10:30+00'),
   'pending', now() - interval '1 minute'),
  ('00000000-0000-0000-0000-000000006107', '00000000-0000-0000-0000-0000000061a1',
   '00000000-0000-0000-0000-0000000061c7', '00000000-0000-0000-0000-0000000061e1',
   '00000000-0000-0000-0000-0000000061b1', tstzrange('2030-10-07 10:00+00', '2030-10-07 10:30+00'),
   'pending', now() - interval '1 minute'),
  ('00000000-0000-0000-0000-000000006108', '00000000-0000-0000-0000-0000000061a2',
   '00000000-0000-0000-0000-0000000061c8', '00000000-0000-0000-0000-0000000061e2',
   '00000000-0000-0000-0000-0000000061b2', tstzrange('2030-10-01 10:00+00', '2030-10-01 10:30+00'),
   'pending', now() - interval '1 minute');
update public.end_customers set deleted_at = now() where id = '00000000-0000-0000-0000-0000000061c5';

-- Estructura y permisos
select ok(  -- 1
  has_function_privilege('enviador', 'public.resolve_outbox_delivery(uuid)', 'execute')
  and not has_function_privilege('scheduler_job', 'public.resolve_outbox_delivery(uuid)', 'execute')
  and not has_function_privilege('bot_service', 'public.resolve_outbox_delivery(uuid)', 'execute')
  and not has_function_privilege('dashboard_service', 'public.resolve_outbox_delivery(uuid)', 'execute')
  and not has_function_privilege('purge_job', 'public.resolve_outbox_delivery(uuid)', 'execute'),
  'resolve_outbox_delivery: solo el enviador');
select is(  -- 2
  (select string_agg(x.nombre, ',' order by x.n)
     from pg_proc p, unnest(p.proargnames, p.proargmodes) with ordinality as x(nombre, modo, n)
    where p.oid = 'public.expire_pending_bookings(uuid)'::regprocedure and x.modo = 't'),
  'tenant_id,booking_id,outbox_id',
  'expire_pending_bookings devuelve solo tenant, turno y fila encolada (sin datos personales)');

-- Primera corrida
create temp table corrida as
select pg_temp.como('scheduler_job', $q$
  select string_agg(r.booking_id::text || '|' || (r.outbox_id is not null)::text, ';' order by r.booking_id)
    from public.tenants_con_vencimientos() t cross join lateral public.expire_pending_bookings(t.tenant_id) r
   where r.booking_id::text like '00000000-0000-0000-0000-0000000061%'
$q$) as res;
select is((select res from corrida),  -- 3
  '00000000-0000-0000-0000-000000006101|true;00000000-0000-0000-0000-000000006102|false;'
  || '00000000-0000-0000-0000-000000006103|true;00000000-0000-0000-0000-000000006104|true;'
  || '00000000-0000-0000-0000-000000006105|false;00000000-0000-0000-0000-000000006106|true;'
  || '00000000-0000-0000-0000-000000006107|false;00000000-0000-0000-0000-000000006108|true',
  'trae outbox_id para toda ficha vigente con algun canal verificado, tambien solo email o solo WhatsApp');
select is((select count(*)::int from public.notification_outbox  -- 4
            where template = 'turno_vencido' and tenant_id in ('00000000-0000-0000-0000-0000000061a1',
                                                               '00000000-0000-0000-0000-0000000061a2')), 5,
  'se encola una fila por turno con aviso y ninguna para sin canal, anonimizada ni canal sin verificar');
select is((select string_agg((params ->> 'booking_id')::text || ':' || channel, ',' order by params ->> 'booking_id')  -- 5
             from public.notification_outbox where template = 'turno_vencido'),
  '00000000-0000-0000-0000-000000006101:telegram,00000000-0000-0000-0000-000000006103:email,'
  || '00000000-0000-0000-0000-000000006104:telegram,00000000-0000-0000-0000-000000006106:whatsapp,'
  || '00000000-0000-0000-0000-000000006108:telegram',
  'el canal de origen es el mejor canal verificado: Telegram, si no WhatsApp, si no email');
select is((select count(*)::int from public.notification_outbox  -- 6
            where template = 'turno_vencido' and status = 'pending' and attempts = 0
              and end_customer_id is not null and next_attempt_at <= now()),
  5, 'las filas nacen pending, sin intentos y con el primer intento inmediato (las envia el enviador)');
select is((select count(*)::int from public.notification_outbox o  -- 7
             join public.bookings b on b.id = (o.params ->> 'booking_id')::uuid and b.tenant_id = o.tenant_id
            where o.template = 'turno_vencido' and b.status = 'cancelled'),
  5, 'cada fila de un tenant apunta a un turno de ese mismo tenant');
select is((select count(*)::int from public.tenants_con_vencimientos() t cross join lateral public.expire_pending_bookings(t.tenant_id) r  -- 8
            where r.booking_id::text like '00000000-0000-0000-0000-0000000061%'), 0,
  'una segunda corrida no vuelve a encolar');
select is((select count(*)::int from public.audit_log a  -- 8b
             join public.bookings b on b.id = a.entity_id and b.tenant_id = a.tenant_id
            where a.action = 'booking_expired' and a.actor_type = 'system' and a.entity = 'bookings'
              and b.tenant_id in ('00000000-0000-0000-0000-0000000061a1', '00000000-0000-0000-0000-0000000061a2')), 8,
  'cada turno vencido deja su audit_log con el tenant de su propio turno, tambien el que no tenia a quien avisar');
select is((select count(*)::int from public.audit_log  -- 8c
            where action = 'booking_expired'
              and tenant_id in ('00000000-0000-0000-0000-0000000061a1', '00000000-0000-0000-0000-0000000061a2')), 8,
  'la segunda corrida no repite la auditoria');

-- resolve_outbox_delivery (exige el contexto de tenant: lo fija quien envia por cada fila reclamada)
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000061a1', true);
select is(pg_temp.como('enviador', format(  -- 9
  $q$select r.channel_user_id || '|' || r.service_name || '|' || r.professional_name || '|' || r.booking_status
            || '|' || r.tenant_active::text || '|' || to_char(r.starts_at at time zone 'UTC', 'YYYY-MM-DD HH24:MI')
       from public.resolve_outbox_delivery(%L) r$q$,
  (select id from public.notification_outbox where template = 'turno_vencido'
      and params ->> 'booking_id' = '00000000-0000-0000-0000-000000006101'))),
  'v-c1|Corte|Ana|cancelled|true|2030-10-01 10:00', 'devuelve destinatario, turno y estado del tenant');
select is(pg_temp.como('bot_service', format($q$select count(*)::text from public.resolve_outbox_delivery(%L)$q$,  -- 10
  (select id from public.notification_outbox where template = 'turno_vencido'
      and params ->> 'booking_id' = '00000000-0000-0000-0000-000000006101'))),
  'err 42501', 'otro rol no puede ejecutarla');
select is(pg_temp.como('enviador',  -- 11
  $q$select count(*)::text from public.resolve_outbox_delivery('00000000-0000-0000-0000-00000000dead')$q$),
  '0', 'un id inexistente no devuelve nada');

-- una fila ya cerrada no se resuelve
update public.notification_outbox set status = 'sent', processed_at = now()
 where template = 'turno_vencido' and params ->> 'booking_id' = '00000000-0000-0000-0000-000000006101';
select is(pg_temp.como('enviador', format($q$select count(*)::text from public.resolve_outbox_delivery(%L)$q$,  -- 12
  (select id from public.notification_outbox where template = 'turno_vencido'
      and params ->> 'booking_id' = '00000000-0000-0000-0000-000000006101'))),
  '0', 'una fila sent no se resuelve');

-- cliente anonimizado: sin destinatario
update public.notification_outbox set status = 'pending', processed_at = null
 where template = 'turno_vencido' and params ->> 'booking_id' = '00000000-0000-0000-0000-000000006101';
update public.end_customers set deleted_at = now() where id = '00000000-0000-0000-0000-0000000061c1';
select is(pg_temp.como('enviador', format(  -- 13
  $q$select coalesce(r.channel_user_id, '<sin destinatario>') from public.resolve_outbox_delivery(%L) r$q$,
  (select id from public.notification_outbox where template = 'turno_vencido'
      and params ->> 'booking_id' = '00000000-0000-0000-0000-000000006101'))),
  '<sin destinatario>', 'un cliente anonimizado no tiene destinatario');

select * from finish();
rollback;
