-- Lista de espera y aviso de hueco con enlace (tablas lista_espera y avisos_hueco): grants por columna y rol,
-- aislamiento entre negocios (también con FK cruzada), franja, estados, token único, anonimizar, unir, purgar, borrado
-- reaplicado tras restaurar una copia y poda a los 30 días.
begin;
select plan(96);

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

-- Ejecuta p_sql como p_rol (null = dueño) con el negocio p_ctx ('' = sin contexto). Un select de un valor devuelve ese
-- valor como texto ('<null>' si es nulo); cualquier otra sentencia devuelve 'ok <filas>'; un error, 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_ctx text, p_sql text) returns text
language plpgsql as $$
declare
  v text;
  v_filas bigint;
begin
  perform set_config('app.current_tenant_id', coalesce(p_ctx, ''), true);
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

-- Ids: ...117<tipo><n>. Negocio A = a1, B = a2.
create function pg_temp.id(p text) returns uuid language sql immutable as $$
  select ('00000000-0000-0000-0000-000000117' || lpad(p, 3, '0'))::uuid
$$;
create function pg_temp.a() returns text language sql immutable as $$ select pg_temp.id('a01')::text $$;
create function pg_temp.b() returns text language sql immutable as $$ select pg_temp.id('a02')::text $$;
-- "hoy" en la zona de los negocios
create function pg_temp.hoy() returns date language sql stable as $$
  select (now() at time zone 'America/Argentina/Buenos_Aires')::date
$$;
-- hueco de una hora que empieza a las 15:00 locales del día hoy + p_dias
create function pg_temp.hueco(p_dias integer) returns tstzrange language sql stable as $$
  select tstzrange(t, t + interval '1 hour')
    from (select (pg_temp.hoy() + p_dias + time '15:00') at time zone 'America/Argentina/Buenos_Aires' as t) x
$$;
create function pg_temp.hash(p text) returns text language sql immutable as $$ select repeat(p, 64) $$;

insert into public.tenants (id, name, slug) values
  (pg_temp.id('a01'), 'A', 'espera-a'),
  (pg_temp.id('a02'), 'B', 'espera-b');
insert into public.professionals (id, tenant_id, name) values
  (pg_temp.id('b01'), pg_temp.id('a01'), 'Pro A'),
  (pg_temp.id('b02'), pg_temp.id('a02'), 'Pro B'),
  (pg_temp.id('b03'), pg_temp.id('a01'), 'Pro A2');
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  (pg_temp.id('c01'), pg_temp.id('a01'), 'Corte A', 30, 100),
  (pg_temp.id('c02'), pg_temp.id('a02'), 'Corte B', 30, 100),
  (pg_temp.id('c03'), pg_temp.id('a01'), 'Color A', 60, 200);
insert into public.end_customers (id, tenant_id, name) values
  (pg_temp.id('f01'), pg_temp.id('a01'), 'Ana'),
  (pg_temp.id('f02'), pg_temp.id('a02'), 'Beto'),
  (pg_temp.id('f03'), pg_temp.id('a01'), 'Caro'),
  (pg_temp.id('f04'), pg_temp.id('a01'), 'Dani');

-- ---------------------------------------------------------------------------
-- 1. Catálogo: RLS con FORCE y grants exactos
-- ---------------------------------------------------------------------------
select is((select count(*)::int from pg_class where oid in ('public.lista_espera'::regclass, 'public.avisos_hueco'::regclass)
            and relrowsecurity and relforcerowsecurity), 2, 'las dos tablas tienen RLS con FORCE');  -- 1

select is_empty(
  $$select r, t, p
      from unnest(array['bot_service', 'enviador', 'scheduler_job', 'purge_job', 'platform_admin',
                        'platform_admin_readonly', 'anon', 'authenticated', 'service_role']) r
     cross join unnest(array['public.lista_espera', 'public.avisos_hueco']) t
     cross join unnest(array['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE']) p
     where has_table_privilege(r, t, p)
        or (p in ('SELECT', 'INSERT', 'UPDATE') and has_any_column_privilege(r, t, p))$$,
  'bot, enviador, jobs, plataforma y roles de Supabase no tienen ningún privilegio');  -- 2

-- Privilegios efectivos por columna de web y panel: la lista completa.
create temp view concedidos as
  select r.rol, c.relname::text as tabla, p.priv, string_agg(a.attname::text, ',' order by a.attname::text) as columnas
    from unnest(array['web_reservas', 'dashboard_service']) r(rol)
   cross join pg_class c
   cross join unnest(array['SELECT', 'INSERT', 'UPDATE']) p(priv)
    join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
   where c.oid in ('public.lista_espera'::regclass, 'public.avisos_hueco'::regclass)
     and has_column_privilege(r.rol, c.oid, a.attnum, p.priv)
   group by r.rol, c.relname, p.priv;

