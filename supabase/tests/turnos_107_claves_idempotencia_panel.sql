-- Claves de idempotencia de las altas del panel (tabla claves_idempotencia_panel).
--
-- Qué prueba:
--   1. forma: RLS y FORCE, privilegios mínimos (solo dashboard_service; UPDATE solo de estado, respuesta y fecha),
--      ninguna función auxiliar ejecutable por un rol;
--   2. valores en el borde: clave (UUID en minúsculas), operación, huella, y el par estado/respuesta que va junto;
--   3. una sola fila por (negocio, usuario de Auth, clave): la repetida se rechaza y la de otro usuario no choca;
--   4. completar la respuesta, retomar un pedido en curso y soltar la clave de un alta fallida;
--   5. aislamiento entre dos negocios con roles reales, y sin contexto de negocio no se ve ni se escribe nada;
--   6. purga: al entrar un negocio en purga se borran sus claves y no las de otro;
--   7. anonimizar una ficha (por cualquier camino) borra las claves que la mencionan, solo en su negocio;
--   8. poda global (job de vencimiento): borra las vencidas de todos los negocios, sin contexto, y deja las vigentes.
-- La concurrencia real (dos conexiones a la vez) está en apps/dashboard-backend/dashboard_backend/tests/test_turnos_integracion.py y test_staff_integracion.py.
begin;
select plan(46);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['bot_service', 'dashboard_service', 'platform_admin', 'purge_job', 'scheduler_job',
                               'web_reservas', 'enviador'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
  delete from vault.secrets where name = 'channel_user_hmac_key';
  perform vault.create_secret('clave-de-prueba-hmac', 'channel_user_hmac_key');
end
$$;

-- Ejecuta p_sql como p_rol con el negocio p_ctx ('' = sin contexto). Un select de un valor devuelve ese valor como
-- texto ('<null>' si es nulo); cualquier otra sentencia devuelve 'ok <filas>'. Un error devuelve 'err <sqlstate>'.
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

create function pg_temp.ctx(p_tenant text) returns void
language sql as $$ select set_config('app.current_tenant_id', coalesce(p_tenant, ''), true) $$;

-- A y B activos; C inactivo con el período vencido (para la purga)
insert into public.tenants (id, name, slug, status, deactivated_at) values
  ('00000000-0000-0000-0000-0000000107a1', 'A', 'idempanel-a', 'active', null),
  ('00000000-0000-0000-0000-0000000107b1', 'B', 'idempanel-b', 'active', null),
  ('00000000-0000-0000-0000-0000000107c1', 'C', 'idempanel-c', 'inactive', now() - interval '100 days');
insert into public.tenant_users (id, tenant_id, is_owner, is_active) values
  ('00000000-0000-0000-0000-000000107a01', '00000000-0000-0000-0000-0000000107a1', true, true),
  ('00000000-0000-0000-0000-000000107a02', '00000000-0000-0000-0000-0000000107a1', false, true),
  ('00000000-0000-0000-0000-000000107b01', '00000000-0000-0000-0000-0000000107b1', true, true),
  ('00000000-0000-0000-0000-000000107c01', '00000000-0000-0000-0000-0000000107c1', false, true);

-- ---------------------------------------------------------------------------
-- 1. Forma y privilegios
-- ---------------------------------------------------------------------------
select has_table('public', 'claves_idempotencia_panel', 'existe la tabla');  -- 1
select is((select c.relrowsecurity and c.relforcerowsecurity from pg_class c
            where c.oid = 'public.claves_idempotencia_panel'::regclass),
  true, 'tiene RLS y FORCE');  -- 2
select is((select string_agg(p, ',' order by p)
             from unnest(array['select', 'insert', 'update', 'delete', 'truncate', 'references', 'trigger']) p
            where has_table_privilege('dashboard_service', 'public.claves_idempotencia_panel', p)),
  'delete,insert,select', 'dashboard_service tiene SELECT, INSERT y DELETE de tabla (y no UPDATE de tabla)');  -- 3
select is((select string_agg(a.attname::text, ',' order by a.attname)
             from pg_attribute a
            where a.attrelid = 'public.claves_idempotencia_panel'::regclass and a.attnum > 0 and not a.attisdropped
              and has_column_privilege('dashboard_service', a.attrelid, a.attnum, 'UPDATE')),
  'created_at,estado_http,respuesta,toma', 'dashboard_service solo actualiza estado, respuesta, fecha y toma');  -- 4
select is((select string_agg(r.rol || ':' || p, ',' order by r.rol, p)
             from unnest(array['anon', 'authenticated', 'service_role', 'bot_service', 'platform_admin',
                               'platform_admin_readonly', 'purge_job', 'scheduler_job', 'web_reservas',
                               'enviador']) as r(rol)
            cross join unnest(array['select', 'insert', 'update', 'delete', 'truncate', 'references', 'trigger']) as p
            where has_table_privilege(r.rol, 'public.claves_idempotencia_panel', p)
               or has_any_column_privilege(r.rol, 'public.claves_idempotencia_panel', 'select,insert,update')),
  null, 'ningún otro rol de la aplicación ni de la API tiene privilegios sobre la tabla');  -- 5
select is((select string_agg(r.rol, ',' order by r.rol)
             from unnest(array['anon', 'authenticated', 'service_role', 'bot_service', 'dashboard_service', 'platform_admin',
                               'purge_job', 'scheduler_job', 'web_reservas', 'enviador']) as r(rol)
            where has_function_privilege(r.rol, 'public.borrar_claves_idempotencia_panel_de_tenant_purgado()', 'execute')),
  null, 'ningún rol ejecuta por su cuenta la función del disparador de la purga');  -- 6

-- ---------------------------------------------------------------------------
-- 2 y 3. Altas con el rol del panel y valores en el borde
-- ---------------------------------------------------------------------------
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella)
     values ('00000000-0000-0000-0000-0000000107a1', '00000000-0000-0000-0000-000000107a01', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'pack', repeat('a', 64))$q$),
  'ok 1', 'el panel toma una clave');  -- 8
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella)
     values ('00000000-0000-0000-0000-0000000107a1', '00000000-0000-0000-0000-000000107a01', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'pack', repeat('a', 64))$q$),
  'err 23505', 'la misma clave del mismo usuario se rechaza');  -- 9
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella)
     values ('00000000-0000-0000-0000-0000000107a1', '00000000-0000-0000-0000-000000107a02', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'pack', repeat('a', 64))$q$),
  'ok 1', 'la misma clave de otro usuario del negocio no choca');  -- 10
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella)
     values ('00000000-0000-0000-0000-0000000107a1', '00000000-0000-0000-0000-000000107a01', 'AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA', 'pack', repeat('a', 64))$q$),
  'err 23514', 'una clave con mayúsculas se rechaza');  -- 11
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella)
     values ('00000000-0000-0000-0000-0000000107a1', '00000000-0000-0000-0000-000000107a01', 'no-es-un-uuid', 'pack', repeat('a', 64))$q$),
  'err 23514', 'una clave que no es un UUID se rechaza');  -- 12
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella)
     values ('00000000-0000-0000-0000-0000000107a1', '00000000-0000-0000-0000-000000107a01', 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', 'otra', repeat('a', 64))$q$),
  'err 23514', 'una operación desconocida se rechaza');  -- 13
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella)
     values ('00000000-0000-0000-0000-0000000107a1', '00000000-0000-0000-0000-000000107a01', 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', 'pack', repeat('a', 63))$q$),
  'err 23514', 'una huella de 63 caracteres se rechaza');  -- 14
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella)
     values ('00000000-0000-0000-0000-0000000107a1', '00000000-0000-0000-0000-000000107a01', 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', 'pack', repeat('A', 64))$q$),
  'err 23514', 'una huella con mayúsculas se rechaza');  -- 15
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella, estado_http, respuesta)
     values ('00000000-0000-0000-0000-0000000107a1', '00000000-0000-0000-0000-000000107a01', 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', 'pack', repeat('a', 64), 500, '{}'::jsonb)$q$),
  'err 23514', 'un estado fuera de 2xx se rechaza');  -- 17
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella, estado_http)
     values ('00000000-0000-0000-0000-0000000107a1', '00000000-0000-0000-0000-000000107a01', 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', 'pack', repeat('a', 64), 201)$q$),
  'err 23514', 'un estado sin respuesta se rechaza');  -- 18
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella, respuesta)
     values ('00000000-0000-0000-0000-0000000107a1', '00000000-0000-0000-0000-000000107a01', 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', 'pack', repeat('a', 64), '{}'::jsonb)$q$),
  'err 23514', 'una respuesta sin estado se rechaza');  -- 19

