-- Tope general de pedidos de código por email (pedidos_codigo_web_global y registrar_pedido_codigo_global): la tabla
-- no es de ningún negocio (sin tenant_id ni policy) y la web no puede leerla ni escribirla; solo ejecuta la función,
-- que cuenta y registra en un paso, suma los negocios y devuelve únicamente si se admite y cuánto esperar. Se prueba
-- con el rol real y dos negocios. Los privilegios exactos de todas las tablas y funciones de la web están además en
-- turnos_78, el aislamiento general en turnos_79 y el allowlist de funciones definer en el meta-test 44.
begin;
select plan(30);

do $$
begin
  execute 'grant web_reservas to current_user with inherit false, set true';
end
$$;

-- Ejecuta p_sql (un solo texto) como web_reservas con el tenant p_tenant (puede ser null). Devuelve el texto o
-- 'err <sqlstate>'.
create function pg_temp.como_web(p_tenant text, p_sql text) returns text
language plpgsql as $$
declare
  v_res text;
begin
  perform set_config('app.current_tenant_id', coalesce(p_tenant, ''), true);
  execute format('set role %I', 'web_reservas');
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

-- El pedido de un email (su hash) con el tope p_limite, en el contexto del negocio p_tenant: 'admitido,espera'.
create function pg_temp.pedir(p_tenant text, p_hash text, p_limite integer) returns text
language sql as $$
  select pg_temp.como_web(p_tenant,
    format('select admitido::text || '','' || espera_seg::text from public.registrar_pedido_codigo_global(%L, %s)',
           p_hash, p_limite));
$$;

insert into public.tenants (id, name, slug, status) values
  ('00000000-0000-0000-0000-0000000084a1', 'A', 'global-a', 'active'),
  ('00000000-0000-0000-0000-0000000084b1', 'B', 'global-b', 'active');

-- Forma de la tabla: sin negocio, solo un hash y la fecha
select is(
  (select string_agg(attname::text, ',' order by attname) from pg_attribute
    where attrelid = 'public.pedidos_codigo_web_global'::regclass and attnum > 0 and not attisdropped),
  'created_at,email_hash,id', 'pedidos_codigo_web_global no tiene tenant_id: solo id, email_hash y created_at');  -- 1
select ok((select relrowsecurity from pg_class where oid = 'public.pedidos_codigo_web_global'::regclass),
  'tiene RLS activada');  -- 2
select is((select count(*) from pg_policies where schemaname = 'public' and tablename = 'pedidos_codigo_web_global'
            and policyname <> 'dueno_cruza_negocios'),
  0::bigint, 'y ninguna policy salvo la del dueño (FORCE RLS): nadie que no sea el dueño la ve');  -- 3
select throws_ok($$insert into public.pedidos_codigo_web_global (email_hash) values ('ana@ejemplo.test')$$,
  '23514', null, 'un email en claro se rechaza');  -- 4
select throws_ok($$insert into public.pedidos_codigo_web_global (email_hash) values (repeat('A', 64))$$,
  '23514', null, 'un hash en mayúsculas se rechaza');  -- 5
select throws_ok($$insert into public.pedidos_codigo_web_global (email_hash) values (repeat('a', 63))$$,
  '23514', null, 'un hash de 63 caracteres se rechaza');  -- 6

-- La web no toca la tabla
select is(pg_temp.como_web('00000000-0000-0000-0000-0000000084a1', 'select count(*)::text from public.pedidos_codigo_web_global'),
  'err 42501', 'web_reservas no lee la tabla');  -- 7
select is(pg_temp.como_web('00000000-0000-0000-0000-0000000084a1',
  $q$insert into public.pedidos_codigo_web_global (email_hash) values (repeat('a', 64))$q$),
  'err 42501', 'web_reservas no inserta en la tabla');  -- 8
select is(pg_temp.como_web('00000000-0000-0000-0000-0000000084a1', 'delete from public.pedidos_codigo_web_global'),
  'err 42501', 'web_reservas no borra de la tabla');  -- 9
select ok(not has_any_column_privilege('web_reservas', 'public.pedidos_codigo_web_global', 'SELECT,INSERT,UPDATE,REFERENCES')
          and not has_table_privilege('web_reservas', 'public.pedidos_codigo_web_global', 'DELETE,TRUNCATE,TRIGGER')
          and not has_any_column_privilege('enviador', 'public.pedidos_codigo_web_global', 'SELECT,INSERT,UPDATE')
          and not has_any_column_privilege('bot_service', 'public.pedidos_codigo_web_global', 'SELECT,INSERT,UPDATE')
          and not has_any_column_privilege('dashboard_service', 'public.pedidos_codigo_web_global', 'SELECT,INSERT,UPDATE'),
  'ningún rol de aplicación tiene privilegios sobre la tabla');  -- 10

-- La función: solo la web la ejecuta y es SECURITY DEFINER con search_path vacío
select ok(has_function_privilege('web_reservas', 'public.registrar_pedido_codigo_global(text, integer)', 'EXECUTE')
          and not has_function_privilege('enviador', 'public.registrar_pedido_codigo_global(text, integer)', 'EXECUTE')
          and not has_function_privilege('bot_service', 'public.registrar_pedido_codigo_global(text, integer)', 'EXECUTE')
          and not has_function_privilege('dashboard_service', 'public.registrar_pedido_codigo_global(text, integer)', 'EXECUTE')
          and not has_function_privilege('anon', 'public.registrar_pedido_codigo_global(text, integer)', 'EXECUTE')
          and not has_function_privilege('authenticated', 'public.registrar_pedido_codigo_global(text, integer)', 'EXECUTE'),
  'solo web_reservas ejecuta registrar_pedido_codigo_global');  -- 11
