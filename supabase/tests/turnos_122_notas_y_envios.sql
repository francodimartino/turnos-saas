-- Notas internas de la ficha (end_customers.notas) y registro de envíos manuales (envios_manuales): grants por columna y
-- rol, aislamiento entre negocios (también con FK cruzada), referencias, unir, anonimizar, borrado reaplicado, purga y
-- poda a los 12 meses.
begin;
select plan(68);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['web_reservas', 'dashboard_service', 'bot_service', 'enviador', 'scheduler_job',
                               'purge_job', 'platform_admin', 'platform_admin_readonly'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

-- Ids: ...122<tipo><n>. Negocio A = a01, B = a02.
create function pg_temp.id(p text) returns uuid language sql immutable as $$
  select ('00000000-0000-0000-0000-000000122' || lpad(p, 3, '0'))::uuid
$$;
create function pg_temp.a() returns text language sql immutable as $$ select pg_temp.id('a01')::text $$;
create function pg_temp.b() returns text language sql immutable as $$ select pg_temp.id('a02')::text $$;

-- Ejecuta p_sql como p_rol (null = dueño) con el negocio p_ctx ('' = sin contexto) y la cuenta del personal de ese
-- negocio como actor. Un select de un valor devuelve ese valor como texto ('<null>' si es nulo); cualquier otra
-- sentencia devuelve 'ok <filas>'; un error, 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_ctx text, p_sql text, p_actor text default null) returns text
language plpgsql as $$
declare
  v text;
  v_filas bigint;
begin
  perform set_config('app.current_tenant_id', coalesce(p_ctx, ''), true);
  perform set_config('app.current_actor_id', coalesce(p_actor,
    (case when p_ctx = pg_temp.b() then pg_temp.id('b92') else pg_temp.id('a91') end)::text), true);
  if p_rol is not null then
    execute format('set role %I', p_rol);
  end if;
  begin
    if lower(left(ltrim(p_sql), 6)) = 'select' then
      execute p_sql into v;
      v := coalesce(v, '<null>');
    else
      execute p_sql;
      get diagnostics v_filas = row_count;
      v := 'ok ' || v_filas;
    end if;
  exception when others then
    v := 'err ' || sqlstate;
  end;
  reset role;
  perform set_config('app.current_tenant_id', '', true);
  return v;
end
$$;

-- Paso previo de un caso: no es un assert (lo que devolviera se leería como un resultado más), y falla si da error.
create function pg_temp.preparar(p_rol text, p_ctx text, p_sql text) returns void language plpgsql as $$
declare
  v text := pg_temp.como(p_rol, p_ctx, p_sql);
begin
  if v like 'err %' then
    raise exception 'paso previo: % en %', v, p_sql;
  end if;
end
$$;

-- las 15:00 de dentro de p_dias, en la zona de los negocios
create function pg_temp.inicio(p_dias int) returns timestamptz language sql stable as $$
  select ((now() at time zone 'America/Argentina/Buenos_Aires')::date + p_dias + time '15:00')
         at time zone 'America/Argentina/Buenos_Aires'
$$;
create function pg_temp.turno(p_id text, p_ficha text, p_dias int) returns void language sql as $$
  insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status)
  select pg_temp.id(p_id), ec.tenant_id, ec.id,
         pg_temp.id(case when ec.tenant_id = pg_temp.id('a01') then 'c01' else 'c02' end),
         pg_temp.id(case when ec.tenant_id = pg_temp.id('a01') then 'b01' else 'b02' end),
         tstzrange(pg_temp.inicio(p_dias), pg_temp.inicio(p_dias) + interval '30 minutes'), 'confirmed'
    from public.end_customers ec where ec.id = pg_temp.id(p_ficha)
$$;
-- sentencia del panel que registra un envío
create function pg_temp.enviar(p_ficha text, p_tipo text, p_turno text default null, p_aviso text default null)
returns text language sql stable as $$
  select format('insert into public.envios_manuales (tenant_id, end_customer_id, tipo, booking_id, aviso_hueco_id) '
                'values (%L, %L, %L, %L, %L)', pg_temp.a(), pg_temp.id(p_ficha), p_tipo,
                case when p_turno is not null then pg_temp.id(p_turno) end,
                case when p_aviso is not null then pg_temp.id(p_aviso) end)