select results_eq(
  $$select (rol || ' ' || tabla || ' ' || priv || ' ' || columnas) collate "default" from concedidos order by 1$$,
  array[
    'dashboard_service avisos_hueco INSERT lista_espera_id,professional_id,tenant_id,time_range,token_hash,vence_at',
    'dashboard_service avisos_hueco SELECT created_at,id,lista_espera_id,professional_id,revocado_at,tenant_id,time_range,usado_at,vence_at',
    'dashboard_service avisos_hueco UPDATE revocado_at',
    'dashboard_service lista_espera SELECT created_at,dia,end_customer_id,estado,franja,hora_desde,hora_hasta,id,professional_id,service_id,tenant_id',
    'dashboard_service lista_espera UPDATE estado',
    'web_reservas avisos_hueco SELECT created_at,id,lista_espera_id,professional_id,revocado_at,tenant_id,time_range,token_hash,usado_at,vence_at',
    'web_reservas avisos_hueco UPDATE usado_at',
    'web_reservas lista_espera INSERT dia,end_customer_id,franja,professional_id,service_id,tenant_id',
    'web_reservas lista_espera SELECT created_at,dia,end_customer_id,estado,franja,hora_desde,hora_hasta,id,professional_id,service_id,tenant_id',
    'web_reservas lista_espera UPDATE estado'
  ], 'web_reservas y dashboard_service tienen exactamente estos privilegios por columna');  -- 3
select is_empty(
  $$select r, t, p from unnest(array['web_reservas', 'dashboard_service']) r
     cross join unnest(array['public.lista_espera', 'public.avisos_hueco']) t
     cross join unnest(array['DELETE', 'TRUNCATE']) p
     where has_table_privilege(r, t, p)$$,
  'ni la web ni el panel borran');  -- 4

-- ---------------------------------------------------------------------------
-- 2. La web crea pedidos; franja, tenant_id y estados
-- ---------------------------------------------------------------------------
create function pg_temp.pedir(p_id text, p_ficha text, p_servicio text, p_pro text, p_dias integer, p_franja text)
returns text language sql as $$
  select format(
    'insert into public.lista_espera (tenant_id, end_customer_id, service_id, professional_id, dia, franja)
     values (%L, %L, %L, %L, %L, %L)',
    pg_temp.a(), pg_temp.id(p_ficha), pg_temp.id(p_servicio),
    case when p_pro is null then null else pg_temp.id(p_pro) end, pg_temp.hoy() + p_dias, p_franja)
$$;

select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.pedir(null, 'f01', 'c01', null, 3, 'manana')), 'ok 1',
  'web_reservas anota un pedido con profesional cualquiera');  -- 5
select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.pedir(null, 'f01', 'c01', 'b01', 3, 'tarde')), 'ok 1',
  'web_reservas anota un pedido con profesional');  -- 6
select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.pedir(null, 'f01', 'c01', null, 4, 'cualquiera')), 'ok 1',
  'web_reservas anota un pedido a cualquier hora');  -- 7
select results_eq(
  $$select franja || ' ' || hora_desde || ' ' || hora_hasta from public.lista_espera
     where tenant_id = pg_temp.id('a01') order by franja$$,
  array['cualquiera 00:00:00 23:59:59', 'manana 00:00:00 12:00:00', 'tarde 12:00:00 23:59:59'],
  'la base calcula las horas de cada franja');  -- 8
update public.lista_espera set hora_desde = '03:00', hora_hasta = '04:00' where franja = 'tarde';
select is((select hora_desde || ' ' || hora_hasta from public.lista_espera where franja = 'tarde'),
  '12:00:00 23:59:59', 'las horas no se pueden fijar a mano');  -- 9
select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.pedir(null, 'f01', 'c01', null, 5, 'noche')), 'err 23514',
  'una franja desconocida se rechaza');  -- 10
select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.pedir(null, 'f01', 'c01', null, 3, 'manana')), 'err 23505',
  'un pedido activo repetido no se duplica (también con profesional cualquiera)');  -- 11
select is(pg_temp.como('web_reservas', pg_temp.a(), format(
  'insert into public.lista_espera (tenant_id, end_customer_id, service_id, dia, franja, estado) values (%L, %L, %L, %L, %L, %L)',
  pg_temp.a(), pg_temp.id('f01'), pg_temp.id('c01'), pg_temp.hoy(), 'manana', 'cumplido')), 'err 42501',
  'web_reservas no elige el estado al anotar');  -- 12
