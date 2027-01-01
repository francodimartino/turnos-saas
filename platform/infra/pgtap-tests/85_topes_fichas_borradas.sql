-- contar_reservas_de_fichas_borradas: cuenta los turnos de las fichas borradas de una cuenta de chat en el negocio del
-- contexto (y de nadie más), devuelve solo cantidades y solo bot_service la ejecuta (ARCHITECTURE.md §2.7).
begin;
select plan(11);

do $$
begin
  delete from vault.secrets where name = 'channel_user_hmac_key';
  perform vault.create_secret('clave-de-prueba-hmac', 'channel_user_hmac_key');
end
$$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000085f1', 'A', 'topes-85-a'),
  ('00000000-0000-0000-0000-0000000085f2', 'B', 'topes-85-b');
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000000085d1', '00000000-0000-0000-0000-0000000085f1', 'P A'),
  ('00000000-0000-0000-0000-0000000085d2', '00000000-0000-0000-0000-0000000085f2', 'P B');
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  ('00000000-0000-0000-0000-0000000085c1', '00000000-0000-0000-0000-0000000085f1', 'S A', 30, 100),
  ('00000000-0000-0000-0000-0000000085c2', '00000000-0000-0000-0000-0000000085f2', 'S B', 30, 100);
insert into public.professional_services (tenant_id, professional_id, service_id, confirmation_mode) values
  ('00000000-0000-0000-0000-0000000085f1', '00000000-0000-0000-0000-0000000085d1',
   '00000000-0000-0000-0000-0000000085c1', 'auto'),
  ('00000000-0000-0000-0000-0000000085f2', '00000000-0000-0000-0000-0000000085d2',
   '00000000-0000-0000-0000-0000000085c2', 'auto');

-- Fichas: a1 y a2 borradas de la cuenta 'tg-85'; a3 viva (sin seudónimo); a4 borrada de otra cuenta; b1 borrada de
-- 'tg-85' en el otro negocio.
insert into public.end_customers (id, tenant_id, channel_user_hash, deleted_at)
select f.id::uuid, f.negocio::uuid,
       case when f.cuenta is null then null
            else public.pseudonymize_channel_user(f.negocio::uuid, 'telegram', f.cuenta) end,
       case when f.cuenta is null then null else now() end
  from (values
    ('00000000-0000-0000-0000-0000000085a1', '00000000-0000-0000-0000-0000000085f1', 'tg-85'),
    ('00000000-0000-0000-0000-0000000085a2', '00000000-0000-0000-0000-0000000085f1', 'tg-85'),
    ('00000000-0000-0000-0000-0000000085a3', '00000000-0000-0000-0000-0000000085f1', null),
    ('00000000-0000-0000-0000-0000000085a4', '00000000-0000-0000-0000-0000000085f1', 'tg-otra'),
    ('00000000-0000-0000-0000-0000000085e1', '00000000-0000-0000-0000-0000000085f2', 'tg-85')
  ) as f(id, negocio, cuenta);

-- Por ficha, en horarios que no se pisan: dos confirmados futuros y uno cancelado, todos recién creados.
insert into public.bookings (tenant_id, end_customer_id, service_id, professional_id, time_range, status)
select ec.tenant_id, ec.id,
       case ec.tenant_id when '00000000-0000-0000-0000-0000000085f1' then '00000000-0000-0000-0000-0000000085c1'::uuid
            else '00000000-0000-0000-0000-0000000085c2'::uuid end,
       case ec.tenant_id when '00000000-0000-0000-0000-0000000085f1' then '00000000-0000-0000-0000-0000000085d1'::uuid
            else '00000000-0000-0000-0000-0000000085d2'::uuid end,
       tstzrange(h.inicio, h.inicio + interval '30 minutes', '[)'),
       case when h.n = 3 then 'cancelled' else 'confirmed' end
  from (select id, tenant_id, row_number() over (order by id) as f from public.end_customers
         where tenant_id in ('00000000-0000-0000-0000-0000000085f1', '00000000-0000-0000-0000-0000000085f2')) ec
 cross join lateral (
   select n, date_trunc('hour', now()) + (ec.f * 10 + n) * interval '1 day' as inicio from generate_series(1, 3) n
 ) h;

do $$
begin
  execute format('grant %I to current_user with inherit false, set true', 'bot_service');
end
$$;

-- Como bot_service con el negocio p_ctx ('' = sin contexto): 'activos/por_hora' o 'err <sqlstate>'.
create function pg_temp.contar(p_ctx text, p_canal text, p_cuenta text, p_desde timestamptz default now() - interval '1 hour')
returns text language plpgsql as $$
declare
  v text;
begin
  perform set_config('app.current_tenant_id', p_ctx, true);
  set local role bot_service;
  begin
    select activos || '/' || por_hora into v
      from public.contar_reservas_de_fichas_borradas(p_canal, p_cuenta, now(), p_desde);
  exception when others then
    v := 'err ' || sqlstate;
  end;
  reset role;
  perform set_config('app.current_tenant_id', '', true);
  return v;
end
$$;

select is(pg_temp.contar('00000000-0000-0000-0000-0000000085f1', 'telegram', 'tg-85'), '4/6',
  'suma las fichas borradas de la cuenta: los cancelados cuentan por hora y no como activos');
select is(pg_temp.contar('00000000-0000-0000-0000-0000000085f2', 'telegram', 'tg-85'), '2/3',
  'cada negocio cuenta solo lo suyo');
select is(pg_temp.contar('00000000-0000-0000-0000-0000000085f1', 'telegram', 'tg-otra'), '2/3',
  'otra cuenta no suma los turnos ajenos');
select is(pg_temp.contar('00000000-0000-0000-0000-0000000085f1', 'telegram', 'tg-nueva'), '0/0',
  'una cuenta sin fichas borradas da cero');
select is(pg_temp.contar('00000000-0000-0000-0000-0000000085f1', 'whatsapp', 'tg-85'), '0/0',
  'el canal es parte del seudonimo');
select is(pg_temp.contar('00000000-0000-0000-0000-0000000085f1', 'telegram', 'tg-85', now() + interval '1 hour'), '4/0',
  'lo creado antes de la ventana no cuenta por hora');
select is(pg_temp.contar('', 'telegram', 'tg-85'), 'err 42501', 'sin contexto de negocio no responde');

select function_returns('public', 'contar_reservas_de_fichas_borradas',
  array['text', 'text', 'timestamp with time zone', 'timestamp with time zone'], 'setof record',
  'devuelve un registro, no fichas');
select is(
  (select array_to_string(proargnames[5:], ',') from pg_proc
    where oid = 'public.contar_reservas_de_fichas_borradas(text, text, timestamptz, timestamptz)'::regprocedure),
  'activos,por_hora', 'solo devuelve las dos cantidades');
select ok(has_function_privilege('bot_service',
  'public.contar_reservas_de_fichas_borradas(text, text, timestamptz, timestamptz)', 'execute'),
  'bot_service la ejecuta');
select is(
  (select count(*)::int
     from unnest(array['anon', 'authenticated', 'service_role', 'dashboard_service', 'web_reservas', 'enviador']) r
    where has_function_privilege(r,
      'public.contar_reservas_de_fichas_borradas(text, text, timestamptz, timestamptz)', 'execute')),
  0, 'ningun otro rol la ejecuta');

select * from finish();
rollback;
