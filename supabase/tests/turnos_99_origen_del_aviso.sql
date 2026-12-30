-- Origen de la acción en el outbox (bot, web o panel): un aviso al cliente por una acción que vino del bot no se repite
-- por Telegram (la persona ya vio la respuesta en el chat) y conserva el email; una persona que solo tiene Telegram lo
-- recibe igual. El resto (acciones de la web o del panel, avisos del job, avisos al negocio, Calendar) sale por todos
-- los canales. Cubre la columna y su CHECK, la función de encolado con origen, la compatibilidad con el encolado de
-- siempre, la unión de fichas, el aislamiento entre negocios y los permisos por rol.
begin;
-- Las personas que inserta este archivo ya aceptaron su invitación (se revierte con la transacción).
alter table public.tenant_users alter column aceptada_at set default now();
select plan(31);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['bot_service', 'dashboard_service', 'web_reservas', 'scheduler_job', 'enviador'] loop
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
  return coalesce(v_res, '<null>');
end
$$;

-- Canales a los que el enviador entrega una fila: 'telegram,email' (telegram primero), '<ninguno>' o 'err <sqlstate>'.
create function pg_temp.destinos(p_ctx uuid, p_id uuid) returns text
language sql as $$
  select pg_temp.como('enviador', p_ctx, format(
    $q$select coalesce(string_agg(r.channel, ',' order by (r.channel = 'telegram') desc, r.channel), '<ninguno>')
         from public.resolve_outbox_delivery(%L) r$q$, p_id));
$$;

-- Encola un aviso al cliente con origen como lo hace un backend. Devuelve el id de la fila.
create function pg_temp.encolar(p_rol text, p_ctx uuid, p_cliente uuid, p_origen text) returns text
language sql as $$
  select pg_temp.como(p_rol, p_ctx, format(
    $q$select public.enqueue_notification_con_origen(%L, 'telegram', 'turno_cancelado',
         '{"booking_id": "00000000-0000-0000-0000-0000000098f1"}'::jsonb, 0, %L)::text$q$, p_cliente, p_origen));
$$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000098a1', 'A', 'origen-aviso-a'),
  ('00000000-0000-0000-0000-0000000098a2', 'B', 'origen-aviso-b');
insert into public.tenant_users (id, tenant_id, is_owner, is_active, pending_invite_email) values
  ('00000000-0000-0000-0000-0000000098b1', '00000000-0000-0000-0000-0000000098a1', true, true, 'duenio@a.test');
-- c1: Telegram y email verificados. c2: solo Telegram. c3: solo email. c4: sin canales, es la absorbida en la unión. c5 es de B.
insert into public.end_customers (id, tenant_id) values
  ('00000000-0000-0000-0000-0000000098c1', '00000000-0000-0000-0000-0000000098a1'),
  ('00000000-0000-0000-0000-0000000098c2', '00000000-0000-0000-0000-0000000098a1'),
  ('00000000-0000-0000-0000-0000000098c3', '00000000-0000-0000-0000-0000000098a1'),
  ('00000000-0000-0000-0000-0000000098c4', '00000000-0000-0000-0000-0000000098a1'),
  ('00000000-0000-0000-0000-0000000098c5', '00000000-0000-0000-0000-0000000098a2');
insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) values
  ('00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-0000000098c1', 'telegram', 'tg-98-1', now()),
  ('00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-0000000098c1', 'email', 'uno@mail.test', now()),
  ('00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-0000000098c2', 'telegram', 'tg-98-2', now()),
  ('00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-0000000098c3', 'email', 'tres@mail.test', now()),
  ('00000000-0000-0000-0000-0000000098a2', '00000000-0000-0000-0000-0000000098c5', 'telegram', 'tg-98-5', now());
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000000098d1', '00000000-0000-0000-0000-0000000098a1', 'Ana');
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  ('00000000-0000-0000-0000-0000000098e1', '00000000-0000-0000-0000-0000000098a1', 'Corte', 30, 100);
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status) values
  ('00000000-0000-0000-0000-0000000098f1', '00000000-0000-0000-0000-0000000098a1',
   '00000000-0000-0000-0000-0000000098c1', '00000000-0000-0000-0000-0000000098e1',
   '00000000-0000-0000-0000-0000000098d1', tstzrange('2031-04-01 10:00+00', '2031-04-01 10:30+00'), 'cancelled');