select is(pg_temp.como('web_reservas', pg_temp.a(), format(
  'insert into public.lista_espera (tenant_id, end_customer_id, service_id, dia, franja) values (%L, %L, %L, %L, %L)',
  pg_temp.b(), pg_temp.id('f03'), pg_temp.id('c01'), pg_temp.hoy() + 6, 'manana')), 'ok 1',
  'un tenant_id mandado por quien pide se reemplaza');  -- 13
select is((select tenant_id from public.lista_espera where end_customer_id = pg_temp.id('f03')), pg_temp.id('a01'),
  'tenant_id es el de la ficha');  -- 14

-- aislamiento y FKs cruzadas
select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.pedir(null, 'f02', 'c01', null, 3, 'manana')), 'err 23503',
  'bajo A no se anota a una ficha de B');  -- 15
select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.pedir(null, 'f01', 'c02', null, 7, 'manana')), 'err 23503',
  'bajo A no se anota un servicio de B');  -- 16
select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.pedir(null, 'f01', 'c01', 'b02', 7, 'manana')), 'err 23503',
  'bajo A no se anota un profesional de B');  -- 17
select is(pg_temp.como(null, '', format(
  'insert into public.lista_espera (tenant_id, end_customer_id, service_id, dia, franja) values (%L, %L, %L, %L, %L)',
  pg_temp.a(), pg_temp.id('f02'), pg_temp.id('c01'), pg_temp.hoy(), 'manana')), 'err 23503',
  'ni el dueño arma una fila con la ficha de un negocio y el servicio de otro');  -- 18

insert into public.lista_espera (id, tenant_id, end_customer_id, service_id, dia, franja) values
  (pg_temp.id('d02'), pg_temp.id('a02'), pg_temp.id('f02'), pg_temp.id('c02'), pg_temp.hoy() + 3, 'cualquiera');
select is(pg_temp.como('web_reservas', pg_temp.a(), 'select count(*) from public.lista_espera'), '4',
  'la web de A solo ve los pedidos de A');  -- 19
select is(pg_temp.como('web_reservas', '', 'select count(*) from public.lista_espera'), '0',
  'sin contexto la web no ve ningún pedido');  -- 20
select is(pg_temp.como('dashboard_service', pg_temp.a(),
  format('select count(*) from public.lista_espera where tenant_id = %L', pg_temp.b())), '0',
  'el panel de A no lee pedidos de B');  -- 21
select is(pg_temp.como('web_reservas', pg_temp.a(),
  format('update public.lista_espera set estado = %L where id = %L', 'cancelado', pg_temp.id('d02'))), 'ok 0',
  'la web de A no cancela un pedido de B');  -- 22
select is(pg_temp.como('dashboard_service', pg_temp.a(),
  format('update public.lista_espera set estado = %L where id = %L', 'cancelado', pg_temp.id('d02'))), 'ok 0',
  'el panel de A no da de baja un pedido de B');  -- 23

-- grants negados, ejecutados
select is(pg_temp.como('web_reservas', pg_temp.a(), 'update public.lista_espera set dia = dia'), 'err 42501',
  'web_reservas no cambia el día de un pedido');  -- 24
select is(pg_temp.como('web_reservas', pg_temp.a(), 'delete from public.lista_espera'), 'err 42501',
  'web_reservas no borra pedidos');  -- 25
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.pedir(null, 'f01', 'c01', null, 8, 'manana')),
  'err 42501', 'dashboard_service no crea pedidos');  -- 26
select is(pg_temp.como('dashboard_service', pg_temp.a(), 'delete from public.lista_espera'), 'err 42501',
  'dashboard_service no borra pedidos');  -- 27
select is(pg_temp.como('bot_service', pg_temp.a(), 'select count(*) from public.lista_espera'), 'err 42501',
  'bot_service no lee la lista');  -- 28
select is(pg_temp.como('enviador', pg_temp.a(), 'select count(*) from public.avisos_hueco'), 'err 42501',
  'enviador no lee los avisos');  -- 29
select is(pg_temp.como('scheduler_job', '', 'select count(*) from public.lista_espera'), 'err 42501',
  'scheduler_job no lee la lista');  -- 30
select is(pg_temp.como('purge_job', '', 'select count(*) from public.avisos_hueco'), 'err 42501',
  'purge_job no lee los avisos');  -- 31

-- estados
select is(pg_temp.como('web_reservas', pg_temp.a(), format(
  'update public.lista_espera set estado = %L where end_customer_id = %L', 'cancelado', pg_temp.id('f03'))), 'ok 1',
  'web_reservas cancela un pedido propio');  -- 32