$$;
create function pg_temp.anotar(p_ficha text, p_notas text) returns text language sql stable as $$
  select format('update public.end_customers set notas = %L where id = %L', p_notas, pg_temp.id(p_ficha))
$$;
create function pg_temp.notas(p_ficha text) returns text language sql stable as $$
  select notas from public.end_customers where id = pg_temp.id(p_ficha)
$$;
create function pg_temp.envios(p_ficha text) returns int language sql stable as $$
  select count(*)::int from public.envios_manuales where end_customer_id = pg_temp.id(p_ficha)
$$;

insert into public.tenants (id, name, slug) values
  (pg_temp.id('a01'), 'A', 'notas-a'),
  (pg_temp.id('a02'), 'B', 'notas-b');
insert into auth.users (id, email) values
  (pg_temp.id('a91'), 'duena-122@ejemplo.com'),
  (pg_temp.id('b92'), 'duenio-122@ejemplo.com');
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, aceptada_at) values
  (pg_temp.id('e01'), pg_temp.id('a01'), pg_temp.id('a91'), true, now()),
  (pg_temp.id('e02'), pg_temp.id('a02'), pg_temp.id('b92'), true, now());
insert into public.professionals (id, tenant_id, name) values
  (pg_temp.id('b01'), pg_temp.id('a01'), 'Pro A'),
  (pg_temp.id('b02'), pg_temp.id('a02'), 'Pro B');
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  (pg_temp.id('c01'), pg_temp.id('a01'), 'Corte A', 30, 100),
  (pg_temp.id('c02'), pg_temp.id('a02'), 'Corte B', 30, 100);
insert into public.end_customers (id, tenant_id, name) values
  (pg_temp.id('f01'), pg_temp.id('a01'), 'Ana'),
  (pg_temp.id('f02'), pg_temp.id('a02'), 'Beto'),
  (pg_temp.id('f03'), pg_temp.id('a01'), 'Caro'),
  (pg_temp.id('f04'), pg_temp.id('a01'), 'Dani'),
  (pg_temp.id('f05'), pg_temp.id('a01'), 'Eli'),
  (pg_temp.id('f06'), pg_temp.id('a01'), 'Fer');
select pg_temp.turno('d01', 'f01', 10);
select pg_temp.turno('d02', 'f02', 10);
select pg_temp.turno('d04', 'f04', 14);
insert into public.lista_espera (id, tenant_id, end_customer_id, service_id, dia, franja) values
  (pg_temp.id('901'), pg_temp.id('a01'), pg_temp.id('f01'), pg_temp.id('c01'),
   (now() at time zone 'America/Argentina/Buenos_Aires')::date + 5, 'manana');
insert into public.avisos_hueco (id, lista_espera_id, professional_id, time_range, token_hash, vence_at) values
  (pg_temp.id('801'), pg_temp.id('901'), pg_temp.id('b01'),
   tstzrange(pg_temp.inicio(5), pg_temp.inicio(5) + interval '30 minutes'), repeat('1', 64), pg_temp.inicio(5));

-- ---------------------------------------------------------------------------
-- 1. Catálogo y privilegios
-- ---------------------------------------------------------------------------
select ok((select relrowsecurity and relforcerowsecurity from pg_class
            where oid = 'public.envios_manuales'::regclass), 'envios_manuales tiene RLS con FORCE');  -- 1
select is_empty(
  $$select r, p from unnest(array['web_reservas', 'bot_service', 'enviador', 'scheduler_job', 'purge_job',
                                  'anon', 'authenticated', 'service_role']) r
     cross join unnest(array['SELECT', 'INSERT', 'UPDATE']) p
     where has_column_privilege(r, 'public.end_customers', 'notas', p)$$,
  'web, bot, enviador, jobs y roles de Supabase no leen ni escriben notas');  -- 2
