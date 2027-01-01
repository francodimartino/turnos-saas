-- Aviso de cambio de persona: la función es solo del enviador, solo ve su negocio y decide qué sigue vigente.
begin;
select plan(19);

select ok(
  has_function_privilege('enviador', 'public.reasignacion_de_outbox(uuid, text)', 'execute'),
  'el enviador puede leer el aviso de reasignación');
select ok(
  not has_function_privilege('dashboard_service', 'public.reasignacion_de_outbox(uuid, text)', 'execute')
  and not has_function_privilege('web_reservas', 'public.reasignacion_de_outbox(uuid, text)', 'execute')
  and not has_function_privilege('bot_service', 'public.reasignacion_de_outbox(uuid, text)', 'execute')
  and not has_function_privilege('anon', 'public.reasignacion_de_outbox(uuid, text)', 'execute')
  and not has_function_privilege('authenticated', 'public.reasignacion_de_outbox(uuid, text)', 'execute'),
  'nadie más la puede ejecutar');
select ok(
  (select prosecdef and proconfig @> array['search_path=""'] from pg_proc
    where oid = 'public.reasignacion_de_outbox(uuid, text)'::regprocedure),
  'es security definer con search_path vacío');

select set_config('app.current_tenant_id', '', true);
select throws_ok(
  $$select * from public.reasignacion_de_outbox('00000000-0000-0000-0000-000000001251', null)$$,
  '42501', null, 'sin contexto de negocio no responde');
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-000000001252', true);
select is_empty(
  $$select * from public.reasignacion_de_outbox('00000000-0000-0000-0000-000000001251', null)$$,
  'una fila que no es del negocio no devuelve nada');

-- Comportamiento. Negocio A: Juanita (inactiva), Beto y Caro. Los avisos llevan `created_at` explícito porque dentro de
-- una transacción `now()` no avanza.
insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000001270a1', 'A', 'reasignacion-a'), ('00000000-0000-0000-0000-0000001270a2', 'B', 'reasignacion-b');
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000001270a1', true);
insert into public.services (id, tenant_id, name, duration_minutes, price)
  values ('00000000-0000-0000-0000-0000001270b1', '00000000-0000-0000-0000-0000001270a1', 'Corte', 30, 100);
insert into public.professionals (id, tenant_id, name, is_active) values
  ('00000000-0000-0000-0000-0000001270c1', '00000000-0000-0000-0000-0000001270a1', 'Juanita', false), ('00000000-0000-0000-0000-0000001270c2', '00000000-0000-0000-0000-0000001270a1', 'Beto', true),
  ('00000000-0000-0000-0000-0000001270c3', '00000000-0000-0000-0000-0000001270a1', 'Caro', true);
insert into public.end_customers (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000001270d1', '00000000-0000-0000-0000-0000001270a1', 'Cliente'), ('00000000-0000-0000-0000-0000001270d2', '00000000-0000-0000-0000-0000001270a1', 'Otra');

-- turno `p_n` de la ficha `p_ficha`, hoy atendido por `p_prof`, a `p_dias` días (negativo: ya empezó)
create function pg_temp.turno(p_n text, p_ficha text, p_prof text, p_dias int, p_estado text) returns void
language plpgsql as $$
declare
  pre text := '00000000-0000-0000-0000-0000001270';
begin
  insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status)
  values ((pre || 'e' || p_n)::uuid, (pre || 'a1')::uuid, (pre || p_ficha)::uuid, (pre || 'b1')::uuid,
          (pre || p_prof)::uuid,
          tstzrange(now() + make_interval(days => p_dias), now() + make_interval(days => p_dias, mins => 30)),
          p_estado);
end $$;

-- aviso `p_n` del turno `p_turno`: quien lo atendía antes y en qué orden se encoló
create function pg_temp.aviso(p_n text, p_turno text, p_ficha text, p_anterior text, p_orden int) returns void
language plpgsql as $$
declare
  pre text := '00000000-0000-0000-0000-0000001270';
begin
  insert into public.notification_outbox (id, tenant_id, end_customer_id, channel, template, params, created_at)
  values ((pre || p_n)::uuid, (pre || 'a1')::uuid, (pre || p_ficha)::uuid, 'telegram', 'turno_reasignado',
          jsonb_build_object('booking_id', pre || 'e' || p_turno, 'profesional_anterior', pre || p_anterior),
          now() - interval '1 hour' + make_interval(secs => p_orden));
end $$;