-- ---------------------------------------------------------------------------------------------------------------
-- Estructura: la columna, su valor por defecto y su CHECK
-- ---------------------------------------------------------------------------------------------------------------
select has_column('public', 'notification_outbox', 'origen', 'notification_outbox tiene origen');  -- 1
select is((select column_default from information_schema.columns
            where table_schema = 'public' and table_name = 'notification_outbox' and column_name = 'origen'),
  '''web''::text', 'el origen por defecto es web (todos los canales: nada se pierde)');  -- 2
select throws_ok($$insert into public.notification_outbox (tenant_id, end_customer_id, channel, template, origen)
  values ('00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-0000000098c1', 'telegram',
          'turno_cancelado', 'otro')$$, '23514', null, 'un origen fuera de bot, web y panel no entra');  -- 3
select throws_ok($$insert into public.notification_outbox (tenant_id, end_customer_id, channel, template, origen)
  values ('00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-0000000098c1', 'telegram',
          'turno_cancelado', null)$$, '23502', null, 'el origen no admite nulo');  -- 4

-- ---------------------------------------------------------------------------------------------------------------
-- Encolado con origen y qué canales recibe cada caso
-- ---------------------------------------------------------------------------------------------------------------
create temp table filas (clave text primary key, id uuid);
insert into filas
select v.clave, pg_temp.encolar(v.rol, '00000000-0000-0000-0000-0000000098a1', v.cliente, v.origen)::uuid
  from (values
    ('bot_c1',   'bot_service',       '00000000-0000-0000-0000-0000000098c1'::uuid, 'bot'),
    ('web_c1',   'web_reservas',      '00000000-0000-0000-0000-0000000098c1'::uuid, 'web'),
    ('panel_c1', 'dashboard_service', '00000000-0000-0000-0000-0000000098c1'::uuid, 'panel'),
    ('bot_c2',   'bot_service',       '00000000-0000-0000-0000-0000000098c2'::uuid, 'bot'),
    ('bot_c3',   'bot_service',       '00000000-0000-0000-0000-0000000098c3'::uuid, 'bot')
  ) as v (clave, rol, cliente, origen);

select is((select count(*)::int from filas), 5, 'los tres backends encolan con origen');  -- 5
select is(pg_temp.destinos('00000000-0000-0000-0000-0000000098a1', (select id from filas where clave = 'bot_c1')),
  'email', 'acción del bot con Telegram y email: solo email');  -- 6
select is(pg_temp.destinos('00000000-0000-0000-0000-0000000098a1', (select id from filas where clave = 'web_c1')),
  'telegram,email', 'acción desde la web: todos los canales');  -- 7
select is(pg_temp.destinos('00000000-0000-0000-0000-0000000098a1', (select id from filas where clave = 'panel_c1')),
  'telegram,email', 'acción desde el panel: todos los canales');  -- 8
select is(pg_temp.destinos('00000000-0000-0000-0000-0000000098a1', (select id from filas where clave = 'bot_c2')),
  'telegram', 'persona solo con Telegram y acción del bot: igual recibe el aviso por Telegram (no se pierde)');  -- 9
select is(pg_temp.destinos('00000000-0000-0000-0000-0000000098a1', (select id from filas where clave = 'bot_c3')),
  'email', 'persona solo con email y acción del bot: email');  -- 10
select is((select origen from public.notification_outbox where id = (select id from filas where clave = 'bot_c1')),
  'bot', 'el outbox registra el origen bot');  -- 11
select is((select string_agg(o.origen, ',' order by o.origen) from public.notification_outbox o
            where o.id in (select id from filas where clave in ('web_c1', 'panel_c1'))),
  'panel,web', 'y los de la web y el panel');  -- 11b

-- Compatibilidad: el encolado de siempre (cinco argumentos) nace con origen web y sale por todos los canales.
create temp table vieja as
select pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000098a1', $q$
  select public.enqueue_notification('00000000-0000-0000-0000-0000000098c1', 'telegram', 'turno_cancelado',
    '{"booking_id": "00000000-0000-0000-0000-0000000098f1"}'::jsonb, 0)::text$q$)::uuid as id;
select is((select origen from public.notification_outbox where id = (select id from vieja)), 'web',  -- 12
  'el encolado de siempre registra origen web');
select is(pg_temp.destinos('00000000-0000-0000-0000-0000000098a1', (select id from vieja)), 'telegram,email',  -- 13
  'y se entrega por todos los canales');

-- Avisos que no son de una acción del cliente: el job de vencimiento (origen web) y el aviso al negocio salen igual.
insert into public.notification_outbox (id, tenant_id, end_customer_id, channel, template, params) values
  ('00000000-0000-0000-0000-000000098901', '00000000-0000-0000-0000-0000000098a1',
   '00000000-0000-0000-0000-0000000098c1', 'telegram', 'turno_vencido',
   '{"booking_id": "00000000-0000-0000-0000-0000000098f1"}'),
  ('00000000-0000-0000-0000-000000098902', '00000000-0000-0000-0000-0000000098a1',
   '00000000-0000-0000-0000-0000000098c1', 'telegram', 'cambio_horario_vencido',
   '{"booking_id": "00000000-0000-0000-0000-0000000098f1"}');
select is(pg_temp.destinos('00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-000000098901'),  -- 14
  'telegram,email', 'el aviso de vencimiento sigue por todos los canales');
select is(pg_temp.destinos('00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-000000098902'),  -- 15
  'telegram,email', 'el aviso de un cambio vencido sigue por todos los canales');

create temp table negocio as
select pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000098a1', $q$
  select public.encolar_aviso_negocio('aviso_negocio_cancelacion',
    '{"booking_id": "00000000-0000-0000-0000-0000000098f1"}'::jsonb, 0)::text$q$)::uuid as id;
update public.notification_outbox set origen = 'bot' where id = (select id from negocio);
select is(pg_temp.destinos('00000000-0000-0000-0000-0000000098a1', (select id from negocio)), 'email',  -- 16
  'el aviso al negocio llega a su personal aunque la acción haya venido del bot');
insert into public.notification_outbox (id, tenant_id, destino, template, params, origen) values
  ('00000000-0000-0000-0000-000000098903', '00000000-0000-0000-0000-0000000098a1', 'negocio',
   'sincronizacion_calendar', '{"booking_id": "00000000-0000-0000-0000-0000000098f1"}', 'bot');
select is(pg_temp.destinos('00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-000000098903'), 'calendar',  -- 17
  'la sincronización de Calendar no depende del origen');

-- ---------------------------------------------------------------------------------------------------------------
-- Entradas inválidas: error de la base con su código, nunca un fallo genérico
-- ---------------------------------------------------------------------------------------------------------------
select is(pg_temp.encolar('bot_service', '00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-0000000098c1', 'otro'),  -- 18
  'err 22023', 'un origen desconocido se rechaza (parámetro inválido)');
select is(pg_temp.encolar('bot_service', '00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-0000000098c1', 'BOT'),  -- 19
  'err 22023', 'el origen distingue mayúsculas');
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000098a1', $q$
  select public.enqueue_notification_con_origen('00000000-0000-0000-0000-0000000098c1', 'telegram', 'turno_cancelado',
    '{}'::jsonb, 0, null)::text$q$), 'err 22023', 'un origen nulo se rechaza');  -- 20
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000098a1', $q$
  select public.enqueue_notification_con_origen('00000000-0000-0000-0000-0000000098c1', 'telegram', 'turno_cancelado',
    '{}'::jsonb, -1, 'bot')::text$q$), 'err 22023', 'la demora inválida se sigue rechazando');  -- 21

-- ---------------------------------------------------------------------------------------------------------------
-- Unión de fichas: la fila de la absorbida conserva su origen y se resuelve contra la ficha unida
-- ---------------------------------------------------------------------------------------------------------------
insert into public.notification_outbox (id, tenant_id, end_customer_id, channel, template, params, origen) values
  ('00000000-0000-0000-0000-000000098904', '00000000-0000-0000-0000-0000000098a1',
   '00000000-0000-0000-0000-0000000098c4', 'telegram', 'turno_cancelado',
   '{"booking_id": "00000000-0000-0000-0000-0000000098f1"}', 'bot');
select is(pg_temp.destinos('00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-000000098904'), '<ninguno>',  -- 22
  'antes de unir, la ficha absorbida no tiene ningún canal');
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000098a1', true);
select lives_ok($$select public.unir_end_customers_core('00000000-0000-0000-0000-0000000098c1',
  '00000000-0000-0000-0000-0000000098c4', 'staff', null)$$, 'se unen las fichas c1 y c4');  -- 23
select is(pg_temp.destinos('00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-000000098904'), 'email',  -- 24
  'tras la unión, el aviso del bot de la ficha absorbida llega a la principal solo por email');
select is((select origen from public.notification_outbox where id = '00000000-0000-0000-0000-000000098904'), 'bot',  -- 25
  'la unión no cambia el origen de la fila');
select set_config('app.current_tenant_id', '', true);

-- ---------------------------------------------------------------------------------------------------------------
-- Aislamiento entre negocios y permisos por rol
-- ---------------------------------------------------------------------------------------------------------------
select is(pg_temp.encolar('bot_service', '00000000-0000-0000-0000-0000000098a2', '00000000-0000-0000-0000-0000000098c1', 'bot'),  -- 26
  'err 42501', 'desde el negocio B no se encola un aviso para una ficha de A');
select is(pg_temp.destinos('00000000-0000-0000-0000-0000000098a2', (select id from filas where clave = 'bot_c1')),  -- 27
  '<ninguno>', 'desde B no se resuelve ni se ve una fila de A');
select is(pg_temp.encolar('bot_service', null, '00000000-0000-0000-0000-0000000098c1', 'bot'),  -- 28
  'err 42501', 'sin contexto de negocio no se encola');
select is(pg_temp.encolar('scheduler_job', '00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-0000000098c1', 'bot'),  -- 29
  'err 42501', 'el job de vencimiento no encola avisos con origen');
select is(pg_temp.encolar('enviador', '00000000-0000-0000-0000-0000000098a1', '00000000-0000-0000-0000-0000000098c1', 'web'),  -- 30
  'err 42501', 'el enviador tampoco');

select * from finish();
rollback;