select is_empty(
  $$select r, p from unnest(array['web_reservas', 'bot_service', 'enviador', 'scheduler_job', 'purge_job',
                                  'platform_admin', 'anon', 'authenticated', 'service_role']) r
     cross join unnest(array['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE']) p
     where has_table_privilege(r, 'public.envios_manuales', p)
        or (p in ('SELECT', 'INSERT', 'UPDATE') and has_any_column_privilege(r, 'public.envios_manuales', p))$$,
  'nadie más que el panel y el soporte tiene privilegios sobre los envíos');  -- 3
select is_empty(
  $$select r, p from unnest(array['dashboard_service', 'platform_admin_readonly']) r
     cross join unnest(array['UPDATE', 'DELETE', 'TRUNCATE']) p
     where has_table_privilege(r, 'public.envios_manuales', p)
        or (p = 'UPDATE' and has_any_column_privilege(r, 'public.envios_manuales', p))$$,
  'nadie corrige ni borra envíos');  -- 4
select is(
  (select string_agg(a.attname::text, ',' order by a.attname::text) from pg_attribute a
    where a.attrelid = 'public.envios_manuales'::regclass and a.attnum > 0 and not a.attisdropped
      and has_column_privilege('dashboard_service', a.attrelid, a.attnum, 'INSERT')),
  'aviso_hueco_id,booking_id,end_customer_id,tenant_id,tipo',
  'el panel no escribe quién confirmó ni cuándo');  -- 5
select ok(not has_table_privilege('platform_admin_readonly', 'public.envios_manuales', 'INSERT')
          and not has_any_column_privilege('platform_admin_readonly', 'public.envios_manuales', 'INSERT')
          and not has_column_privilege('platform_admin_readonly', 'public.end_customers', 'notas', 'UPDATE'),
  'el soporte solo lee');  -- 6
select is(
  (select string_agg(column_name::text, ',' order by column_name::text) from information_schema.columns
    where table_schema = 'public' and table_name = 'envios_manuales'),
  'aviso_hueco_id,booking_id,confirmado_at,confirmado_por,end_customer_id,id,tenant_id,tipo',
  'no guarda el texto del mensaje ni el teléfono');  -- 7

-- ---------------------------------------------------------------------------
-- 2. Notas
-- ---------------------------------------------------------------------------
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.anotar('f01', repeat('ñ', 1000))), 'ok 1',
  'el panel escribe hasta 1000 caracteres');  -- 8
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.anotar('f01', repeat('a', 1001))), 'err 23514',
  'la base rechaza 1001');  -- 9
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.anotar('f01', 'Alergia al amoníaco')), 'ok 1',
  'el panel las reemplaza');  -- 10
select is(pg_temp.como('dashboard_service', pg_temp.a(), format(
  'select notas from public.end_customers where id = %L', pg_temp.id('f01'))), 'Alergia al amoníaco',
  'y las lee');  -- 11
select is(pg_temp.como('platform_admin_readonly', pg_temp.a(), format(
  'select notas from public.end_customers where id = %L', pg_temp.id('f01'))), 'Alergia al amoníaco',
  'el soporte las lee');  -- 12
select is(pg_temp.como('platform_admin_readonly', pg_temp.a(), pg_temp.anotar('f01', 'x')), 'err 42501',
  'el soporte no las escribe');  -- 13
select is(pg_temp.como('web_reservas', pg_temp.a(), 'select notas from public.end_customers limit 1'), 'err 42501',
  'la web no las lee');  -- 14
select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.anotar('f01', 'x')), 'err 42501',
  'ni las escribe');  -- 15
select is(pg_temp.como('bot_service', pg_temp.a(), 'select notas from public.end_customers limit 1'), 'err 42501',
  'el bot no las lee');  -- 16
select is(pg_temp.como('bot_service', pg_temp.a(), 'select to_jsonb(e) from public.end_customers e limit 1'),
  'err 42501', 'ni leyendo la fila entera');  -- 17
select is(pg_temp.como('bot_service', pg_temp.a(), pg_temp.anotar('f01', 'x')), 'err 42501',
  'ni las escribe');  -- 18