select is(pg_temp.como('web_reservas', pg_temp.a(), format(
  'update public.lista_espera set estado = %L where end_customer_id = %L', 'activo', pg_temp.id('f03'))), 'err 23514',
  'un pedido cancelado no se reactiva');  -- 33
select is(pg_temp.como('dashboard_service', pg_temp.a(), format(
  'update public.lista_espera set estado = %L where end_customer_id = %L', 'cumplido', pg_temp.id('f03'))),
  'err 23514', 'un pedido cancelado no pasa a cumplido');  -- 34
select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.pedir(null, 'f03', 'c01', null, 6, 'manana')), 'ok 1',
  'con el anterior cancelado se puede volver a pedir');  -- 35
select is(pg_temp.como('web_reservas', pg_temp.a(), format(
  'update public.lista_espera set estado = %L where id in (select id from public.lista_espera where end_customer_id = %L and estado = ''activo'')', 'cumplido', pg_temp.id('f03'))), 'err 23514',
  'web_reservas no marca cumplido un pedido sin avisos');  -- 36
select is(pg_temp.como('dashboard_service', pg_temp.a(), format(
  'update public.lista_espera set estado = %L where id in (select id from public.lista_espera where end_customer_id = %L and estado = ''activo'')', 'cumplido', pg_temp.id('f03'))), 'err 23514',
  'dashboard_service no marca cumplido un pedido sin avisos');  -- 37

-- ---------------------------------------------------------------------------
-- 3. Avisos de hueco: el panel crea y revoca, la web lee y marca usado
-- ---------------------------------------------------------------------------
create temp table pedidos as
  select case when l.franja = 'manana' and l.end_customer_id = pg_temp.id('f01') then 'manana'
              else l.franja end as clave, l.id
    from public.lista_espera l where l.end_customer_id = pg_temp.id('f01');
grant select on pedidos to web_reservas, dashboard_service;

create function pg_temp.avisar(p_pedido uuid, p_pro text, p_hash text, p_dias integer) returns text
language sql as $$
  select format(
    'insert into public.avisos_hueco (tenant_id, lista_espera_id, professional_id, time_range, token_hash, vence_at)
     values (%L, %L, %L, %L, %L, %L)',
    pg_temp.a(), p_pedido, pg_temp.id(p_pro), pg_temp.hueco(p_dias), pg_temp.hash(p_hash),
    lower(pg_temp.hueco(p_dias)))
$$;

select is(pg_temp.como('dashboard_service', pg_temp.a(),
  pg_temp.avisar((select id from pedidos where clave = 'manana'), 'b01', '1', 3)), 'ok 1',
  'dashboard_service crea un aviso');  -- 38
select is(pg_temp.como('dashboard_service', pg_temp.a(),
  pg_temp.avisar((select id from pedidos where clave = 'manana'), 'b01', '1', 3)), 'err 23505',
  'no hay dos avisos con el mismo hash');  -- 39
select is(pg_temp.como(null, '', format(
  'insert into public.avisos_hueco (lista_espera_id, professional_id, time_range, token_hash, vence_at)
   values (%L, %L, %L, %L, %L)',
  pg_temp.id('d02'), pg_temp.id('b02'), pg_temp.hueco(3), pg_temp.hash('1'), lower(pg_temp.hueco(3)))), 'err 23505',
  'el hash es único también entre negocios');  -- 40
select is(pg_temp.como('dashboard_service', pg_temp.a(), pg_temp.avisar(pg_temp.id('d02'), 'b01', '2', 3)),
  'err 23503', 'bajo A no se avisa a un pedido de B');  -- 41
select is(pg_temp.como('dashboard_service', pg_temp.a(),
  pg_temp.avisar((select id from pedidos where clave = 'manana'), 'b02', '2', 3)), 'err 23503',
  'bajo A no se ofrece un profesional de B');  -- 42
select is(pg_temp.como(null, '', pg_temp.avisar(pg_temp.id('d02'), 'b01', '2', 3)), 'err 23503',
  'ni el dueño cruza el pedido de B con un profesional de A');  -- 43
select is(pg_temp.como('dashboard_service', pg_temp.a(), format(
  'insert into public.avisos_hueco (lista_espera_id, professional_id, time_range, token_hash, vence_at)
   values (%L, %L, %L, %L, %L)',
  (select id from pedidos where clave = 'manana'), pg_temp.id('b01'), pg_temp.hueco(3), 'token-en-claro',
  lower(pg_temp.hueco(3)))), 'err 23514', 'solo se guarda un hash hexadecimal de 64');  -- 44