select pg_temp.turno('1', 'd1', 'c3', 1, 'confirmed');  -- A a B a C
select pg_temp.aviso('f1', '1', 'd1', 'c1', 1);
select pg_temp.aviso('f2', '1', 'd1', 'c2', 2);
select pg_temp.turno('2', 'd1', 'c2', 2, 'confirmed');  -- volvió con quien el cliente conocía
select pg_temp.aviso('f3', '2', 'd1', 'c2', 1);
select pg_temp.aviso('f4', '2', 'd1', 'c3', 2);
select pg_temp.turno('3', 'd1', 'c2', 3, 'confirmed');  -- se cancela
select pg_temp.aviso('f5', '3', 'd1', 'c1', 1);
update public.bookings set status = 'cancelled' where id = '00000000-0000-0000-0000-0000001270e3';
select pg_temp.turno('4', 'd1', 'c2', -1, 'confirmed');  -- ya empezó
select pg_temp.aviso('f6', '4', 'd1', 'c1', 1);
select pg_temp.turno('5', 'd2', 'c2', 5, 'confirmed');  -- ficha anonimizada
select pg_temp.aviso('f7', '5', 'd2', 'c1', 1);
update public.end_customers set deleted_at = now() where id = '00000000-0000-0000-0000-0000001270d2';

select is((select vigente from public.reasignacion_de_outbox('00000000-0000-0000-0000-0000001270f1', null)), false,
  'A a B a C: el primer aviso ya no sale');
select results_eq(
  $$select vigente, anterior, anterior_activo, slug from public.reasignacion_de_outbox('00000000-0000-0000-0000-0000001270f2', repeat('a', 64))$$,
  $$values (true, 'Juanita'::text, false, 'reasignacion-a'::text)$$,
  'sale solo el último, y nombra a quien el cliente conocía');
select results_eq(
  $$select cliente, plazo from public.reasignacion_de_outbox('00000000-0000-0000-0000-0000001270f2', null)$$,
  $$values ('Cliente'::text, null::text)$$,
  'trae el nombre para el saludo; sin ajuste, el plazo va nulo');
update public.tenants set settings = jsonb_build_object('cancelacion_plazo_horas', 24)
 where id = '00000000-0000-0000-0000-0000001270a1';
select is((select plazo from public.reasignacion_de_outbox('00000000-0000-0000-0000-0000001270f2', null)), '24',
  'y el plazo del negocio para cambiar online');
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000001270c9', '00000000-0000-0000-0000-0000001270a2', 'De otro negocio');
select throws_ok(
  $$update public.bookings set professional_anterior_id = '00000000-0000-0000-0000-0000001270c9'
     where id = '00000000-0000-0000-0000-0000001270e1'$$,
  '23503', null, 'la persona anterior tiene que ser del mismo negocio');
select is((select count(*)::int from public.enlaces_turno where booking_id = '00000000-0000-0000-0000-0000001270e1'), 1,
  'el aviso vigente crea el enlace privado');
select is((select vigente from public.reasignacion_de_outbox('00000000-0000-0000-0000-0000001270f4', repeat('b', 64))), false,
  'volvió con la persona original: no hay nada que avisar');
select is((select count(*)::int from public.enlaces_turno where booking_id = '00000000-0000-0000-0000-0000001270e2'), 0,
  'sin aviso vigente no se crea enlace');
select is((select vigente from public.reasignacion_de_outbox('00000000-0000-0000-0000-0000001270f5', repeat('c', 64))), false, 'turno cancelado');
select is((select vigente from public.reasignacion_de_outbox('00000000-0000-0000-0000-0000001270f6', repeat('d', 64))), false, 'turno empezado');
select is((select vigente from public.reasignacion_de_outbox('00000000-0000-0000-0000-0000001270f7', repeat('e', 64))), false, 'ficha anonimizada');

-- si el primer aviso sí se envió, el siguiente nombra a la persona de ese último paso
update public.notification_outbox set status = 'sent', processed_at = now() where id = '00000000-0000-0000-0000-0000001270f1';
select is((select anterior from public.reasignacion_de_outbox('00000000-0000-0000-0000-0000001270f2', null)), 'Beto',
  'con el primero ya enviado, la anterior es la que el cliente conoce ahora');

select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000001270a2', true);
select is_empty($$select * from public.reasignacion_de_outbox('00000000-0000-0000-0000-0000001270f2', repeat('f', 64))$$,
  'la fila de otro negocio no devuelve nada');
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000127a1', true);
select is((select count(*)::int from public.enlaces_turno), 1, 'ni crea un enlace');

select * from finish();
rollback;