select is(pg_temp.como('enviador', pg_temp.a(), 'select notas from public.end_customers limit 1'), 'err 42501',
  'el enviador no las lee');  -- 19
select is(pg_temp.como('scheduler_job', pg_temp.a(), 'select notas from public.end_customers limit 1'), 'err 42501',
  'los jobs tampoco');  -- 20
select is(pg_temp.como('dashboard_service', pg_temp.b(), pg_temp.anotar('f01', 'x')), 'ok 0',
  'otro negocio no las escribe');  -- 21
select is(pg_temp.como('dashboard_service', pg_temp.b(),
  'select count(*) from public.end_customers where notas is not null'), '0', 'ni las ve');  -- 22

-- ---------------------------------------------------------------------------
-- 3. Envíos: alta, referencias, negados y aislamiento
-- ---------------------------------------------------------------------------
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.enviar('f01', 'recordatorio', 'd01')), 'ok 1',
  'el panel registra un recordatorio');  -- 23
select is((select confirmado_por::text || '|' || (confirmado_at = now())::text from public.envios_manuales),
  pg_temp.id('e01')::text || '|true', 'quién y cuándo los pone la base');  -- 24
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.enviar('f01', 'aviso_hueco', null, '801')), 'ok 1',
  'registra un aviso de hueco');  -- 25
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.enviar('f01', 'cambio', 'd01')), 'ok 1',
  'un cambio');  -- 26
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.enviar('f01', 'recuperacion')), 'ok 1',
  'y una recuperación sin turno');  -- 27
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.enviar('f01', 'recordatorio')), 'err 23514',
  'un recordatorio sin turno no entra');  -- 28
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.enviar('f01', 'aviso_hueco')), 'err 23514',
  'un aviso de hueco sin aviso tampoco');  -- 29
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.enviar('f01', 'aviso_hueco', 'd01', '801')),
  'err 23514', 'ni con turno');  -- 30
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.enviar('f01', 'otro', 'd01')), 'err 23514',
  'el tipo es uno de los cuatro');  -- 31
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.enviar('f03', 'recordatorio', 'd01')), 'err 23503',
  'el turno es de la ficha');  -- 32
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.enviar('f03', 'aviso_hueco', null, '801')),
  'err 23503', 'y el aviso también');  -- 33
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.enviar('f02', 'recuperacion')), 'err 23503',
  'un negocio no registra un envío a la ficha de otro');  -- 34
select is(pg_temp.como(null, pg_temp.a(), pg_temp.enviar('f01', 'recordatorio', 'd02')), 'err 23503',
  'sin FK cruzada con el turno de otro negocio');  -- 35
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.enviar('f01', 'recuperacion'),
  pg_temp.id('b92')::text), 'err 23514', 'no confirma quien no es del negocio');  -- 36
select is(pg_temp.como('dashboard_service', pg_temp.a(), 'select count(*) from public.envios_manuales'), '4',
  'el panel los lee');  -- 37
select is(pg_temp.como('platform_admin_readonly', pg_temp.a(), 'select count(*) from public.envios_manuales'), '4',
  'el soporte también');  -- 38
select is(pg_temp.como('dashboard_service', pg_temp.b(), 'select count(*) from public.envios_manuales'), '0',
  'otro negocio no ve nada');  -- 39
select is(pg_temp.como('dashboard_service', '', 'select count(*) from public.envios_manuales'), '0',
  'sin negocio en el contexto tampoco');  -- 40
select is(pg_temp.como('dashboard_service', pg_temp.a(), 'update public.envios_manuales set tipo = ''cambio'''),
  'err 42501', 'el panel no corrige envíos');  -- 41
select is(pg_temp.como('dashboard_service', pg_temp.a(), 'delete from public.envios_manuales'), 'err 42501',
  'ni los borra');  -- 42
select is(pg_temp.como('bot_service', pg_temp.a(), 'select count(*) from public.envios_manuales'), 'err 42501',
  'el bot no los lee');  -- 43
select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.enviar('f01', 'recuperacion')), 'err 42501',
  'la web no los registra');  -- 44