-- ---------------------------------------------------------------------------
-- 4. Completar, retomar y soltar
-- ---------------------------------------------------------------------------
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$update public.claves_idempotencia_panel set estado_http = 201, respuesta = '{"id": 1}'::jsonb
      where auth_user_id = '00000000-0000-0000-0000-000000107a01' and clave = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'$q$),
  'ok 1', 'el panel guarda la respuesta del alta');  -- 20
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$delete from public.claves_idempotencia_panel
      where auth_user_id = '00000000-0000-0000-0000-000000107a01' and clave = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa' and respuesta is null$q$),
  'ok 0', 'soltar una clave con respuesta guardada no borra nada');  -- 21
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$update public.claves_idempotencia_panel set created_at = now()
      where auth_user_id = '00000000-0000-0000-0000-000000107a02' and clave = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa' and respuesta is null$q$),
  'ok 1', 'el panel retoma un pedido en curso (renueva la fecha)');  -- 22
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$update public.claves_idempotencia_panel set huella = repeat('b', 64)
      where auth_user_id = '00000000-0000-0000-0000-000000107a02' and clave = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'$q$),
  'err 42501', 'el panel no puede cambiar la huella de una clave');  -- 23
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$delete from public.claves_idempotencia_panel
      where auth_user_id = '00000000-0000-0000-0000-000000107a02' and clave = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa' and respuesta is null$q$),
  'ok 1', 'soltar la clave de un alta fallida la borra');  -- 24
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella)
     values ('00000000-0000-0000-0000-0000000107a1', '00000000-0000-0000-0000-000000107a02', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'pack', repeat('a', 64))$q$),
  'ok 1', 'tras soltarla, el reintento la vuelve a tomar');  -- 25

