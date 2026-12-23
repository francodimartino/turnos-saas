-- Solicitudes de cambio de email de los usuarios del panel (tabla solicitudes_cambio_email).
--
-- Qué prueba:
--   1. forma: RLS y FORCE, privilegios mínimos (solo dashboard_service; UPDATE solo de usada_at), claves y borrado en
--      cascada, y ninguna función auxiliar ejecutable por un rol;
--   2. valores en el borde: email (formato, mayúsculas, 254 y 255 caracteres, espacios, caracteres de control, nulo),
--      hash del token (largo, mayúsculas, duplicado) y vencimiento (igual a la creación, 48 horas, 48 horas y un segundo);
--   3. una sola solicitud sin usar por usuario: la segunda se rechaza, una usada o una vencida no bloquean;
--   4. una solicitud usada o vencida no se reutiliza, y marcar el uso dos veces afecta una sola fila;
--   5. aislamiento entre dos negocios con roles reales, y sin contexto de negocio no se ve ni se escribe nada;
--   6. retención: la poda global borra las vencidas hace más de 24 horas de todos los negocios y respeta el borde;
--   7. purga: al entrar un negocio en purga se borran sus solicitudes y no las de otro.
-- La concurrencia real (dos conexiones a la vez) está en tests/integracion/test_solicitudes_cambio_email.py.
begin;
select plan(61);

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

-- Contexto de negocio del dueño (para cargar y mirar datos: con FORCE el dueño también pasa por la policy)
create function pg_temp.ctx(p_tenant text) returns void
language sql as $$ select set_config('app.current_tenant_id', coalesce(p_tenant, ''), true) $$;

-- ---------------------------------------------------------------------------
-- Datos: A y B activos; C inactivo con el período vencido (para la purga)
-- ---------------------------------------------------------------------------
insert into public.tenants (id, name, slug, status, deactivated_at) values
  ('00000000-0000-0000-0000-0000000103a1', 'A', 'solcambio-a', 'active', null),
  ('00000000-0000-0000-0000-0000000103b1', 'B', 'solcambio-b', 'active', null),
  ('00000000-0000-0000-0000-0000000103c1', 'C', 'solcambio-c', 'inactive', now() - interval '100 days');
insert into public.tenant_users (id, tenant_id, is_owner, is_active) values
  ('00000000-0000-0000-0000-000000103a01', '00000000-0000-0000-0000-0000000103a1', true, true),
  ('00000000-0000-0000-0000-000000103a02', '00000000-0000-0000-0000-0000000103a1', false, true),
  ('00000000-0000-0000-0000-000000103a03', '00000000-0000-0000-0000-0000000103a1', false, true),
  ('00000000-0000-0000-0000-000000103a04', '00000000-0000-0000-0000-0000000103a1', false, true),
  ('00000000-0000-0000-0000-000000103a05', '00000000-0000-0000-0000-0000000103a1', false, true),
  ('00000000-0000-0000-0000-000000103a06', '00000000-0000-0000-0000-0000000103a1', false, true),
  ('00000000-0000-0000-0000-000000103a07', '00000000-0000-0000-0000-0000000103a1', false, true),
  ('00000000-0000-0000-0000-000000103a08', '00000000-0000-0000-0000-0000000103a1', false, true),
  ('00000000-0000-0000-0000-000000103a09', '00000000-0000-0000-0000-0000000103a1', false, true),
  ('00000000-0000-0000-0000-000000103b01', '00000000-0000-0000-0000-0000000103b1', true, true),
  ('00000000-0000-0000-0000-000000103b02', '00000000-0000-0000-0000-0000000103b1', false, true),
  ('00000000-0000-0000-0000-000000103c01', '00000000-0000-0000-0000-0000000103c1', false, true);

-- ---------------------------------------------------------------------------
-- 1. Forma, privilegios y funciones auxiliares
-- ---------------------------------------------------------------------------
select has_table('public', 'solicitudes_cambio_email', 'existe la tabla');  -- 1
select is((select c.relrowsecurity and c.relforcerowsecurity from pg_class c
            where c.oid = 'public.solicitudes_cambio_email'::regclass),
  true, 'tiene RLS y FORCE');  -- 2
