-- Un canal de Telegram solo puede existir verificado: la base rechaza cualquier fila de Telegram con verificado_at
-- nulo, al insertar y al actualizar, con cada rol que escribe en canales_cliente. El email y WhatsApp declarados
-- siguen permitidos. Cubre también: aislamiento entre negocios con los roles reales, duplicados y bordes.
begin;
select plan(30);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['bot_service', 'dashboard_service', 'web_reservas'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

-- Ejecuta p_sql (un solo texto) como p_rol con el negocio p_ctx (puede ser nulo). Devuelve el texto o 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_ctx text, p_sql text) returns text
language plpgsql as $$
declare
  v_res text;
begin
  perform set_config('app.current_tenant_id', coalesce(p_ctx, ''), true);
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
  ('00000000-0000-0000-0000-000000009111', 'A', 'tgv-a'),
  ('00000000-0000-0000-0000-000000009112', 'B', 'tgv-b');
insert into public.end_customers (id, tenant_id, name) values
  ('00000000-0000-0000-0000-00000000a111', '00000000-0000-0000-0000-000000009111', 'Ana'),
  ('00000000-0000-0000-0000-00000000a112', '00000000-0000-0000-0000-000000009111', 'Beto'),
  ('00000000-0000-0000-0000-00000000a113', '00000000-0000-0000-0000-000000009111', 'Absorbida'),
  ('00000000-0000-0000-0000-00000000a114', '00000000-0000-0000-0000-000000009111', 'Principal'),
  ('00000000-0000-0000-0000-00000000b111', '00000000-0000-0000-0000-000000009112', 'Ana en B');

-- La restricción existe y es de tipo CHECK.
select is((select contype::text from pg_constraint
            where conrelid = 'public.canales_cliente'::regclass and conname = 'canales_cliente_telegram_verificado'),
  'c', 'la restricción canales_cliente_telegram_verificado existe');  -- 1
select ok((select convalidated from pg_constraint
            where conrelid = 'public.canales_cliente'::regclass and conname = 'canales_cliente_telegram_verificado'),
  'la restricción está validada');  -- 2

-- INSERT de Telegram sin verificar: falla con cada rol que escribe canales.
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009111',
  $$insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador)
    values ('00000000-0000-0000-0000-000000009111', '00000000-0000-0000-0000-00000000a111', 'telegram', 't1')
    returning 'ok'$$), 'err 23514', 'bot_service no inserta Telegram sin verificar');  -- 3
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009111',
  $$insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador)
    values ('00000000-0000-0000-0000-000000009111', '00000000-0000-0000-0000-00000000a111', 'telegram', 't1')
    returning 'ok'$$), 'err 23514', 'dashboard_service no inserta Telegram sin verificar');  -- 4
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-000000009111',
  $$insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador)
    values ('00000000-0000-0000-0000-000000009111', '00000000-0000-0000-0000-00000000a111', 'telegram', 't1')
    returning 'ok'$$), 'err 23514', 'web_reservas no inserta Telegram sin verificar');  -- 5
select throws_ok($$insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at)
  values ('00000000-0000-0000-0000-000000009111', '00000000-0000-0000-0000-00000000a111', 'telegram', 't1', null)$$,
  '23514', null, 'tampoco lo inserta el dueño de la tabla con verificado_at nulo explícito');  -- 6

-- Casos borde: identificador vacío o duplicado no se cuelan por la restricción.
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009111',
  $$insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador)
    values ('00000000-0000-0000-0000-000000009111', '00000000-0000-0000-0000-00000000a111', 'telegram', '')
    returning 'ok'$$), 'err 23514', 'un identificador vacío de Telegram sin verificar sigue fallando');  -- 7

-- El bot crea el canal verificado al escribir la persona.
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009111',
  $$insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at)
    values ('00000000-0000-0000-0000-000000009111', '00000000-0000-0000-0000-00000000a111', 'telegram', 't1', now())
    returning 'ok'$$), 'ok', 'bot_service inserta Telegram verificado');  -- 8
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009111',
  $$insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at)
    values ('00000000-0000-0000-0000-000000009111', '00000000-0000-0000-0000-00000000a111', 'telegram', 't1', now())
    returning 'ok'$$), 'err 23505', 'el duplicado verificado choca con la unicidad, no con la restricción');  -- 9

-- UPDATE: no se puede volver a dejar sin verificar un canal de Telegram.
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009111',
  $$update public.canales_cliente set verificado_at = null where identificador = 't1' returning 'ok'$$),
  'err 23514', 'bot_service no deja sin verificar un Telegram');  -- 10
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009111',
  $$update public.canales_cliente set verificado_at = null where identificador = 't1' returning 'ok'$$),
  'err 23514', 'dashboard_service no deja sin verificar un Telegram');  -- 11
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-000000009111',
  $$update public.canales_cliente set verificado_at = null where identificador = 't1' returning 'ok'$$),
  'err 23514', 'web_reservas no deja sin verificar un Telegram');  -- 12
