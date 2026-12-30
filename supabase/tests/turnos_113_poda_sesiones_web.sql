-- Poda de las sesiones de la web de reservas: podar_datos_web_vencidos() (scheduler_job, sin contexto de negocio)
-- borra, en todos los negocios, las sesiones que dejaron de valer hace más de 24 horas (cerradas, vencidas, 14 días
-- sin uso o 30 días desde su creación) y conserva las vigentes y las que dejaron de valer hace menos.
begin;
select plan(8);

do $$
begin
  execute format('grant %I to current_user with inherit false, set true', 'scheduler_job');
end
$$;

-- La poda como la ejecuta el job: con su rol y sin contexto de negocio.
create function pg_temp.podar() returns void
language plpgsql as $$
begin
  set local role scheduler_job;
  perform set_config('app.current_tenant_id', '', true);
  perform * from public.podar_datos_web_vencidos();
  reset role;
end
$$;

-- El último carácter del token_hash identifica la fila.
create function pg_temp.quedan() returns text
language sql as $$
  select coalesce(string_agg(right(token_hash, 1), '' order by right(token_hash, 1)), '')
    from public.sesiones_web
   where tenant_id in ('00000000-0000-0000-0000-0000000113a1', '00000000-0000-0000-0000-0000000113b1');
$$;

insert into public.tenants (id, name, slug, status, deactivated_at) values
  ('00000000-0000-0000-0000-0000000113a1', 'A', 'poda-sesiones-a', 'active', null),
  ('00000000-0000-0000-0000-0000000113b1', 'B', 'poda-sesiones-b', 'active', null);
insert into public.end_customers (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000000113f1', '00000000-0000-0000-0000-0000000113a1', 'Ficha A'),
  ('00000000-0000-0000-0000-0000000113f2', '00000000-0000-0000-0000-0000000113b1', 'Ficha B');

-- Cada fila: cuándo se creó, cuándo se usó por última vez, cuándo vence y cuándo se cerró (hace cuánto; en
-- expira_at, un valor negativo es un vencimiento futuro).
insert into public.sesiones_web (tenant_id, end_customer_id, token_hash, created_at, ultimo_uso_at, expira_at,
                                 revocada_at)
select t, f, repeat('0', 63) || k, now() - creada, now() - usada, now() - vence, now() - cerrada
  from (values
    -- vigentes
    ('a', '1', interval '1 hour', interval '1 hour', -interval '29 days', null::interval),
    ('a', '2', interval '29 days 23 hours', interval '1 hour', -interval '1 hour', null),
    ('a', '3', interval '20 days', interval '13 days 23 hours', -interval '10 days', null),
    -- ya no valen, pero hace menos de 24 horas (o justo 24): se conservan
    ('a', '4', interval '2 days', interval '2 days', -interval '20 days', interval '23 hours'),
    ('a', '5', interval '10 days', interval '10 days', interval '23 hours', null),
    ('b', '6', interval '20 days', interval '14 days 23 hours', -interval '10 days', null),
    ('b', '7', interval '2 days', interval '2 days', -interval '20 days', interval '24 hours'),
    -- ya no valen hace más de 24 horas: se borran
    ('a', 'a', interval '3 days', interval '3 days', -interval '20 days', interval '25 hours'),
    ('a', 'b', interval '10 days', interval '10 days', interval '25 hours', null),
    ('b', 'c', interval '20 days', interval '15 days 1 hour', -interval '10 days', null),
    ('b', 'd', interval '31 days 1 hour', interval '1 hour', interval '1 day 1 hour', null),
    ('b', 'e', interval '90 days', interval '60 days', interval '60 days', interval '70 days')
  ) v (negocio, k, creada, usada, vence, cerrada)
 cross join lateral (values (
    case negocio when 'a' then '00000000-0000-0000-0000-0000000113a1'::uuid
                 else '00000000-0000-0000-0000-0000000113b1'::uuid end,
    case negocio when 'a' then '00000000-0000-0000-0000-0000000113f1'::uuid
                 else '00000000-0000-0000-0000-0000000113f2'::uuid end
  )) n (t, f);

select is(pg_temp.quedan(), '1234567abcde', 'antes de podar están las doce sesiones');  -- 1
select lives_ok('select pg_temp.podar()', 'el job poda sin contexto de negocio');  -- 2
select is(pg_temp.quedan(), '1234567',
  'borra las cerradas, vencidas, sin uso y de más de 30 días de los dos negocios; conserva el resto');  -- 3
select is((select count(*) from public.sesiones_web where right(token_hash, 1) in ('1', '2', '3')
             and public.sesion_web_vigente(created_at, ultimo_uso_at, expira_at, revocada_at)), 3::bigint,
  'las vigentes siguen valiendo');  -- 4
select lives_ok('select pg_temp.podar()', 'una segunda poda no falla');  -- 5
select is(pg_temp.quedan(), '1234567', 'y no borra nada más');  -- 6

-- Volumen: más de un lote en una sola corrida.
insert into public.sesiones_web (tenant_id, end_customer_id, token_hash, created_at, ultimo_uso_at, expira_at,
                                 revocada_at)
select '00000000-0000-0000-0000-0000000113a1', '00000000-0000-0000-0000-0000000113f1',
       'f' || lpad(g::text, 63, '0'), now() - interval '5 days', now() - interval '5 days',
       now() + interval '1 day', now() - interval '3 days'
  from generate_series(1, 2500) g;
select pg_temp.podar();
select is((select count(*) from public.sesiones_web where left(token_hash, 1) = 'f'), 0::bigint,
  'con miles de sesiones cerradas las borra todas en varios lotes');  -- 7
select is((select count(*) from public.end_customers where id in
            ('00000000-0000-0000-0000-0000000113f1', '00000000-0000-0000-0000-0000000113f2')), 2::bigint,
  'la poda no toca las fichas');  -- 8

select * from finish();
rollback;