select is((select string_agg(p, ',' order by p)
             from unnest(array['select', 'insert', 'update', 'delete', 'truncate', 'references', 'trigger']) p
            where has_table_privilege('dashboard_service', 'public.solicitudes_cambio_email', p)),
  'delete,insert,select', 'dashboard_service tiene SELECT, INSERT y DELETE de tabla (y no UPDATE de tabla)');  -- 3
select is((select string_agg(a.attname::text, ',' order by a.attname)
             from pg_attribute a
            where a.attrelid = 'public.solicitudes_cambio_email'::regclass and a.attnum > 0 and not a.attisdropped
              and has_column_privilege('dashboard_service', a.attrelid, a.attnum, 'UPDATE')),
  'usada_at', 'dashboard_service solo actualiza usada_at');  -- 4
select is((select string_agg(r.rol || ':' || p, ',' order by r.rol, p)
             from unnest(array['anon', 'authenticated', 'service_role', 'bot_service', 'platform_admin',
                               'platform_admin_readonly', 'purge_job', 'scheduler_job', 'web_reservas',
                               'enviador']) as r(rol)
            cross join unnest(array['select', 'insert', 'update', 'delete', 'truncate', 'references', 'trigger']) as p
            where has_table_privilege(r.rol, 'public.solicitudes_cambio_email', p)
               or has_any_column_privilege(r.rol, 'public.solicitudes_cambio_email', 'select,insert,update')),
  null, 'ningún otro rol de la aplicación ni de la API tiene privilegios sobre la tabla');  -- 5
select is((select string_agg(r.rol || ':' || f.fn, ',' order by r.rol, f.fn)
             from unnest(array['anon', 'authenticated', 'service_role', 'bot_service', 'dashboard_service', 'platform_admin',
                               'purge_job', 'scheduler_job', 'web_reservas', 'enviador']) as r(rol)
            cross join unnest(array['public.solicitudes_cambio_email_limpiar_vencidas()',
                                    'public.solicitudes_cambio_email_validar_uso()',
                                    'public.borrar_solicitudes_cambio_email_de_tenant_purgado()']) as f(fn)
            where has_function_privilege(r.rol, f.fn, 'execute')),
  null, 'ningún rol ejecuta por su cuenta las funciones de los disparadores');  -- 6
select is((select confdeltype::text from pg_constraint
            where conname = 'solicitudes_cambio_email_usuario_fkey'), 'c',
  'borrar al usuario borra sus solicitudes (cascada)');  -- 7
select is((select count(*) from pg_indexes
            where tablename = 'solicitudes_cambio_email'
              and indexname in ('solicitudes_cambio_email_una_vigente_uidx', 'solicitudes_cambio_email_token_hash_uidx',
                                'solicitudes_cambio_email_usuario_idx', 'solicitudes_cambio_email_expira_idx')),
  4::bigint, 'están los índices por usuario, por vencimiento, por hash y el único parcial');  -- 8
select ok((select i.indisunique and pg_get_expr(i.indpred, i.indrelid) ilike '%usada_at is null%'
             from pg_index i where i.indexrelid = 'public.solicitudes_cambio_email_una_vigente_uidx'::regclass),
  'el único por usuario es parcial: solo cuenta las que no se usaron');  -- 9

-- ---------------------------------------------------------------------------
-- 2. Alta con el rol del panel y valores en el borde (usuarios a01..a09 de A)
-- ---------------------------------------------------------------------------
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a01', 'nuevo@a.test',
             repeat('a', 64), now() + interval '1 hour')$q$),
  'ok 1', 'el panel crea una solicitud');  -- 10
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a01', 'otro@a.test',
             repeat('b', 64), now() + interval '1 hour')$q$),
  'err 23505', 'una segunda solicitud vigente del mismo usuario se rechaza');  -- 11
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a02', 'dos@a.test',
             repeat('a', 64), now() + interval '1 hour')$q$),
  'err 23505', 'dos solicitudes no pueden compartir el hash del token');  -- 12
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a02', 'dos@a.test',
             repeat('c', 64), now() + interval '1 hour')$q$),
  'ok 1', 'otro usuario del mismo negocio puede tener la suya');  -- 13

