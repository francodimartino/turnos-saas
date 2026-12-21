-- Poda global de los datos efímeros de la web: podar_datos_web_vencidos().
-- Con los roles reales: borra en todos los negocios, sin tráfico reciente, lo que superó su retención (una hora
-- desde la creación para codigos_web, reservas_web_ip y fallos_codigo_web; 24 horas para claves_reserva_web), conserva
-- lo de 59 minutos y lo que está justo en el borde, no toca lo vigente de ningún negocio, borra de a lotes, la ejecuta
-- solo scheduler_job y ningún rol de la web, el bot ni el panel puede ejecutarla. La carrera con otras conexiones
-- (filas tomadas por un pedido en curso) está en tests/integracion/test_poda_global_web.py (pgTAP corre en una sola
-- conexión).
begin;
select plan(48);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['web_reservas', 'bot_service', 'dashboard_service', 'enviador', 'scheduler_job',
                               'purge_job', 'platform_admin', 'platform_admin_readonly'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

-- Ejecuta p_sql como p_rol con el tenant p_ctx ('' = sin contexto). Un select de un valor devuelve ese valor como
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

-- La poda como p_rol, sin contexto de negocio: devuelve 'codigos|reservas_ip|fallos|claves' (filas borradas).
create function pg_temp.podar(p_rol text default 'scheduler_job') returns text
language sql as $$
  select pg_temp.como(p_rol, '', $q$select concat_ws('|', codigos, reservas_ip, fallos, claves)
                                       from public.podar_datos_web_vencidos()$q$);
$$;

insert into public.tenants (id, name, slug, status, deactivated_at) values
  ('00000000-0000-0000-0000-0000000087a1', 'A', 'poda-a', 'active', null),
  ('00000000-0000-0000-0000-0000000087b1', 'B', 'poda-b', 'active', null);
insert into public.end_customers (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000000087f1', '00000000-0000-0000-0000-0000000087a1', 'Ficha A'),
  ('00000000-0000-0000-0000-0000000087f2', '00000000-0000-0000-0000-0000000087b1', 'Ficha B');

-- Datos de prueba con fechas viejas: sin los triggers de poda por negocio (que borrarían lo viejo al insertar lo
-- siguiente) y con claves sin turno (la FK al turno es diferida y la prueba termina con rollback, nunca se verifica).
set local session_replication_role = replica;

-- codigos_web: la primera letra del email_hash identifica la fila.
insert into public.codigos_web (tenant_id, email_hash, codigo_hash, created_at, expira_at, ip_hash)
select t, repeat(e, 64), repeat('c', 64), now() - m, now() - m + interval '5 minutes', i
  from (values
    ('00000000-0000-0000-0000-0000000087a1'::uuid, '1', interval '61 minutes', null),
    ('00000000-0000-0000-0000-0000000087a1'::uuid, '2', interval '59 minutes', repeat('d', 64)),
    ('00000000-0000-0000-0000-0000000087a1'::uuid, '3', interval '3 hours', repeat('d', 64)),
    ('00000000-0000-0000-0000-0000000087b1'::uuid, '4', interval '61 minutes', repeat('d', 64)),
    ('00000000-0000-0000-0000-0000000087b1'::uuid, '5', interval '59 minutes', repeat('d', 64))
  ) v (t, e, m, i);

-- reservas_web_ip y fallos_codigo_web: la primera letra del ip_hash identifica la fila.
insert into public.reservas_web_ip (tenant_id, ip_hash, created_at)
select t, repeat(e, 64), now() - m
  from (values
    ('00000000-0000-0000-0000-0000000087a1'::uuid, '1', interval '61 minutes'),
    ('00000000-0000-0000-0000-0000000087a1'::uuid, '2', interval '60 minutes'),
    ('00000000-0000-0000-0000-0000000087a1'::uuid, '3', interval '59 minutes'),
    ('00000000-0000-0000-0000-0000000087b1'::uuid, '4', interval '2 hours'),
    ('00000000-0000-0000-0000-0000000087b1'::uuid, '5', interval '30 minutes')
  ) v (t, e, m);
insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash, created_at)
select t, repeat('e', 64), repeat(e, 64), now() - m
  from (values
    ('00000000-0000-0000-0000-0000000087a1'::uuid, '1', interval '90 minutes'),
    ('00000000-0000-0000-0000-0000000087a1'::uuid, '2', interval '10 minutes'),
    ('00000000-0000-0000-0000-0000000087b1'::uuid, '3', interval '61 minutes'),
    ('00000000-0000-0000-0000-0000000087b1'::uuid, '4', interval '59 minutes')
  ) v (t, e, m);

-- claves_reserva_web (24 horas): la clave identifica la fila.
insert into public.claves_reserva_web (tenant_id, end_customer_id, clave, booking_id, huella, created_at)
select t, f, c, gen_random_uuid(), repeat('a', 64), now() - m
  from (values
    ('00000000-0000-0000-0000-0000000087a1'::uuid, '00000000-0000-0000-0000-0000000087f1'::uuid, 'a-59min-1', interval '59 minutes'),
    ('00000000-0000-0000-0000-0000000087a1'::uuid, '00000000-0000-0000-0000-0000000087f1'::uuid, 'a-23h59-2', interval '23 hours 59 minutes'),
    ('00000000-0000-0000-0000-0000000087a1'::uuid, '00000000-0000-0000-0000-0000000087f1'::uuid, 'a-24h00-3', interval '24 hours'),
    ('00000000-0000-0000-0000-0000000087a1'::uuid, '00000000-0000-0000-0000-0000000087f1'::uuid, 'a-24h01-4', interval '24 hours 1 minute'),
    ('00000000-0000-0000-0000-0000000087a1'::uuid, '00000000-0000-0000-0000-0000000087f1'::uuid, 'a-25h00-5', interval '25 hours'),
    ('00000000-0000-0000-0000-0000000087b1'::uuid, '00000000-0000-0000-0000-0000000087f2'::uuid, 'b-25h00-6', interval '25 hours'),
    ('00000000-0000-0000-0000-0000000087b1'::uuid, '00000000-0000-0000-0000-0000000087f2'::uuid, 'b-61min-7', interval '61 minutes'),
    ('00000000-0000-0000-0000-0000000087b1'::uuid, '00000000-0000-0000-0000-0000000087f2'::uuid, 'b-30min-8', interval '30 minutes')
  ) v (t, f, c, m);

reset session_replication_role;

-- ---------------------------------------------------------------------------
-- La función: forma, dueño de los permisos y limpieza de la anterior
-- ---------------------------------------------------------------------------
select hasnt_function('public', 'podar_codigos_web_vencidos', 'la poda anterior (solo codigos_web) ya no existe');  -- 1
select has_function('public', 'podar_datos_web_vencidos', array[]::text[], 'existe la poda global de la web');  -- 2
select ok((select p.prosecdef
                  and exists (select 1 from unnest(p.proconfig) c where c in ('search_path=""', 'search_path='))
             from pg_proc p where p.oid = 'public.podar_datos_web_vencidos()'::regprocedure),
  'es SECURITY DEFINER con search_path vacío');  -- 3
select is((select array_agg(a.rol::text order by a.rol)
             from (select case x.grantee when 0 then 'PUBLIC' else x.grantee::regrole::text end as rol
                     from pg_proc p
                    cross join lateral aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) x
                    where p.oid = 'public.podar_datos_web_vencidos()'::regprocedure
                      and x.privilege_type = 'EXECUTE' and x.grantee <> p.proowner) a),
  array['scheduler_job'], 'solo scheduler_job tiene EXECUTE (nada para PUBLIC ni para los roles de Supabase)');  -- 4