-- el aviso de hueco podado no se lleva el envío, que dura 12 meses
delete from public.avisos_hueco where id = pg_temp.id('801');
select is((select count(*)::int || '|' || count(aviso_hueco_id)::int from public.envios_manuales
            where tipo = 'aviso_hueco'), '1|0', 'podar el aviso deja el envío sin la referencia');  -- 45

-- ---------------------------------------------------------------------------
-- 4. Unir fichas: notas de las dos sin pasar el máximo, envíos a la principal
-- ---------------------------------------------------------------------------
select pg_temp.preparar('dashboard_service', pg_temp.a(), pg_temp.anotar('f03', 'principal'));
select pg_temp.preparar('dashboard_service', pg_temp.a(), pg_temp.anotar('f04', 'absorbida'));
select pg_temp.preparar('dashboard_service', pg_temp.a(), pg_temp.enviar('f04', 'recordatorio', 'd04'));
select is(left(pg_temp.como(null, pg_temp.a(), format(
  'select public.unir_end_customers_core(%L, %L, %L, %L)::text',
  pg_temp.id('f03'), pg_temp.id('f04'), 'staff', pg_temp.id('a91'))), 1), '{', 'la unión se completa');  -- 46
select is(pg_temp.notas('f03'), E'principal\nabsorbida', 'quedan las notas de las dos');  -- 47
select is(pg_temp.notas('f04'), null, 'la absorbida queda sin notas');  -- 48
select is(pg_temp.envios('f03') || '|' || pg_temp.envios('f04'), '1|0', 'los envíos pasan a la principal');  -- 49
-- juntas no entran: cada una conserva su parte
update public.end_customers set notas = repeat('p', 1000) where id = pg_temp.id('f03');
update public.end_customers set notas = repeat('s', 1000) where id = pg_temp.id('f05');
select pg_temp.preparar(null, pg_temp.a(), format('select public.unir_end_customers_core(%L, %L, %L, %L)::text',
  pg_temp.id('f03'), pg_temp.id('f05'), 'staff', pg_temp.id('a91')));
select is(pg_temp.notas('f03'), repeat('p', 500) || E'\n' || repeat('s', 499),
  'si no entran se recorta cada una a la mitad');  -- 50
-- una corta deja su lugar a la otra
update public.end_customers set notas = 'corta' where id = pg_temp.id('f06');
select pg_temp.preparar(null, pg_temp.a(), format('select public.unir_end_customers_core(%L, %L, %L, %L)::text',
  pg_temp.id('f03'), pg_temp.id('f06'), 'staff', pg_temp.id('a91')));
select is(length(pg_temp.notas('f03')) || '|' || right(pg_temp.notas('f03'), 6), '1000|' || E'\ncorta',
  'lo que una no usa queda para la otra');  -- 51

-- ---------------------------------------------------------------------------
-- 5. Anonimizar y reaplicar un borrado
-- ---------------------------------------------------------------------------
create temp table copia_envios as select * from public.envios_manuales where end_customer_id = pg_temp.id('f01');
select ok((select count(*) from copia_envios) > 0 and pg_temp.notas('f01') is not null,
  'hay notas y envíos antes de anonimizar');  -- 52
select is(pg_temp.como(null, pg_temp.a(), format(
  'select public.anonymize_end_customer_core(%L, %L, %L)::text', pg_temp.id('f01'), 'staff', pg_temp.id('a91')))
  like 'err %', false, 'la ficha se anonimiza');  -- 53
select is(pg_temp.notas('f01'), null, 'anonimizar borra las notas');  -- 54
select is(pg_temp.envios('f01'), 0, 'y los envíos');  -- 55
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.anotar('f01', 'de nuevo')), 'err 23514',
  'una ficha anonimizada no recibe notas');  -- 56
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.enviar('f01', 'recuperacion')), 'err 23514',
  'ni envíos');  -- 57
-- una restauración trae las filas de vuelta: repetir el borrado las vuelve a borrar
set local session_replication_role = replica;
insert into public.envios_manuales select * from copia_envios;
update public.end_customers set notas = 'restaurada' where id = pg_temp.id('f01');
reset session_replication_role;
select is(pg_temp.como(null, pg_temp.a(), format(
  'select public.anonymize_end_customer_core(%L, %L, %L)::text', pg_temp.id('f01'), 'staff', pg_temp.id('a91')))
  like 'err %', false, 'reaplicar el borrado no falla');  -- 58