select ok((select prosecdef and proconfig @> array['search_path=""']
             from pg_proc where oid = 'public.registrar_pedido_codigo_global(text, integer)'::regprocedure),
  'es SECURITY DEFINER con search_path vacío');  -- 12

-- Bordes del tope (límite 3): el tercero pasa y el cuarto no, desde dos negocios que se suman
select is(pg_temp.pedir('00000000-0000-0000-0000-0000000084a1', repeat('a', 64), 3), 'true,0',
  'primer pedido desde A: admitido');  -- 13
select is(pg_temp.pedir('00000000-0000-0000-0000-0000000084b1', repeat('a', 64), 3), 'true,0',
  'segundo, desde B con el mismo hash: admitido (los negocios se suman)');  -- 14
select is(pg_temp.pedir('00000000-0000-0000-0000-0000000084a1', repeat('a', 64), 3), 'true,0',
  'tercero, el borde del tope: admitido');  -- 15
select matches(pg_temp.pedir('00000000-0000-0000-0000-0000000084b1', repeat('a', 64), 3), '^false,(359[0-9]|3600)$',
  'cuarto, desde cualquiera de los dos negocios: rechazado y espera cerca de la hora completa');  -- 16
select is((select count(*) from public.pedidos_codigo_web_global where email_hash = repeat('a', 64)), 3::bigint,
  'el rechazado no se registró');  -- 17

-- Otro email no comparte el tope; el mismo con otro tope sí lo ve
select is(pg_temp.pedir('00000000-0000-0000-0000-0000000084a1', repeat('b', 64), 3), 'true,0',
  'otro hash tiene su propia cuenta');  -- 18
select matches(pg_temp.pedir('00000000-0000-0000-0000-0000000084a1', repeat('a', 64), 2), '^false,',
  'con un tope menor, los tres registrados ya lo pasan');  -- 19

-- La respuesta es solo (admitido, espera): sin filas, hashes ni conteos
select is(
  (select string_agg(a.attname::text, ',' order by a.attnum)
     from pg_proc p cross join lateral unnest(p.proargnames, p.proargmodes) with ordinality as a(attname, modo, attnum)
    where p.oid = 'public.registrar_pedido_codigo_global(text, integer)'::regprocedure and a.modo = 't'),
  'admitido,espera_seg', 'devuelve solo admitido y espera_seg');  -- 20

-- Espera: la del pedido más viejo que tiene que salir de la hora, no la del más nuevo
insert into public.pedidos_codigo_web_global (email_hash, created_at) values
  (repeat('c', 64), now() - interval '50 minutes'),
  (repeat('c', 64), now() - interval '10 minutes');
select matches(pg_temp.pedir('00000000-0000-0000-0000-0000000084a1', repeat('c', 64), 2), '^false,(599|600|601)$',
  'la espera es la que falta para que salga el más viejo de los dos (unos 10 minutos)');  -- 21

-- Vencimiento: los de más de una hora no cuentan y cualquier llamada los borra, de cualquier email
insert into public.pedidos_codigo_web_global (email_hash, created_at) values
  (repeat('d', 64), now() - interval '61 minutes'),
  (repeat('d', 64), now() - interval '2 hours'),
  (repeat('e', 64), now() - interval '61 minutes'),
  (repeat('e', 64), now() - interval '59 minutes');
select is(pg_temp.pedir('00000000-0000-0000-0000-0000000084b1', repeat('d', 64), 1), 'true,0',
  'los pedidos de hace más de una hora no cuentan');  -- 22
select is((select count(*) from public.pedidos_codigo_web_global where email_hash = repeat('d', 64)), 1::bigint,
  'y se borraron al llamar (solo queda el nuevo)');  -- 23
select is((select count(*) from public.pedidos_codigo_web_global where email_hash = repeat('e', 64)), 1::bigint,
  'la llamada de otro email también borró el vencido de este, sin tocar el de 59 minutos');  -- 24

-- Argumentos inválidos: nunca se registra nada
select is(pg_temp.pedir('00000000-0000-0000-0000-0000000084a1', repeat('f', 64), 0), 'err 22023', 'un tope de 0 se rechaza');  -- 25
select is(pg_temp.pedir('00000000-0000-0000-0000-0000000084a1', 'ana@ejemplo.test', 5), 'err 22023',
  'un email en claro se rechaza');  -- 26
select is(pg_temp.como_web('00000000-0000-0000-0000-0000000084a1',
  $q$select admitido::text from public.registrar_pedido_codigo_global(null, 5)$q$), 'err 22023', 'un hash nulo se rechaza');  -- 27
select is((select count(*) from public.pedidos_codigo_web_global where email_hash = repeat('f', 64)), 0::bigint,
  'ningún argumento inválido dejó un registro');  -- 28

-- No hay forma de ligar un registro a un negocio ni a una ficha desde la base
select is((select count(*) from pg_constraint where conrelid = 'public.pedidos_codigo_web_global'::regclass and contype = 'f'),
  0::bigint, 'la tabla no tiene claves foráneas a negocios ni a fichas');  -- 29
select is(pg_temp.pedir(null, repeat('9', 64), 1), 'true,0',
  'la función no necesita el contexto de un negocio: sin él funciona igual y no lee nada de ninguno');  -- 30

select * from finish();
rollback;