select is((select count(*) from pg_proc where pronamespace = 'public'::regnamespace
            and proname in ('podar_codigos_web_vencidos', 'podar_datos_web_vencidos')), 1::bigint,
  'no queda ninguna función de poda huérfana');  -- 5
select ok(has_function_privilege('scheduler_job', 'public.podar_datos_web_vencidos()', 'EXECUTE'),
  'scheduler_job ejecuta la poda');  -- 6

-- ---------------------------------------------------------------------------
-- Prueba negativa por rol: ningún otro rol la ejecuta
-- ---------------------------------------------------------------------------
select is(pg_temp.podar('web_reservas'), 'err 42501', 'web_reservas no ejecuta la poda global');  -- 7
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000087a1',
  $$select count(*) from public.podar_datos_web_vencidos()$$), 'err 42501',
  'web_reservas con el contexto de un negocio tampoco');  -- 8
select is(pg_temp.podar('bot_service'), 'err 42501', 'bot_service no ejecuta la poda global');  -- 9
select is(pg_temp.podar('dashboard_service'), 'err 42501', 'dashboard_service no ejecuta la poda global');  -- 10
select is(pg_temp.podar('enviador'), 'err 42501', 'enviador no ejecuta la poda global');  -- 11
select is(pg_temp.podar('purge_job'), 'err 42501', 'purge_job no ejecuta la poda global');  -- 12
select is(pg_temp.podar('platform_admin'), 'err 42501', 'platform_admin no ejecuta la poda global');  -- 13
select is(pg_temp.podar('platform_admin_readonly'), 'err 42501',
  'platform_admin_readonly no ejecuta la poda global');  -- 14