select is(pg_temp.como('dashboard_service', pg_temp.a(), format(
  'insert into public.avisos_hueco (lista_espera_id, professional_id, time_range, token_hash, vence_at)
   values (%L, %L, %L, %L, %L)',
  (select id from pedidos where clave = 'manana'), pg_temp.id('b01'), pg_temp.hueco(3), pg_temp.hash('3'),
  lower(pg_temp.hueco(3)) + interval '1 second')), 'err 23514', 'el enlace no vence después del inicio del hueco');  -- 45
select is(pg_temp.como('web_reservas', pg_temp.a(),
  pg_temp.avisar((select id from pedidos where clave = 'manana'), 'b01', '4', 3)), 'err 42501',
  'web_reservas no crea avisos');  -- 46
select is(pg_temp.como('dashboard_service', pg_temp.a(), 'select token_hash from public.avisos_hueco limit 1'),
  'err 42501', 'dashboard_service no lee el hash');  -- 47
select is(pg_temp.como('dashboard_service', pg_temp.a(), 'update public.avisos_hueco set usado_at = now()'),
  'err 42501', 'dashboard_service no marca usado');  -- 48
select is(pg_temp.como('web_reservas', pg_temp.a(), 'update public.avisos_hueco set revocado_at = now()'),
  'err 42501', 'web_reservas no revoca');  -- 49
select is(pg_temp.como('web_reservas', pg_temp.a(), 'update public.avisos_hueco set vence_at = vence_at'),
  'err 42501', 'web_reservas no extiende un enlace');  -- 50
select is(pg_temp.como('web_reservas', pg_temp.a(), 'delete from public.avisos_hueco'), 'err 42501',
  'web_reservas no borra avisos');  -- 51
select is(pg_temp.como('web_reservas', pg_temp.a(),
  format('select count(*) from public.avisos_hueco where token_hash = %L', pg_temp.hash('1'))), '1',
  'web_reservas lee el aviso por el hash');  -- 52
select is(pg_temp.como('web_reservas', pg_temp.b(),
  format('select count(*) from public.avisos_hueco where token_hash = %L', pg_temp.hash('1'))), '0',
  'otro negocio no lo ve');  -- 53
select is(pg_temp.como('web_reservas', pg_temp.b(), 'update public.avisos_hueco set usado_at = now()'), 'ok 0',
  'otro negocio no lo marca usado');  -- 54
select is(pg_temp.como('dashboard_service', pg_temp.b(), 'update public.avisos_hueco set revocado_at = now()'), 'ok 0',
  'otro negocio no lo revoca');  -- 55

-- vigencia del uso: otro aviso del mismo pedido y uno de otro pedido
select is(pg_temp.como('dashboard_service', pg_temp.a(),
  pg_temp.avisar((select id from pedidos where clave = 'manana'), 'b03', '5', 3)), 'ok 1',
  'un pedido puede tener más de un aviso');  -- 56
select is(pg_temp.como('dashboard_service', pg_temp.a(),
  pg_temp.avisar((select id from pedidos where clave = 'tarde'), 'b01', '6', 3)), 'ok 1',
  'aviso para otro pedido');  -- 57
select is(pg_temp.como('dashboard_service', pg_temp.a(), format(
  'update public.avisos_hueco set revocado_at = now() where professional_id = %L and lista_espera_id = %L',
  pg_temp.id('b01'), (select id from pedidos where clave = 'tarde'))), 'ok 1',
  'dashboard_service revoca un aviso');  -- 58
select is(pg_temp.como('web_reservas', pg_temp.a(), format(
  'update public.avisos_hueco set usado_at = now() where token_hash = %L', pg_temp.hash('6'))), 'err 23514',
  'un aviso revocado no se usa');  -- 59
select is(pg_temp.como('dashboard_service', pg_temp.a(), format(
  'update public.avisos_hueco set revocado_at = null where lista_espera_id = %L',
  (select id from pedidos where clave = 'tarde'))), 'err 23514', 'una revocación no se deshace');  -- 60
-- aviso vencido (creado en el pasado)
insert into public.avisos_hueco (lista_espera_id, professional_id, time_range, token_hash, created_at, vence_at)
  values ((select id from pedidos where clave = 'tarde'), pg_temp.id('b01'),
          tstzrange(now(), now() + interval '1 hour'), pg_temp.hash('7'),
          now() - interval '2 hours', now() - interval '1 minute');
select is(pg_temp.como('web_reservas', pg_temp.a(), format(
  'update public.avisos_hueco set usado_at = now() where token_hash = %L', pg_temp.hash('7'))), 'err 23514',
  'un aviso vencido no se usa');  -- 61