-- ---------------------------------------------------------------------------
-- 5. Aislamiento entre negocios con roles reales
-- ---------------------------------------------------------------------------
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107b1',
  $q$insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella)
     values ('00000000-0000-0000-0000-0000000107b1', '00000000-0000-0000-0000-000000107b01', 'cccccccc-cccc-4ccc-8ccc-cccccccccccc', 'pack', repeat('a', 64))$q$),
  'ok 1', 'el otro negocio toma la suya');  -- 26
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  'select count(*) from public.claves_idempotencia_panel'),
  '2', 'con el contexto de A se ven solo las de A');  -- 27
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107b1',
  'select count(*) from public.claves_idempotencia_panel'),
  '1', 'con el contexto de B se ve solo la de B');  -- 28
select is(pg_temp.como('dashboard_service', '',
  'select count(*) from public.claves_idempotencia_panel'),
  '0', 'sin contexto de negocio no se ve nada');  -- 29
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$delete from public.claves_idempotencia_panel where tenant_id = '00000000-0000-0000-0000-0000000107b1'$q$),
  'ok 0', 'con el contexto de A no se pueden borrar las de B');  -- 30
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$update public.claves_idempotencia_panel set estado_http = 201, respuesta = '{}'::jsonb where tenant_id = '00000000-0000-0000-0000-0000000107b1'$q$),
  'ok 0', 'con el contexto de A no se puede completar la clave de B');  -- 31
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $q$insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella)
     values ('00000000-0000-0000-0000-0000000107b1', '00000000-0000-0000-0000-000000107b01', 'dddddddd-dddd-4ddd-8ddd-dddddddddddd', 'pack', repeat('a', 64))$q$),
  'err 42501', 'con el contexto de A no se puede tomar una clave para B');  -- 32