select throws_ok($$update public.canales_cliente set verificado_at = null where identificador = 't1'$$,
  '23514', null, 'el dueño de la tabla tampoco');  -- 13
select is((select count(*) from public.canales_cliente where canal = 'telegram' and verificado_at is null),
  0::bigint, 'no queda ningún Telegram sin verificar');  -- 14

-- Mover el canal verificado a otra ficha (unir fichas) sigue andando y no cambia la verificación.
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009111',
  $$with u as (update public.canales_cliente set end_customer_id = '00000000-0000-0000-0000-00000000a112'
                where identificador = 't1' returning 1) select count(*)::text from u$$),
  '1', 'dashboard_service mueve un Telegram verificado a otra ficha');  -- 15
select ok((select verificado_at is not null from public.canales_cliente where identificador = 't1'),
  'el canal movido sigue verificado');  -- 16

-- La unión de fichas con la función real conserva el canal de Telegram verificado y no choca con la restricción.
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-000000009111', true);
insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) values
  ('00000000-0000-0000-0000-000000009111', '00000000-0000-0000-0000-00000000a113', 'telegram', 't2', now());
select lives_ok($$select public.unir_end_customers_core('00000000-0000-0000-0000-00000000a114',
  '00000000-0000-0000-0000-00000000a113', 'staff', null)$$, 'unir fichas con Telegram verificado funciona');  -- 17
select is((select count(*) from public.canales_cliente
            where end_customer_id = '00000000-0000-0000-0000-00000000a114' and canal = 'telegram'
              and verificado_at is not null), 1::bigint,
  'la ficha principal quedó con el Telegram verificado de la absorbida');  -- 18
select set_config('app.current_tenant_id', '', true);

-- Email y WhatsApp declarados (sin verificar) siguen permitidos.
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009111',
  $$insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador)
    values ('00000000-0000-0000-0000-000000009111', '00000000-0000-0000-0000-00000000a111', 'email', 'a@a.test')
    returning 'ok'$$), 'ok', 'el email sin verificar sigue permitido');  -- 19
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-000000009111',
  $$insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador)
    values ('00000000-0000-0000-0000-000000009111', '00000000-0000-0000-0000-00000000a111', 'whatsapp', 'w1')
    returning 'ok'$$), 'ok', 'WhatsApp sin verificar sigue permitido');  -- 20
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009111',
  $$update public.canales_cliente set verificado_at = now() where identificador = 'a@a.test' returning 'ok'$$),
  'ok', 'el email declarado se puede verificar');  -- 21

-- Aislamiento entre dos negocios con los roles reales.
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009112',
  $$insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at)
    values ('00000000-0000-0000-0000-000000009112', '00000000-0000-0000-0000-00000000b111', 'telegram', 't1', now())
    returning 'ok'$$), 'ok', 'el mismo usuario de Telegram en otro negocio es otra fila');  -- 22
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009112',
  $$select count(*)::text from public.canales_cliente where tenant_id = '00000000-0000-0000-0000-000000009111'$$),
  '0', 'el negocio B no ve los canales de A');  -- 23
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009112',
  $$insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at)
    values ('00000000-0000-0000-0000-000000009111', '00000000-0000-0000-0000-00000000a111', 'telegram', 't9', now())
    returning 'ok'$$), 'err 42501', 'el negocio B no inserta un canal en A');  -- 24
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009112',
  $$with u as (update public.canales_cliente set verificado_at = now() returning 1) select count(*)::text from u$$),
  '1', 'el negocio B solo actualiza su propio canal');  -- 25
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-000000009112',
  $$insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador)
    values ('00000000-0000-0000-0000-000000009112', '00000000-0000-0000-0000-00000000a111', 'telegram', 't7')
    returning 'ok'$$), 'err 23514', 'sin verificar sigue fallando también en B (la restricción va antes de la FK)');  -- 26
select is(pg_temp.como('bot_service', null,
  $$insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at)
    values ('00000000-0000-0000-0000-000000009111', '00000000-0000-0000-0000-00000000a111', 'telegram', 't8', now())
    returning 'ok'$$), 'err 42501', 'sin negocio en el contexto no se inserta');  -- 27
select is((select count(*) from public.canales_cliente where tenant_id = '00000000-0000-0000-0000-000000009111'
            and canal = 'telegram'), 2::bigint, 'A conserva sus dos canales de Telegram');  -- 28
select is((select count(*) from public.canales_cliente where tenant_id = '00000000-0000-0000-0000-000000009112'
            and canal = 'telegram'), 1::bigint, 'B tiene el suyo');  -- 29
select is((select count(*) from public.canales_cliente where canal = 'telegram' and verificado_at is null),
  0::bigint, 'al final no hay ningún Telegram sin verificar');  -- 30

select * from finish();
rollback;