select is(pg_temp.como('web_reservas', pg_temp.a(), format(
  'update public.lista_espera set estado = %L where id = %L', 'cumplido',
  (select id from pedidos where clave = 'manana'))), 'err 23514',
  'web_reservas no marca cumplido un pedido cuyo aviso no se usó');  -- 62
select is(pg_temp.como('dashboard_service', pg_temp.a(), format(
  'update public.lista_espera set estado = %L where id = %L', 'cumplido',
  (select id from pedidos where clave = 'manana'))), 'err 23514',
  'dashboard_service no marca cumplido un pedido cuyo aviso no se usó');  -- 63
select is(pg_temp.como('web_reservas', pg_temp.a(), format(
  'update public.avisos_hueco set usado_at = now() where token_hash = %L', pg_temp.hash('1'))), 'ok 1',
  'web_reservas marca usado un aviso vigente');  -- 64
select is(pg_temp.como('web_reservas', pg_temp.a(), format(
  'update public.avisos_hueco set usado_at = now() + interval ''1 second'' where token_hash = %L', pg_temp.hash('1'))),
  'err 23514', 'el uso se escribe una sola vez');  -- 65
select is(pg_temp.como('web_reservas', pg_temp.a(), format(
  'update public.lista_espera set estado = %L where id = %L', 'cumplido',
  (select id from pedidos where clave = 'manana'))), 'ok 1', 'web_reservas marca el pedido como cumplido');  -- 66
select is(pg_temp.como('web_reservas', pg_temp.a(), format(
  'update public.avisos_hueco set usado_at = now() where token_hash = %L', pg_temp.hash('5'))), 'err 23514',
  'con el pedido cumplido, su otro aviso no se usa');  -- 67
select is(pg_temp.como('dashboard_service', pg_temp.a(),
  pg_temp.avisar((select id from pedidos where clave = 'manana'), 'b01', '8', 3)), 'err 23514',
  'no se avisa a un pedido cerrado');  -- 68

-- borrar un profesional se lleva sus avisos (y sus pedidos), sin romper la baja
select is(pg_temp.como(null, pg_temp.a(), format('delete from public.professionals where id = %L', pg_temp.id('b03'))),
  'ok 1', 'un profesional con avisos se puede borrar');  -- 69
select is((select count(*)::int from public.avisos_hueco where token_hash = pg_temp.hash('5')), 0,
  'sus avisos se borran con él');  -- 70

-- ---------------------------------------------------------------------------
-- 4. Unir fichas
-- ---------------------------------------------------------------------------
-- f04 (absorbida) tiene un pedido igual a uno activo de f01 (principal), con un aviso, y otro distinto.
insert into public.lista_espera (id, tenant_id, end_customer_id, service_id, dia, franja) values
  (pg_temp.id('d41'), pg_temp.id('a01'), pg_temp.id('f04'), pg_temp.id('c01'), pg_temp.hoy() + 4, 'cualquiera'),
  (pg_temp.id('d42'), pg_temp.id('a01'), pg_temp.id('f04'), pg_temp.id('c03'), pg_temp.hoy() + 4, 'cualquiera');
insert into public.avisos_hueco (lista_espera_id, professional_id, time_range, token_hash, vence_at)
  values (pg_temp.id('d41'), pg_temp.id('b01'), pg_temp.hueco(4), pg_temp.hash('9'), lower(pg_temp.hueco(4)));
select is(left(pg_temp.como(null, pg_temp.a(), format(
  'select public.unir_end_customers_core(%L, %L, %L, %L)::text',
  pg_temp.id('f01'), pg_temp.id('f04'), 'staff', pg_temp.id('e01'))), 1), '{', 'la unión se completa');  -- 71
select is((select count(*)::int from public.lista_espera where end_customer_id = pg_temp.id('f04')), 0,
  'la absorbida queda sin pedidos');  -- 72
select is((select end_customer_id from public.lista_espera where id = pg_temp.id('d42')), pg_temp.id('f01'),
  'el pedido distinto pasa a la principal');  -- 73
select is((select count(*)::int from public.lista_espera where id = pg_temp.id('d41')), 0,
  'el pedido repetido no se duplica');  -- 74
select is((select l.end_customer_id::text || ' ' || l.dia || ' ' || l.franja
             from public.avisos_hueco a join public.lista_espera l on l.id = a.lista_espera_id
            where a.token_hash = pg_temp.hash('9')),
  pg_temp.id('f01')::text || ' ' || (pg_temp.hoy() + 4) || ' cualquiera',
  'el enlace del repetido sigue valiendo, sobre el pedido de la principal');  -- 75