select ok(not has_function_privilege('anon', 'public.podar_datos_web_vencidos()', 'EXECUTE')
          and not has_function_privilege('authenticated', 'public.podar_datos_web_vencidos()', 'EXECUTE')
          and not has_function_privilege('service_role', 'public.podar_datos_web_vencidos()', 'EXECUTE'),
  'anon, authenticated y service_role no la ejecutan');  -- 15
select is((select count(*) from public.codigos_web where tenant_id in
            ('00000000-0000-0000-0000-0000000087a1', '00000000-0000-0000-0000-0000000087b1')), 5::bigint,
  'los intentos rechazados no borraron nada');  -- 16

-- ---------------------------------------------------------------------------
-- La poda borra lo vencido de todos los negocios y conserva lo vigente
-- ---------------------------------------------------------------------------
select is(pg_temp.podar(), '3|2|2|3',
  'borra 3 códigos, 2 reservas por IP, 2 fallos y 3 claves, de los dos negocios a la vez');  -- 17
select is((select string_agg(left(email_hash, 1), '' order by email_hash) from public.codigos_web
            where tenant_id in ('00000000-0000-0000-0000-0000000087a1', '00000000-0000-0000-0000-0000000087b1')),
  '25', 'códigos: quedan los de 59 minutos (se borró el de 61 minutos con IP nula, el de 3 horas y el de 61 minutos del otro negocio)');  -- 18
select is((select string_agg(left(ip_hash, 1), '' order by ip_hash) from public.reservas_web_ip
            where tenant_id in ('00000000-0000-0000-0000-0000000087a1', '00000000-0000-0000-0000-0000000087b1')),
  '235', 'reservas por IP: quedan 59 minutos, exactamente una hora (no es de más de una hora) y 30 minutos');  -- 19
select is((select string_agg(left(ip_hash, 1), '' order by ip_hash) from public.fallos_codigo_web
            where tenant_id in ('00000000-0000-0000-0000-0000000087a1', '00000000-0000-0000-0000-0000000087b1')),
  '24', 'fallos: quedan 10 y 59 minutos (se borraron 90 y 61 minutos)');  -- 20
select is((select string_agg(clave, ',' order by clave) from public.claves_reserva_web
            where tenant_id in ('00000000-0000-0000-0000-0000000087a1', '00000000-0000-0000-0000-0000000087b1')),
  'a-23h59-2,a-24h00-3,a-59min-1,b-30min-8,b-61min-7',
  'claves: se conservan 24 horas (una de 61 minutos queda; 24 h 1 min y 25 h se borran)');  -- 21
select is((select count(*) from public.codigos_web
            where tenant_id = '00000000-0000-0000-0000-0000000087b1' and left(email_hash, 1) = '5'), 1::bigint,
  'lo vigente del negocio B sigue ahí después de podar el negocio A');  -- 22
select is(pg_temp.podar(), '0|0|0|0', 'una segunda poda no encuentra nada (idempotente)');  -- 23

