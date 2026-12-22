-- Duración de la sesión web: vence a los 14 días sin uso o a los 30 días desde que se creó, aunque se use.
-- Cubre los bordes (13 d 23 h, 14 d, 29 d y 30 d), que el último uso se mueve sin tocar la verificación del código
-- (ver o borrar datos sigue exigiendo un código reciente), el aislamiento entre negocios con el rol real de la web y la
-- prueba negativa por rol (ningún otro rol toca las sesiones ni la función de vigencia).
begin;
select plan(27);

do $$
begin
  execute 'grant web_reservas to current_user with inherit false, set true';
end
$$;

-- Ejecuta p_sql como p_rol con el negocio p_ctx. Un select devuelve su valor como texto; lo demás, 'ok <filas>'.
-- Un error devuelve 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_ctx text, p_sql text) returns text
language plpgsql as $$
declare
  v text;
  v_filas bigint;
begin
  execute format('set role %I', p_rol);
  perform set_config('app.current_tenant_id', coalesce(p_ctx, ''), true);
  begin
    if lower(left(ltrim(p_sql), 6)) = 'select' then
      execute p_sql into v;
      reset role;
      return coalesce(v, '<null>');
    end if;
    execute p_sql;
    get diagnostics v_filas = row_count;
    reset role;
    return 'ok ' || v_filas;
  exception when others then
    reset role;
    return 'err ' || sqlstate;
  end;
end
$$;

insert into public.tenants (id, name, slug, status) values
  ('00000000-0000-0000-0000-0000000045a1', 'A', 'dur-a', 'active'),
  ('00000000-0000-0000-0000-0000000045b1', 'B', 'dur-b', 'active');
insert into public.end_customers (id, tenant_id, name) values
  ('00000000-0000-0000-0000-00000000a451', '00000000-0000-0000-0000-0000000045a1', 'Ana'),
  ('00000000-0000-0000-0000-00000000b451', '00000000-0000-0000-0000-0000000045b1', 'Beto');

-- Sesiones con fechas fijadas a mano (el superusuario puede escribir created_at y ultimo_uso_at)
-- Un CHECK de la tabla impide que expira_at pase de created_at + 30 días: en una fila, la '4' vence por expira_at y por
-- el tope a la vez. El tope solo (con expira_at posterior) se aísla llamando a la función, en la prueba 26.
insert into public.sesiones_web
  (tenant_id, end_customer_id, token_hash, created_at, ultimo_uso_at, expira_at, codigo_verificado_at, revocada_at)
select '00000000-0000-0000-0000-0000000045a1', '00000000-0000-0000-0000-00000000a451', repeat(t, 64),
       now() - creada, now() - uso, now() - creada + interval '30 days', now() - interval '3 days', revocada
  from (values
    ('1', interval '20 days',          interval '13 days 23 hours', null::timestamptz),
    ('2', interval '20 days',          interval '14 days',          null),
    ('3', interval '29 days',          interval '1 hour',           null),
    ('4', interval '30 days',          interval '0',                null),
    ('5', interval '29 days 23 hours', interval '0',                null),
    ('6', interval '1 day',            interval '1 hour',           now())
  ) as v(t, creada, uso, revocada);
insert into public.sesiones_web (tenant_id, end_customer_id, token_hash, expira_at)
values ('00000000-0000-0000-0000-0000000045b1', '00000000-0000-0000-0000-00000000b451', repeat('b', 64),
        now() + interval '30 days');

create function pg_temp.vigente(p_token text) returns text
language sql as $$
  select pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000045a1',
    format($q$select public.sesion_web_vigente(created_at, ultimo_uso_at, expira_at, revocada_at)
                from public.sesiones_web where token_hash = repeat(%L, 64)$q$, p_token));
$$;

-- ---------------------------------------------------------------------------
-- Bordes de la vigencia
-- ---------------------------------------------------------------------------
select is(pg_temp.vigente('1'), 'true', 'sin uso hace 13 días y 23 horas: vale');  -- 1
select is(pg_temp.vigente('2'), 'false', 'sin uso hace 14 días justos: vencida por inactividad');  -- 2
select is(pg_temp.vigente('3'), 'true', 'creada hace 29 días y usada hace una hora: vale');  -- 3
select is(pg_temp.vigente('4'), 'false', 'creada hace 30 días, aunque se use ahora: vencida por el máximo absoluto');  -- 4
select is(pg_temp.vigente('5'), 'true', 'creada hace 29 días y 23 horas, usada ahora: vale');  -- 5
select is(pg_temp.vigente('6'), 'false', 'una sesión revocada no vale aunque sea reciente');  -- 6

-- ---------------------------------------------------------------------------
-- Aislamiento entre negocios con el rol real de la web
-- ---------------------------------------------------------------------------
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000045a1',
  $q$select count(*) from public.sesiones_web where token_hash = repeat('b', 64)$q$), '0',
  'con el contexto de A no se ve la sesión de B');  -- 7
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000045a1',
  $q$update public.sesiones_web set ultimo_uso_at = now() where token_hash = repeat('b', 64)$q$), 'ok 0',
  'con el contexto de A no se modifica el último uso de la sesión de B');  -- 8
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000045a1',
  $q$update public.sesiones_web set ultimo_uso_at = now() where token_hash = repeat('1', 64)$q$), 'ok 1',
  'la web renueva el último uso de una sesión de su negocio');  -- 9