-- ---------------------------------------------------------------------------
-- 5. Anonimizar y reaplicar un borrado
-- ---------------------------------------------------------------------------
create temp table copia_lista as select * from public.lista_espera where end_customer_id = pg_temp.id('f01');
create temp table copia_avisos as
  select * from public.avisos_hueco where lista_espera_id in (select id from copia_lista);
select ok((select count(*) from copia_lista) > 0 and (select count(*) from copia_avisos) > 0,
  'hay pedidos y avisos antes de anonimizar');  -- 76
select is(pg_temp.como(null, pg_temp.a(), format(
  'select public.anonymize_end_customer_core(%L, %L, %L)::text', pg_temp.id('f01'), 'staff', pg_temp.id('e01')))
  like 'err %', false, 'la ficha se anonimiza');  -- 77
select is((select count(*)::int from public.lista_espera where end_customer_id = pg_temp.id('f01')), 0,
  'anonimizar borra los pedidos');  -- 78
select is((select count(*)::int from public.avisos_hueco where id in (select id from copia_avisos)), 0,
  'y los avisos con sus enlaces');  -- 79
select is((select count(*)::int from public.lista_espera where end_customer_id = pg_temp.id('f03')), 2,
  'los pedidos de otras fichas quedan');  -- 80
select is(pg_temp.como('web_reservas', pg_temp.a(), pg_temp.pedir(null, 'f01', 'c01', null, 3, 'manana')), 'err 23514',
  'no se anota una ficha anonimizada');  -- 81
-- una restauración trae los pedidos de vuelta: repetir el borrado los vuelve a borrar
set local session_replication_role = replica;
insert into public.lista_espera select * from copia_lista;
insert into public.avisos_hueco select * from copia_avisos;
reset session_replication_role;
select is(pg_temp.como(null, pg_temp.a(), format(
  'select public.anonymize_end_customer_core(%L, %L, %L)::text', pg_temp.id('f01'), 'staff', pg_temp.id('e01')))
  like 'err %', false, 'reaplicar el borrado no falla');  -- 82
select is((select count(*)::int from public.lista_espera where end_customer_id = pg_temp.id('f01'))
        + (select count(*)::int from public.avisos_hueco where id in (select id from copia_avisos)), 0,
  'reaplicar borra lo que volvió');  -- 83

-- ---------------------------------------------------------------------------
-- 6. Purgar un negocio
-- ---------------------------------------------------------------------------
insert into public.avisos_hueco (lista_espera_id, professional_id, time_range, token_hash, vence_at)
  values (pg_temp.id('d02'), pg_temp.id('b02'), pg_temp.hueco(3), pg_temp.hash('b'), lower(pg_temp.hueco(3)));
update public.tenants set status = 'inactive', deactivated_at = now() - interval '400 days' where id = pg_temp.id('a02');
select is(pg_temp.como('purge_job', '', format('select count(*) from public.purge_tenant_data(%L)', pg_temp.b()))
  like 'err %', false, 'la purga del negocio B corre');  -- 84
select is((select count(*)::int from public.lista_espera where tenant_id = pg_temp.id('a02')), 0,
  'la purga borra los pedidos del negocio');  -- 85
select is((select count(*)::int from public.avisos_hueco where tenant_id = pg_temp.id('a02')), 0,
  'la purga borra sus avisos');  -- 86
select is((select count(*)::int from public.lista_espera where tenant_id = pg_temp.id('a01')), 2,
  'la purga de B no toca a A');  -- 87

-- ---------------------------------------------------------------------------
-- 7. Poda a los 30 días
-- ---------------------------------------------------------------------------
delete from public.lista_espera;
insert into public.tenants (id, name, slug) values (pg_temp.id('a03'), 'C', 'espera-c');
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  (pg_temp.id('c04'), pg_temp.id('a03'), 'Corte C', 30, 100);
insert into public.professionals (id, tenant_id, name) values (pg_temp.id('b04'), pg_temp.id('a03'), 'Pro C');
insert into public.end_customers (id, tenant_id, name) values (pg_temp.id('f05'), pg_temp.id('a03'), 'Eli');
insert into public.lista_espera (id, tenant_id, end_customer_id, service_id, dia, franja, estado) values
  (pg_temp.id('d51'), pg_temp.id('a01'), pg_temp.id('f03'), pg_temp.id('c01'), pg_temp.hoy() - 31, 'manana', 'activo'),
  (pg_temp.id('d52'), pg_temp.id('a01'), pg_temp.id('f03'), pg_temp.id('c01'), pg_temp.hoy() - 30, 'manana', 'activo'),
  (pg_temp.id('d53'), pg_temp.id('a01'), pg_temp.id('f03'), pg_temp.id('c01'), pg_temp.hoy() + 1, 'manana', 'activo'),
  (pg_temp.id('d54'), pg_temp.id('a03'), pg_temp.id('f05'), pg_temp.id('c04'), pg_temp.hoy() - 90, 'tarde', 'cumplido'),
  (pg_temp.id('d55'), pg_temp.id('a03'), pg_temp.id('f05'), pg_temp.id('c04'), pg_temp.hoy() - 45, 'tarde', 'cancelado');