-- inválidas: cada una con su usuario libre (a03), nunca llegan a insertarse
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1', format(
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a03', %L, repeat('d', 64),
             now() + interval '1 hour')$q$, 'Mayus@a.test')),
  'err 23514', 'un email con mayúsculas se rechaza');  -- 14
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1', format(
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a03', %L, repeat('d', 64),
             now() + interval '1 hour')$q$, '')),
  'err 23514', 'un email vacío se rechaza');  -- 15
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1', format(
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a03', %L, repeat('d', 64),
             now() + interval '1 hour')$q$, 'sin-dominio@a')),
  'err 23514', 'un email sin dominio con punto se rechaza');  -- 16
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1', format(
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a03', %L, repeat('d', 64),
             now() + interval '1 hour')$q$, 'con espacio@a.test')),
  'err 23514', 'un email con espacio se rechaza');  -- 17
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1', format(
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a03', %L, repeat('d', 64),
             now() + interval '1 hour')$q$, 'tab' || chr(9) || 'x@a.test')),
  'err 23514', 'un email con carácter de control se rechaza');  -- 18
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1', format(
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a03', %L, repeat('d', 64),
             now() + interval '1 hour')$q$, repeat('a', 248) || '@x.test')),
  'err 23514', 'un email de 255 caracteres se rechaza');  -- 19
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a03', null, repeat('d', 64),
             now() + interval '1 hour')$q$),
  'err 23502', 'un email nulo se rechaza');  -- 20
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a03', 'x@a.test', repeat('D', 64),
             now() + interval '1 hour')$q$),
  'err 23514', 'un hash con mayúsculas se rechaza');  -- 21
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a03', 'x@a.test', repeat('d', 63),
             now() + interval '1 hour')$q$),
  'err 23514', 'un hash de 63 caracteres se rechaza');  -- 22
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a03', 'x@a.test', null,
             now() + interval '1 hour')$q$),
  'err 23502', 'un hash nulo se rechaza');  -- 23
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a03', 'x@a.test', repeat('d', 64),
             now())$q$),
  'err 23514', 'un vencimiento igual a la creación se rechaza');  -- 24
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a03', 'x@a.test', repeat('d', 64),
             now() + interval '48 hours 1 second')$q$),
  'err 23514', 'un vencimiento de 48 horas y un segundo se rechaza');  -- 25
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103b01', 'x@a.test', repeat('d', 64),
             now() + interval '1 hour')$q$),
  'err 23503', 'un usuario de otro negocio no puede tener solicitud en este');  -- 26

-- válidas en el borde: email de 254 caracteres (a03) y vencimiento de 48 horas (a04)
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1', format(
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a03', %L, repeat('e', 64),
             now() + interval '1 hour')$q$, repeat('a', 247) || '@x.test')),
  'ok 1', 'un email de 254 caracteres se acepta');  -- 27
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a04', 'borde@a.test', repeat('f', 64),
             now() + interval '48 hours')$q$),
  'ok 1', 'un vencimiento de exactamente 48 horas se acepta');  -- 28

-- ---------------------------------------------------------------------------
-- 3 y 4. Uso, vencimiento y reemplazo
-- ---------------------------------------------------------------------------
-- La solicitud de a01 se marca como usada: la marca atómica afecta una fila la primera vez y ninguna la segunda
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$update public.solicitudes_cambio_email set usada_at = now()
      where token_hash = repeat('a', 64) and usada_at is null$q$),
  'ok 1', 'marcar el uso afecta una fila');  -- 29
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$update public.solicitudes_cambio_email set usada_at = now()
      where token_hash = repeat('a', 64) and usada_at is null$q$),
  'ok 0', 'marcarla otra vez, con la condición de no usada, no afecta ninguna fila');  -- 30
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$update public.solicitudes_cambio_email set usada_at = now() where token_hash = repeat('a', 64)$q$),
  'err 23514', 'una solicitud ya usada no se puede volver a usar');  -- 31
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a01', 'nuevo2@a.test',
             repeat('9', 64), now() + interval '1 hour')$q$),
  'ok 1', 'con la anterior usada, el usuario puede pedir una nueva');  -- 32