select is((select codigo_verificado_at from public.sesiones_web where token_hash = repeat('1', 64)),
  now() - interval '3 days',
  'renovar el último uso no toca la verificación del código: ver o borrar datos sigue exigiendo un código reciente');  -- 10
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000045a1',
  $q$update public.sesiones_web set created_at = now() where token_hash = repeat('1', 64)$q$), 'err 42501',
  'la web no puede cambiar created_at (el máximo de 30 días no se estira)');  -- 11
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000045a1',
  $q$delete from public.sesiones_web where token_hash = repeat('1', 64)$q$), 'err 42501',
  'la web no borra sesiones');  -- 12

-- ---------------------------------------------------------------------------
-- Forma de la columna y de la función
-- ---------------------------------------------------------------------------
select col_not_null('public', 'sesiones_web', 'ultimo_uso_at', 'ultimo_uso_at no admite nulos');  -- 13
select throws_ok($$insert into public.sesiones_web (tenant_id, end_customer_id, token_hash, created_at, ultimo_uso_at, expira_at)
  values ('00000000-0000-0000-0000-0000000045a1', '00000000-0000-0000-0000-00000000a451', repeat('e', 64),
          now(), now() - interval '1 day', now() + interval '1 day')$$,
  '23514', null, 'el último uso no puede ser anterior a la creación');  -- 14
select is(has_function_privilege('web_reservas',
  'public.sesion_web_vigente(timestamptz, timestamptz, timestamptz, timestamptz)', 'EXECUTE'), true,
  'web_reservas ejecuta sesion_web_vigente');  -- 15

-- ---------------------------------------------------------------------------
-- Prueba negativa por rol: ni la tabla ni la función
-- ---------------------------------------------------------------------------
select is((select string_agg(r || ':' || has_function_privilege(r,
    'public.sesion_web_vigente(timestamptz, timestamptz, timestamptz, timestamptz)', 'EXECUTE')::text, ',' order by r)
  from unnest(array['anon', 'authenticated', 'service_role', 'bot_service', 'dashboard_service',
                    'platform_admin_readonly', 'enviador']) as r),
  'anon:false,authenticated:false,bot_service:false,dashboard_service:false,enviador:false,platform_admin_readonly:false,service_role:false',
  'ningún otro rol ejecuta sesion_web_vigente');  -- 16
select is((select string_agg(r || ':' || (has_table_privilege(r, 'public.sesiones_web', 'SELECT')
        or has_any_column_privilege(r, 'public.sesiones_web', 'UPDATE'))::text, ',' order by r)
  from unnest(array['anon', 'authenticated', 'service_role', 'bot_service', 'dashboard_service',
                    'platform_admin_readonly', 'enviador']) as r),
  'anon:false,authenticated:false,bot_service:false,dashboard_service:false,enviador:false,platform_admin_readonly:false,service_role:false',
  'ningún otro rol lee ni actualiza sesiones_web');  -- 17
select is((select string_agg(a.attname::text, ',' order by a.attname) from pg_attribute a
    where a.attrelid = 'public.sesiones_web'::regclass and a.attnum > 0 and not a.attisdropped
      and has_column_privilege('web_reservas', a.attrelid, a.attnum, 'UPDATE')),
  'codigo_verificado_at,revocada_at,ultimo_uso_at', 'web_reservas actualiza solo tres columnas de sesiones_web');  -- 18
select is(pg_temp.como('web_reservas', '', $q$select count(*) from public.sesiones_web$q$), '0',
  'sin contexto de negocio la web no ve ninguna sesión');  -- 19

-- Sesión de B vista desde B, para cerrar el aislamiento en los dos sentidos
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000045b1',
  $q$select count(*) from public.sesiones_web$q$), '1', 'con el contexto de B solo se ve su sesión');  -- 20
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000045b1',
  $q$update public.sesiones_web set ultimo_uso_at = now() where token_hash = repeat('1', 64)$q$), 'ok 0',
  'con el contexto de B no se modifica una sesión de A');  -- 21

-- Valores por defecto y comportamiento de la función ante nulos
select is(public.sesion_web_vigente(now() - interval '1 day', now(), now() + interval '1 day', null), true,
  'una sesión creada ayer y usada ahora vale');  -- 22
select is(public.sesion_web_vigente(now() - interval '1 day', now(), now() - interval '1 second', null), false,
  'una sesión con expira_at pasado no vale');  -- 23
select is(public.sesion_web_vigente(now() - interval '14 days' + interval '1 second', now() - interval '14 days' + interval '1 second',
  now() + interval '5 days', null), true, 'a un segundo de cumplir 14 días de inactividad todavía vale');  -- 24
select is(public.sesion_web_vigente(now() - interval '30 days' + interval '1 second', now(),
  now() + interval '1 second', null), true, 'a un segundo de cumplir 30 días desde la creación todavía vale');  -- 25
select is(public.sesion_web_vigente(now() - interval '30 days', now(), now() + interval '1 day', null), false,
  'a los 30 días justos desde la creación vence aunque expira_at diga otra cosa');  -- 26
select is((select column_default is not null from information_schema.columns
            where table_schema = 'public' and table_name = 'sesiones_web' and column_name = 'ultimo_uso_at'), true,
  'una sesión nueva nace con el último uso en su creación (valor por defecto)');  -- 27

select * from finish();
rollback;