-- ---------------------------------------------------------------------------
-- Retención: 59 y 61 minutos, y 23 h 59 min / 24 h 1 min, con la hora de la base
-- ---------------------------------------------------------------------------
set local session_replication_role = replica;
insert into public.codigos_web (tenant_id, email_hash, codigo_hash, created_at, expira_at) values
  ('00000000-0000-0000-0000-0000000087a1', repeat('6', 64), repeat('c', 64), now() - interval '59 minutes', now() - interval '54 minutes'),
  ('00000000-0000-0000-0000-0000000087a1', repeat('7', 64), repeat('c', 64), now() - interval '61 minutes', now() - interval '56 minutes');
insert into public.reservas_web_ip (tenant_id, ip_hash, created_at) values
  ('00000000-0000-0000-0000-0000000087a1', repeat('6', 64), now() - interval '59 minutes'),
  ('00000000-0000-0000-0000-0000000087a1', repeat('7', 64), now() - interval '61 minutes');
insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash, created_at) values
  ('00000000-0000-0000-0000-0000000087a1', repeat('e', 64), repeat('6', 64), now() - interval '59 minutes'),
  ('00000000-0000-0000-0000-0000000087a1', repeat('e', 64), repeat('7', 64), now() - interval '61 minutes');
insert into public.claves_reserva_web (tenant_id, end_customer_id, clave, booking_id, huella, created_at) values
  ('00000000-0000-0000-0000-0000000087a1', '00000000-0000-0000-0000-0000000087f1', 'ret-23h59-m', gen_random_uuid(), repeat('a', 64), now() - interval '23 hours 59 minutes'),
  ('00000000-0000-0000-0000-0000000087a1', '00000000-0000-0000-0000-0000000087f1', 'ret-24h01-m', gen_random_uuid(), repeat('a', 64), now() - interval '24 hours 1 minute');
reset session_replication_role;
select is(pg_temp.podar(), '1|1|1|1', 'a los 61 minutos se borra una de cada tabla de una hora y la clave de 24 h 1 min');  -- 24
select is((select count(*) from public.codigos_web where left(email_hash, 1) = '6')
        + (select count(*) from public.reservas_web_ip where left(ip_hash, 1) = '6')
        + (select count(*) from public.fallos_codigo_web where left(ip_hash, 1) = '6'), 3::bigint,
  'a los 59 minutos las tres tablas de una hora conservan su registro');  -- 25
select is((select count(*) from public.claves_reserva_web where clave = 'ret-23h59-m'), 1::bigint,
  'a las 23 h 59 min la clave se conserva');  -- 26
select is((select count(*) from public.claves_reserva_web where clave = 'ret-24h01-m'), 0::bigint,
  'a las 24 h 1 min la clave se borra');  -- 27

-- ---------------------------------------------------------------------------
-- Aislamiento entre negocios con el rol real de la web
-- ---------------------------------------------------------------------------
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000087a1',
  'select count(*) from public.fallos_codigo_web'), '2', 'el negocio A solo ve sus fallos (2: 10 y 59 minutos)');  -- 28
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000087b1',
  'select count(*) from public.fallos_codigo_web'), '1', 'el negocio B solo ve su fallo');  -- 29
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000087a1',
  $$select count(*) from public.fallos_codigo_web where tenant_id = '00000000-0000-0000-0000-0000000087b1'$$), '0',
  'con el contexto de A no se ve ningún fallo de B');  -- 30
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000087a1',
  'select count(*) from public.reservas_web_ip'), '3',
  'el negocio A solo ve sus reservas por IP (3)');  -- 31
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000087b1',
  'select count(*) from public.reservas_web_ip'), '1', 'el negocio B solo ve su reserva por IP');  -- 32
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000087a1',
  $$insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash)
    values ('00000000-0000-0000-0000-0000000087b1', repeat('f', 64), repeat('f', 64))$$), 'err 42501',
  'con el contexto de A no se puede escribir un fallo en B');  -- 33
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000087a1',
  'delete from public.fallos_codigo_web'), 'err 42501', 'la web no borra fallos (la poda es de la función)');  -- 34
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000087a1',
  $$update public.reservas_web_ip set created_at = now() where tenant_id = '00000000-0000-0000-0000-0000000087b1'$$),
  'err 42501', 'la web no modifica reservas por IP, ni las de B');  -- 35
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000087a1',
  'select count(*) from public.claves_reserva_web'), 'err 42501', 'la web no lee la tabla de claves');  -- 36