-- avisos con la fecha ofrecida a cada lado del borde, sobre un pedido vigente; y uno vigente sobre un pedido viejo
set local session_replication_role = replica;
insert into public.avisos_hueco (tenant_id, lista_espera_id, professional_id, time_range, token_hash, created_at, vence_at)
select pg_temp.id('a01'), p, pg_temp.id('b01'), pg_temp.hueco(d), pg_temp.hash(h),
       lower(pg_temp.hueco(d)) - interval '1 day', lower(pg_temp.hueco(d))
  from (values (pg_temp.id('d53'), -31, 'c'), (pg_temp.id('d53'), -30, 'd'), (pg_temp.id('d53'), 1, 'e'),
               (pg_temp.id('d51'), -31, 'f')) v(p, d, h);
reset session_replication_role;

select is((select prosecdef from pg_proc where oid = 'public.podar_lista_espera_vencida()'::regprocedure), true,
  'la poda es SECURITY DEFINER');  -- 88
select ok((select p.proconfig @> array['application_name=cruza_negocios:purga']
             and exists (select 1 from unnest(p.proconfig) c where c in ('search_path=""', 'search_path='))
             from pg_proc p where p.oid = 'public.podar_lista_espera_vencida()'::regprocedure),
  'declara la capacidad purga y fija search_path');  -- 89
select is_empty(
  $$select r from unnest(array['web_reservas', 'dashboard_service', 'bot_service', 'enviador', 'purge_job',
                               'platform_admin', 'platform_admin_readonly', 'anon', 'authenticated', 'service_role']) r
     where has_function_privilege(r, 'public.podar_lista_espera_vencida()', 'EXECUTE')$$,
  'solo scheduler_job la ejecuta');  -- 90
select is(pg_temp.como('scheduler_job', '',
  $$select pedidos || '|' || avisos from public.podar_lista_espera_vencida()$$), '3|2',
  'borra, en todos los negocios, lo anterior a 30 días (los avisos del pedido borrado se van con él)');  -- 91
select results_eq('select id from public.lista_espera order by id',
  array[pg_temp.id('d52'), pg_temp.id('d53')], 'quedan el pedido de hace 30 días y el futuro');  -- 92
select results_eq('select left(token_hash, 1) from public.avisos_hueco order by 1',
  array['d', 'e'], 'quedan el aviso de hace 30 días y el futuro');  -- 93
select is(pg_temp.como('scheduler_job', '',
  $$select pedidos || '|' || avisos from public.podar_lista_espera_vencida()$$), '0|0',
  'una segunda poda no encuentra nada');  -- 94

-- ---------------------------------------------------------------------------
-- 8. Funciones de disparador: search_path fijo y sin EXECUTE para la aplicación
-- ---------------------------------------------------------------------------
select is_empty(
  $$select p.proname from pg_proc p
     where p.pronamespace = 'public'::regnamespace
       and p.proname in ('lista_espera_forzar_tenant_id', 'lista_espera_fijar_franja', 'lista_espera_estado_final',
                         'avisos_hueco_forzar_tenant_id', 'avisos_hueco_validar_cambio',
                         'borrar_lista_espera_de_ficha_anonimizada')
       and not exists (select 1 from unnest(p.proconfig) c where c in ('search_path=""', 'search_path='))$$,
  'todas fijan search_path vacío');  -- 95
select is_empty(
  $$select p.proname, r from pg_proc p
     cross join unnest(array['web_reservas', 'dashboard_service', 'bot_service', 'anon', 'authenticated']) r
     where p.pronamespace = 'public'::regnamespace
       and p.proname in ('lista_espera_forzar_tenant_id', 'lista_espera_fijar_franja', 'lista_espera_estado_final',
                         'avisos_hueco_forzar_tenant_id', 'avisos_hueco_validar_cambio',
                         'borrar_lista_espera_de_ficha_anonimizada')
       and has_function_privilege(r, p.oid, 'EXECUTE')$$,
  'ningún rol las ejecuta directo');  -- 96

select * from finish();
rollback;
