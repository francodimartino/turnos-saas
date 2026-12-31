-- Aviso de cambio de persona: la función es solo del enviador, solo ve su negocio y decide qué sigue vigente.
begin;
select plan(5);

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

select * from finish();
rollback;