select is(pg_temp.como('dashboard_service', '',
  $q$insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella)
     values ('00000000-0000-0000-0000-0000000107a1', '00000000-0000-0000-0000-000000107a01', 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee', 'pack', repeat('a', 64))$q$),
  'err 42501', 'sin contexto de negocio no se puede tomar ninguna');  -- 33
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000107a1',
  'select count(*) from public.claves_idempotencia_panel'),
  'err 42501', 'el bot no lee la tabla');  -- 34
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000107a1',
  'select count(*) from public.claves_idempotencia_panel'),
  'err 42501', 'la web de reservas no lee la tabla');  -- 35
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-0000000107a1',
  'select count(*) from public.claves_idempotencia_panel'),
  'err 42501', 'el enviador no lee la tabla');  -- 36

-- ---------------------------------------------------------------------------
-- 6. Purga: al entrar el negocio C en purga se borran sus claves y no las de A
-- ---------------------------------------------------------------------------
select pg_temp.ctx('00000000-0000-0000-0000-0000000107c1');
insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella)
values ('00000000-0000-0000-0000-0000000107c1', '00000000-0000-0000-0000-000000107c01', 'ffffffff-ffff-4fff-8fff-ffffffffffff', 'cliente', repeat('c', 64));
select is((select count(*) from public.claves_idempotencia_panel where tenant_id = '00000000-0000-0000-0000-0000000107c1'), 1::bigint, 'C tiene una clave antes de la purga');  -- 37
select pg_temp.como('purge_job', '', 'select count(*)::text from public.purge_tenant_data(''00000000-0000-0000-0000-0000000107c1'')');
select pg_temp.ctx('00000000-0000-0000-0000-0000000107c1');
select is((select count(*) from public.claves_idempotencia_panel where tenant_id = '00000000-0000-0000-0000-0000000107c1'), 0::bigint,
  'la purga de C borró sus claves');  -- 38
select is((select status from public.tenants where id = '00000000-0000-0000-0000-0000000107c1'), 'purging',
  'C quedó en purga: fue ese cambio de estado el que disparó el borrado');  -- 39
select pg_temp.ctx('00000000-0000-0000-0000-0000000107a1');
select is((select count(*) from public.claves_idempotencia_panel where tenant_id = '00000000-0000-0000-0000-0000000107a1'), 2::bigint,
  'las de A siguen: la purga de C no las toca');  -- 40

-- ---------------------------------------------------------------------------
-- 7. Poda global: `podar_datos_web_vencidos()` (scheduler_job, sin contexto de negocio) borra las claves de más de 24 horas
-- ---------------------------------------------------------------------------
select pg_temp.ctx('00000000-0000-0000-0000-0000000107b1');
insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella, created_at)
values ('00000000-0000-0000-0000-0000000107b1', '00000000-0000-0000-0000-000000107b01', '99999999-9999-4999-8999-999999999999', 'pack', repeat('d', 64), now() - interval '30 hours');
select is(pg_temp.como('scheduler_job', '', 'select claves from public.podar_datos_web_vencidos()'), '1',
  'la poda global borra la clave vencida de B, sin contexto de negocio');  -- 39
select pg_temp.ctx('00000000-0000-0000-0000-0000000107b1');
select is((select count(*) from public.claves_idempotencia_panel where clave = '99999999-9999-4999-8999-999999999999'), 0::bigint,
  'la clave vencida de B ya no está');  -- 40
select pg_temp.ctx('00000000-0000-0000-0000-0000000107a1');
select is((select count(*) from public.claves_idempotencia_panel where tenant_id = '00000000-0000-0000-0000-0000000107a1'), 2::bigint,
  'la poda global no toca las vigentes de A');  -- 41

