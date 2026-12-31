-- Poda del tope general de pedidos de código: podar_pedidos_codigo_web_global() (scheduler_job, sin contexto de
-- negocio) borra de `pedidos_codigo_web_global` las filas de más de una hora, que ya no cuentan para ningún tope,
-- aunque no entre ningún pedido nuevo; conserva las demás y no cambia lo que cuenta registrar_pedido_codigo_global.
begin;
select plan(12);

do $$
begin
  execute format('grant %I to current_user with inherit false, set true', 'scheduler_job');
  execute format('grant %I to current_user with inherit false, set true', 'web_reservas');
end
$$;

-- Ejecuta p_sql (un solo valor) con el rol p_rol y sin contexto de negocio. Devuelve el texto o 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_sql text) returns text
language plpgsql as $$
declare
  v_res text;
begin
  perform set_config('app.current_tenant_id', '', true);
  execute format('set role %I', p_rol);
  begin
    execute p_sql into v_res;
  exception when others then
    reset role;
    return 'err ' || sqlstate;
  end;
  reset role;
  return v_res;
end
$$;

create function pg_temp.podar() returns text
language sql as $$
  select pg_temp.como('scheduler_job', 'select public.podar_pedidos_codigo_web_global()::text');
$$;

-- La primera letra del hash identifica cada fila.
create function pg_temp.quedan() returns text
language sql as $$
  select coalesce(string_agg(left(email_hash, 1), '' order by email_hash), '') from public.pedidos_codigo_web_global;
$$;

delete from public.pedidos_codigo_web_global;
insert into public.pedidos_codigo_web_global (email_hash, created_at) values
  (repeat('1', 64), now()),
  (repeat('2', 64), now() - interval '59 minutes 59 seconds'),
  (repeat('3', 64), now() - interval '1 hour'),                    -- el borde: todavía no se borra
  (repeat('a', 64), now() - interval '1 hour 1 microsecond'),
  (repeat('b', 64), now() - interval '61 minutes'),
  (repeat('c', 64), now() - interval '30 days'),
  (repeat('4', 64), now() - interval '50 minutes'),                -- un hash con filas vigentes y vencidas
  (repeat('4', 64), now() - interval '10 minutes'),
  (repeat('4', 64), now() - interval '2 hours');

select is(pg_temp.podar(), '4', 'el job poda sin que entre ningún pedido y devuelve cuántas filas borró');  -- 1
select is(pg_temp.quedan(), '12344', 'borra las de más de una hora; conserva las vigentes y la del borde');  -- 2
select is(pg_temp.podar(), '0', 'una segunda poda no borra nada más');  -- 3

-- El tope cuenta igual que antes: dos pedidos vigentes del hash 4
select matches(pg_temp.como('web_reservas', $q$select admitido::text || ',' || espera_seg::text
    from public.registrar_pedido_codigo_global(repeat('4', 64), 2)$q$), '^false,(599|600|601)$',
  'con tope 2 se rechaza y la espera es la del más viejo que sigue contando');  -- 4
select is(pg_temp.como('web_reservas', $q$select admitido::text
    from public.registrar_pedido_codigo_global(repeat('4', 64), 3)$q$), 'true',
  'con tope 3 todavía hay lugar para uno');  -- 5

-- Permisos
select ok(has_function_privilege('scheduler_job', 'public.podar_pedidos_codigo_web_global()', 'EXECUTE'),
  'scheduler_job ejecuta la poda');  -- 6
select is_empty(
  $$select r from unnest(array['anon', 'authenticated', 'service_role', 'web_reservas', 'enviador', 'bot_service',
                               'dashboard_service', 'platform_admin', 'purge_job']) r
     where has_function_privilege(r, 'public.podar_pedidos_codigo_web_global()', 'EXECUTE')$$,
  'y ningún otro rol de aplicación');  -- 7
select is(pg_temp.como('scheduler_job', 'select count(*)::text from public.pedidos_codigo_web_global'), 'err 42501',
  'scheduler_job no lee la tabla');  -- 8
select is(pg_temp.como('scheduler_job', 'delete from public.pedidos_codigo_web_global'), 'err 42501',
  'scheduler_job no borra de la tabla por su cuenta');  -- 9
select is(pg_temp.como('web_reservas', 'select public.podar_pedidos_codigo_web_global()::text'), 'err 42501',
  'web_reservas no ejecuta la poda');  -- 10
select ok((select prosecdef and proconfig @> array['search_path=""', 'application_name=cruza_negocios:resolucion']
             from pg_proc where oid = 'public.podar_pedidos_codigo_web_global()'::regprocedure),
  'es SECURITY DEFINER, con search_path vacío y la capacidad que abre esa tabla al dueño');  -- 11

-- Volumen: más de un lote en una sola corrida
insert into public.pedidos_codigo_web_global (email_hash, created_at)
  select repeat('d', 64), now() - interval '2 hours' from generate_series(1, 2500);
select is(pg_temp.podar(), '2500', 'borra más de un lote en una corrida');  -- 12

select * from finish();
rollback;