select is(pg_temp.como('scheduler_job', '00000000-0000-0000-0000-0000000087a1',
  'select count(*) from public.fallos_codigo_web'), 'err 42501', 'scheduler_job solo ejecuta la función: no lee las tablas');  -- 37
select is(pg_temp.como('scheduler_job', '00000000-0000-0000-0000-0000000087a1',
  'delete from public.claves_reserva_web'), 'err 42501', 'scheduler_job no borra de las tablas directamente');  -- 38
select is((select count(*) from public.fallos_codigo_web
            where tenant_id in ('00000000-0000-0000-0000-0000000087a1', '00000000-0000-0000-0000-0000000087b1')), 3::bigint,
  'después de todos los intentos de otro negocio, nada se perdió ni se agregó');  -- 39

-- ---------------------------------------------------------------------------
-- Volumen y duplicados: se borra de a lotes hasta terminar
-- ---------------------------------------------------------------------------
set local session_replication_role = replica;
insert into public.codigos_web (tenant_id, email_hash, codigo_hash, created_at, expira_at)
select '00000000-0000-0000-0000-0000000087a1', repeat('9', 64), repeat('9', 64),
       now() - interval '2 hours', now() - interval '2 hours' + interval '5 minutes'
  from generate_series(1, 2500);
insert into public.reservas_web_ip (tenant_id, ip_hash, created_at)
select '00000000-0000-0000-0000-0000000087b1', repeat('9', 64), now() - interval '2 hours'
  from generate_series(1, 1500);
insert into public.claves_reserva_web (tenant_id, end_customer_id, clave, booking_id, huella, created_at)
select '00000000-0000-0000-0000-0000000087b1', '00000000-0000-0000-0000-0000000087f2', 'lote-' || lpad(g::text, 6, '0'), gen_random_uuid(),
       repeat('a', 64), now() - interval '3 days'
  from generate_series(1, 1200) g;
reset session_replication_role;
select is(pg_temp.podar(), '2500|1500|0|1200',
  'con miles de filas idénticas vencidas las borra todas (varios lotes) y cuenta cada una');  -- 40
select is((select count(*) from public.codigos_web where email_hash = repeat('9', 64)), 0::bigint,
  'no queda ninguna de las filas duplicadas');  -- 41
select is(pg_temp.podar(), '0|0|0|0', 'después del volumen, otra poda no encuentra nada');  -- 42

-- ---------------------------------------------------------------------------
-- Sin tráfico: con contexto de negocio vacío, nulo o ajeno la poda funciona igual y no falla
-- ---------------------------------------------------------------------------
select is(pg_temp.como('scheduler_job', null, 'select concat_ws($$|$$, codigos, claves) from public.podar_datos_web_vencidos()'),
  '0|0', 'con contexto nulo la poda responde, nunca un error de base');  -- 43
select is(pg_temp.como('scheduler_job', 'no-es-un-uuid', 'select concat_ws($$|$$, codigos, claves) from public.podar_datos_web_vencidos()'),
  '0|0', 'un contexto de negocio inválido no la afecta: no depende de ningún negocio');  -- 44
select is((select count(*) from public.tenants where id in
            ('00000000-0000-0000-0000-0000000087a1', '00000000-0000-0000-0000-0000000087b1')), 2::bigint,
  'la poda no toca los negocios');  -- 45
select is((select count(*) from public.end_customers where id in
            ('00000000-0000-0000-0000-0000000087f1', '00000000-0000-0000-0000-0000000087f2')), 2::bigint,
  'la poda no toca las fichas');  -- 46

-- Una tabla sin nada que podar convive con otras que sí: solo se cuenta lo borrado de cada una.
set local session_replication_role = replica;
insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash, created_at)
  values ('00000000-0000-0000-0000-0000000087b1', repeat('e', 64), repeat('8', 64), now() - interval '2 hours');
reset session_replication_role;
select is(pg_temp.podar(), '0|0|1|0', 'solo se cuenta lo que se borró de cada tabla');  -- 47
select is((select count(*) from public.fallos_codigo_web where left(ip_hash, 1) = '8'), 0::bigint,
  'y esa fila ya no está');  -- 48

select * from finish();
rollback;