-- Una vencida sin usar (a05, cargada con fechas del pasado) no se puede usar ni bloquea a la nueva
select pg_temp.ctx('00000000-0000-0000-0000-0000000103a1');
insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, created_at, expira_at)
values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a05', 'vieja@a.test', repeat('1', 64),
        now() - interval '3 days', now() - interval '2 days');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$update public.solicitudes_cambio_email set usada_at = now() where token_hash = repeat('1', 64)$q$),
  'err 23514', 'una solicitud vencida no se puede usar');  -- 33
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a05', 'nueva@a.test',
             repeat('2', 64), now() + interval '1 hour')$q$),
  'ok 1', 'una vencida sin usar no bloquea la solicitud nueva');  -- 34
select pg_temp.ctx('00000000-0000-0000-0000-0000000103a1');
select is((select count(*) from public.solicitudes_cambio_email where tenant_user_id = '00000000-0000-0000-0000-000000103a05'),
  1::bigint, 'y la vencida se borró al insertar la nueva');  -- 35

-- Lo único que cambia es la marca de uso (el dueño, con el contexto del negocio, también lo ve)
select throws_ok(
  $$update public.solicitudes_cambio_email set expira_at = expira_at + interval '1 hour'
     where token_hash = repeat('c', 64)$$,
  '23514', 'solicitud_cambio_email_inmutable', 'no se puede extender el vencimiento');  -- 36
select throws_ok(
  $$update public.solicitudes_cambio_email set email_nuevo = 'otro@a.test' where token_hash = repeat('c', 64)$$,
  '23514', 'solicitud_cambio_email_inmutable', 'no se puede cambiar el email nuevo');  -- 37
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$update public.solicitudes_cambio_email set email_nuevo = 'otro@a.test' where token_hash = repeat('c', 64)$q$),
  'err 42501', 'el panel no tiene permiso para cambiar el email de una solicitud');  -- 38
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$delete from public.solicitudes_cambio_email where token_hash = repeat('f', 64)$q$),
  'ok 1', 'el panel puede borrar una solicitud (para reemplazarla)');  -- 39
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a04', 'reemplazo@a.test',
             repeat('3', 64), now() + interval '1 hour')$q$),
  'ok 1', 'tras borrar la vigente, se crea la de reemplazo');  -- 40

-- ---------------------------------------------------------------------------
-- 5. Aislamiento entre negocios con roles reales
-- ---------------------------------------------------------------------------
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103b1',
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103b1', '00000000-0000-0000-0000-000000103b01', 'b@b.test',
             repeat('4', 64), now() + interval '1 hour')$q$),
  'ok 1', 'el otro negocio crea la suya');  -- 41
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  'select count(*) from public.solicitudes_cambio_email'), '6',
  'con el contexto de A se ven solo las de A');  -- 42
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103b1',
  'select count(*) from public.solicitudes_cambio_email'), '1', 'con el contexto de B se ve solo la de B');  -- 43
select is(pg_temp.como('dashboard_service', '',
  'select count(*) from public.solicitudes_cambio_email'), '0', 'sin contexto de negocio no se ve nada');  -- 44
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$select count(*) from public.solicitudes_cambio_email where tenant_id = '00000000-0000-0000-0000-0000000103b1'$q$),
  '0', 'con el contexto de A, pedir las de B no devuelve nada');  -- 45
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$update public.solicitudes_cambio_email set usada_at = now() where token_hash = repeat('4', 64)$q$),
  'ok 0', 'con el contexto de A no se puede marcar como usada la solicitud de B');  -- 46
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$delete from public.solicitudes_cambio_email where token_hash = repeat('4', 64)$q$),
  'ok 0', 'con el contexto de A no se puede borrar la solicitud de B');  -- 47
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000103a1',
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103b1', '00000000-0000-0000-0000-000000103b02', 'c@b.test',
             repeat('5', 64), now() + interval '1 hour')$q$),
  'err 42501', 'con el contexto de A no se puede crear una solicitud para B');  -- 48
select is(pg_temp.como('dashboard_service', '',
  $q$insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
     values ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a06', 'd@a.test',
             repeat('6', 64), now() + interval '1 hour')$q$),
  'err 42501', 'sin contexto de negocio no se puede crear ninguna');  -- 49