-- ---------------------------------------------------------------------------
-- 8. Anonimizar una ficha borra, por disparador, las claves de su negocio cuya respuesta la menciona
-- ---------------------------------------------------------------------------
select is((select string_agg(r.rol, ',' order by r.rol)
             from unnest(array['anon', 'authenticated', 'service_role', 'bot_service', 'dashboard_service', 'platform_admin',
                               'purge_job', 'scheduler_job', 'web_reservas', 'enviador']) as r(rol)
            where has_function_privilege(r.rol, 'public.borrar_claves_idempotencia_panel_de_ficha_anonimizada()', 'execute')),
  null, 'ningún rol ejecuta por su cuenta la función del disparador de la anonimización');  -- 42
insert into public.end_customers (id, tenant_id, name, phone, email) values
  ('00000000-0000-0000-0000-0000000107e1', '00000000-0000-0000-0000-0000000107a1', 'Ana Idem', '+5491100107001', 'ana@idem.test'),
  ('00000000-0000-0000-0000-0000000107e2', '00000000-0000-0000-0000-0000000107a1', 'Bea Idem', '+5491100107002', 'bea@idem.test');
select pg_temp.ctx('00000000-0000-0000-0000-0000000107a1');
insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella, estado_http, respuesta) values
  ('00000000-0000-0000-0000-0000000107a1', '00000000-0000-0000-0000-000000107a01', '11111111-1111-4111-8111-111111111111', 'cliente', repeat('1', 64), 201,
   '{"id": "00000000-0000-0000-0000-0000000107e1", "name": "Ana Idem", "phone": "+5491100107001"}'),
  ('00000000-0000-0000-0000-0000000107a1', '00000000-0000-0000-0000-000000107a02', '22222222-2222-4222-8222-222222222222', 'turno', repeat('2', 64), 201,
   '{"end_customer_id": "00000000-0000-0000-0000-0000000107e1", "customer_name": "Ana Idem"}'),
  ('00000000-0000-0000-0000-0000000107a1', '00000000-0000-0000-0000-000000107a01', '33333333-3333-4333-8333-333333333333', 'cliente', repeat('3', 64), 201,
   '{"id": "00000000-0000-0000-0000-0000000107e2", "name": "Bea Idem"}');
select pg_temp.ctx('00000000-0000-0000-0000-0000000107b1');
insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella, estado_http, respuesta) values
  ('00000000-0000-0000-0000-0000000107b1', '00000000-0000-0000-0000-000000107b01', '44444444-4444-4444-8444-444444444444', 'cliente', repeat('4', 64), 201,
   '{"id": "00000000-0000-0000-0000-0000000107e1"}');
select pg_temp.ctx('00000000-0000-0000-0000-0000000107a1');
select public.anonymize_end_customer_core('00000000-0000-0000-0000-0000000107e1', 'web', null);
select is((select count(*) from public.claves_idempotencia_panel
            where tenant_id = '00000000-0000-0000-0000-0000000107a1' and clave in ('11111111-1111-4111-8111-111111111111', '22222222-2222-4222-8222-222222222222')),
  0::bigint, 'anonimizar a Ana (actor web) borra las claves de su negocio que la mencionan, sean de quien sean');  -- 43
select is((select count(*) from public.claves_idempotencia_panel where clave = '33333333-3333-4333-8333-333333333333'), 1::bigint,
  'la clave que menciona a otra persona sigue');  -- 44
select is((select current_setting('app.current_tenant_id', true)), '00000000-0000-0000-0000-0000000107a1',
  'el disparador deja el contexto de negocio como estaba');  -- 46
select pg_temp.ctx('00000000-0000-0000-0000-0000000107b1');
select is((select count(*) from public.claves_idempotencia_panel where clave = '44444444-4444-4444-8444-444444444444'), 1::bigint,
  'una clave de otro negocio no se toca aunque mencione el mismo id');  -- 45

select * from finish();
rollback;