select is(pg_temp.envios('f01') || '|' || coalesce(pg_temp.notas('f01'), '<null>'), '0|<null>',
  'reaplicar borra lo que volvió');  -- 59

-- ---------------------------------------------------------------------------
-- 6. Purgar un negocio
-- ---------------------------------------------------------------------------
select pg_temp.preparar('dashboard_service', pg_temp.b(), pg_temp.anotar('f02', 'de B'));
select pg_temp.preparar(null, pg_temp.b(), format(
  'insert into public.envios_manuales (end_customer_id, tipo, booking_id) values (%L, %L, %L)',
  pg_temp.id('f02'), 'recordatorio', pg_temp.id('d02')));
update public.tenants set status = 'inactive', deactivated_at = now() - interval '400 days' where id = pg_temp.id('a02');
select is(pg_temp.como('purge_job', '', format('select count(*) from public.purge_tenant_data(%L)', pg_temp.b()))
  like 'err %', false, 'la purga del negocio B corre');  -- 60
select is(pg_temp.envios('f02') || '|' || coalesce(pg_temp.notas('f02'), '<null>'), '0|<null>',
  'la purga borra sus notas y envíos');  -- 61
select ok(pg_temp.envios('f03') > 0 and pg_temp.notas('f03') is not null, 'la purga de B no toca a A');  -- 62

-- ---------------------------------------------------------------------------
-- 7. Poda a los 12 meses
-- ---------------------------------------------------------------------------
delete from public.envios_manuales;
set local session_replication_role = replica;
insert into public.envios_manuales (id, tenant_id, end_customer_id, tipo, confirmado_por, confirmado_at)
  select pg_temp.id(v.id), pg_temp.id('a01'), pg_temp.id('f03'), 'recuperacion', pg_temp.id('e01'), v.cuando
    from (values ('701', now() - interval '12 months 2 days'), ('702', now() - interval '12 months' + interval '2 days'))
         v(id, cuando);
reset session_replication_role;
select is_empty(
  $$select r from unnest(array['web_reservas', 'dashboard_service', 'bot_service', 'enviador', 'purge_job',
                               'platform_admin', 'platform_admin_readonly', 'anon', 'authenticated', 'service_role']) r
     where has_function_privilege(r, 'public.podar_envios_manuales_vencidos()', 'EXECUTE')$$,
  'solo scheduler_job poda');  -- 63
select is(pg_temp.como('scheduler_job', '', 'select public.podar_envios_manuales_vencidos()'), '1',
  'borra los de más de 12 meses');  -- 64
select results_eq('select id from public.envios_manuales', array[pg_temp.id('702')],
  'queda el de menos de 12 meses');  -- 65
select is(pg_temp.como('scheduler_job', '', 'select public.podar_envios_manuales_vencidos()'), '0',
  'una segunda poda no encuentra nada');  -- 66

-- ---------------------------------------------------------------------------
-- 8. Funciones de disparador: search_path fijo y sin EXECUTE para la aplicación
-- ---------------------------------------------------------------------------
create temp view disparadores as
  select p.oid, p.proname, p.proconfig from pg_proc p
   where p.pronamespace = 'public'::regnamespace
     and p.proname in ('end_customers_cuidar_notas', 'envios_manuales_validar', 'borrar_envios_de_ficha_anonimizada');
select is((select count(*)::int from disparadores d
            where exists (select 1 from unnest(d.proconfig) c where c in ('search_path=""', 'search_path='))), 3,
  'las tres fijan search_path vacío');  -- 67
select is_empty(
  $$select d.proname, r from disparadores d
     cross join unnest(array['web_reservas', 'dashboard_service', 'bot_service', 'anon', 'authenticated']) r
     where has_function_privilege(r, d.oid, 'EXECUTE')$$,
  'ningún rol las ejecuta directo');  -- 68

select * from finish();
rollback;