select pg_temp.ctx('00000000-0000-0000-0000-0000000103b1');
select is((select count(*) from public.solicitudes_cambio_email where token_hash = repeat('4', 64) and usada_at is null),
  1::bigint, 'la solicitud de B sigue intacta');  -- 50
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000103a1',
  'select count(*) from public.solicitudes_cambio_email'), 'err 42501', 'el bot no lee la tabla');  -- 51
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000103a1',
  'select count(*) from public.solicitudes_cambio_email'), 'err 42501', 'la web de reservas no lee la tabla');  -- 52
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-0000000103a1',
  'select count(*) from public.solicitudes_cambio_email'), 'err 42501', 'el enviador no lee la tabla');  -- 53

-- ---------------------------------------------------------------------------
-- 6. Retención: la poda global (a07..a09 y b02 con vencimientos en el borde)
-- ---------------------------------------------------------------------------
select pg_temp.ctx('00000000-0000-0000-0000-0000000103a1');
insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, created_at, expira_at) values
  ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a07', 'p1@a.test', repeat('7', 64),
   now() - interval '70 hours', now() - interval '25 hours'),
  ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a08', 'p2@a.test', repeat('8', 64),
   now() - interval '70 hours', now() - interval '24 hours'),
  ('00000000-0000-0000-0000-0000000103a1', '00000000-0000-0000-0000-000000103a09', 'p3@a.test', repeat('0', 64),
   now() - interval '70 hours', now() - interval '23 hours');
select pg_temp.ctx('00000000-0000-0000-0000-0000000103b1');
insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, created_at, expira_at) values
  ('00000000-0000-0000-0000-0000000103b1', '00000000-0000-0000-0000-000000103b02', 'p4@b.test', repeat('a', 63) || 'b',
   now() - interval '70 hours', now() - interval '30 hours');
select is(pg_temp.como('scheduler_job', '',
  'select cambios_email from public.podar_datos_web_vencidos()'), '2',
  'la poda borra las vencidas hace más de 24 horas de todos los negocios');  -- 54
select pg_temp.ctx('00000000-0000-0000-0000-0000000103a1');
select is((select string_agg(email_nuevo, ',' order by email_nuevo) from public.solicitudes_cambio_email
            where email_nuevo in ('p1@a.test', 'p2@a.test', 'p3@a.test')),
  'p2@a.test,p3@a.test', 'queda la de exactamente 24 horas y la de 23 horas; la de 25 horas se borró');  -- 55
select is(pg_temp.como('scheduler_job', '',
  'select cambios_email from public.podar_datos_web_vencidos()'), '0', 'una segunda poda no encuentra nada');  -- 56
select is(pg_temp.como('scheduler_job', 'no-es-un-uuid',
  'select cambios_email from public.podar_datos_web_vencidos()'), '0',
  'un contexto de negocio inválido no hace fallar la poda');  -- 57

-- ---------------------------------------------------------------------------
-- 7. Purga: al entrar el negocio C en purga se borran sus solicitudes y no las de A
-- ---------------------------------------------------------------------------
select pg_temp.ctx('00000000-0000-0000-0000-0000000103c1');
insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
values ('00000000-0000-0000-0000-0000000103c1', '00000000-0000-0000-0000-000000103c01', 'c@c.test', repeat('c', 63) || 'd',
        now() + interval '1 hour');
select is((select count(*) from public.solicitudes_cambio_email where tenant_id = '00000000-0000-0000-0000-0000000103c1'), 1::bigint, 'C tiene una solicitud antes de la purga');  -- 58
select pg_temp.como('purge_job', '', 'select count(*)::text from public.purge_tenant_data(''00000000-0000-0000-0000-0000000103c1'')');
select pg_temp.ctx('00000000-0000-0000-0000-0000000103c1');
select is((select count(*) from public.solicitudes_cambio_email where tenant_id = '00000000-0000-0000-0000-0000000103c1'), 0::bigint,
  'la purga de C borró sus solicitudes');  -- 59
select is((select status from public.tenants where id = '00000000-0000-0000-0000-0000000103c1'), 'purging',
  'C quedó en purga: fue ese cambio de estado el que disparó el borrado');  -- 60
select pg_temp.ctx('00000000-0000-0000-0000-0000000103a1');
select is((select count(*) from public.solicitudes_cambio_email where tenant_id = '00000000-0000-0000-0000-0000000103a1'), 8::bigint,
  'las de A siguen: la purga de C no las toca');  -- 61

select * from finish();
rollback;
