-- FORCE ROW LEVEL SECURITY en las tablas con datos de negocios.
--
-- Con FORCE, el dueño de la tabla (el rol de las migraciones y de las funciones SECURITY DEFINER) queda sujeto a las
-- policies igual que cualquier rol. Las funciones que cruzan negocios a propósito (purga, vencimiento, reclamo del
-- outbox, resolución por identificador y operaciones de plataforma) lo declaran con `set application_name = 'cruza_negocios:<capacidad>'`
-- en su definición, y cada tabla tiene una policy solo para su dueño que acepta esa capacidad. Lista, motivos y tablas:
-- docs/force-rls.md; este archivo repite la lista y un test de Python verifica que las dos coincidan.
--
-- Qué prueba:
--   1. toda tabla de public con RLS tiene FORCE;
--   2. la lista de excepciones es exactamente la que hay en la base (una función con la capacidad que no está en la
--      lista, o una policy de cruce fuera de lo esperado, falla), con fixtures que prueban que la regla detecta;
--   3. el dueño de las tablas queda sujeto a RLS: se reasignan las tablas y las funciones a un rol propio sin BYPASSRLS
--      (el dueño real puede tener BYPASSRLS según la plataforma, y entonces FORCE no se notaría), y se verifica que sin
--      capacidad no ve nada, que con su contexto de negocio ve solo lo suyo y que cada capacidad abre solo sus tablas;
--   4. los flujos reales de vencimiento, outbox, poda y resolución de slug siguen funcionando con ese dueño;
--   5. aislamiento entre dos negocios con los roles reales de la app, con las tablas ya en manos de ese dueño.
begin;
select plan(43);

select diag('dueño de las tablas: ' || r.rolname || ' (superuser=' || r.rolsuper || ', bypassrls=' || r.rolbypassrls || ')')
  from pg_roles r where r.oid = (select relowner from pg_class where oid = 'public.tenants'::regclass);

-- ---------------------------------------------------------------------------
-- 1. Toda tabla con RLS tiene FORCE
-- ---------------------------------------------------------------------------
select is_empty(
  $$select c.relname from pg_class c
     where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p')
       and c.relrowsecurity and not c.relforcerowsecurity$$,
  'toda tabla de public con RLS tiene FORCE ROW LEVEL SECURITY');  -- 1

-- ---------------------------------------------------------------------------
-- 2. La lista de excepciones coincide con la base
-- ---------------------------------------------------------------------------
create temp table excepciones (fn text primary key, cap text not null, motivo text not null check (length(trim(motivo)) > 0));
insert into excepciones values
  ('list_tenants_due_for_purge', 'purga', 'Lista los negocios inactivos con la gracia vencida: recorre todos los negocios.'),
  ('begin_tenant_purge', 'purga', 'Pasa un negocio a purging sin contexto de negocio: el job no entra a ninguno.'),
  ('purge_tenant_data', 'purga', 'Anonimiza y borra los datos de un negocio entero, con el negocio como parámetro y sin contexto.'),
  ('mark_tenant_purged', 'purga', 'Cierra la purga de un negocio (estado y cuentas) sin contexto.'),
  ('unlink_platform_admin_accounts', 'purga', 'Desvincula cuentas de plataforma de los negocios purgados: cruza negocios.'),
  ('borrar_claves_reserva_web_de_tenant_purgado', 'purga', 'Disparador al purgar: borra las claves de reserva web del negocio.'),
  ('borrar_datos_web_de_tenant_purgado', 'purga', 'Disparador al purgar: borra sesiones y códigos de la web del negocio.'),
  ('borrar_fallos_codigo_web_de_tenant_purgado', 'purga', 'Disparador al purgar: borra los fallos de código del negocio.'),
  ('borrar_reservas_web_ip_de_tenant_purgado', 'purga', 'Disparador al purgar: borra los topes por IP del negocio.'),
  ('prune_inbound_messages', 'purga', 'Poda por antigüedad los mensajes entrantes de todos los negocios.'),
  ('prune_bot_sessions', 'purga', 'Poda por antigüedad las sesiones del bot de todos los negocios.'),
  ('prune_notification_outbox', 'purga', 'Poda por antigüedad el outbox de todos los negocios.'),
  ('podar_datos_web_vencidos', 'purga', 'Poda por antigüedad los datos temporales de la web de todos los negocios.'),
  ('list_calendar_scrubs_pending', 'purga', 'Lista las limpiezas de Calendar pendientes de todos los negocios.'),
  ('record_calendar_scrub_result', 'purga', 'Registra el resultado de una limpieza de Calendar de un negocio sin contexto.'),
  ('calendar_scrub_targets', 'purga', 'Eventos de Calendar a limpiar de un negocio en purga, sin contexto.'),
  ('calendar_scrub_debe_limpiarse', 'purga', 'Decide si una limpieza de Calendar sigue vigente, sin contexto.'),
  ('expire_pending_bookings', 'vencimiento', 'Vence los turnos pendientes de un negocio que el job elige sin contexto.'),
  ('revert_expired_booking_changes', 'vencimiento', 'Revierte los cambios de horario vencidos de un negocio que el job elige sin contexto.'),
  ('tenants_con_vencimientos', 'vencimiento', 'Lista los negocios con turnos por vencer: recorre todos los negocios.'),
  ('claim_notification_outbox', 'outbox', 'El enviador reclama avisos de todos los negocios; el negocio sale de cada fila.'),
  ('custom_access_token_hook', 'resolucion', 'Resuelve el negocio de una cuenta de Auth antes de que exista contexto.'),
  ('resolve_inbound_tenant', 'resolucion', 'Resuelve el negocio de un mensaje entrante por un identificador no secreto.'),
  ('resolver_slug_tenant', 'resolucion', 'Resuelve el negocio de la web pública por su slug, sin contexto.'),
  ('registrar_pedido_codigo_global', 'resolucion', 'Tope global por email: tabla sin negocio.'),
  ('store_tenant_integration', 'plataforma', 'Plataforma carga la integración de un negocio puntual sin contexto.'),
  ('cambiar_slug_tenant', 'plataforma', 'Plataforma cambia el slug de un negocio puntual sin contexto.'),
  ('discard_calendar_scrub', 'plataforma', 'Plataforma descarta una limpieza de Calendar de un negocio puntual.'),
  ('audit_chain_heads', 'plataforma', 'Cabezas de la cadena de auditoría de todos los negocios.'),
  ('verify_audit_chain', 'plataforma', 'Verifica la cadena de auditoría de un negocio sin contexto.'),
  ('tenants_validar_slug', 'plataforma', 'Disparador: el slug nuevo no puede ser un enlace anterior de otro negocio.'),
  ('tenants_borrar_slugs_anteriores', 'plataforma', 'Disparador: borra los enlaces anteriores de un negocio al reasignar su slug.');

-- Tablas con policy de cruce para el dueño: capacidades de lectura y escritura, y capacidades de solo lectura.
create temp table cruce (tabla text primary key, caps text[] not null, lectura text[] not null);
insert into cruce values
  ('audit_log', array['purga', 'vencimiento', 'outbox', 'plataforma'], '{}'),
  ('avisos_negocio_config', array['purga'], '{}'),
  ('booking_packs', array['purga', 'vencimiento'], '{}'),
  ('bookings', array['purga', 'vencimiento', 'outbox', 'plataforma'], '{}'),
  ('bot_sessions', array['purga'], '{}'),
  ('canales_cliente', array['purga', 'vencimiento'], '{}'),
  ('claves_reserva_web', array['purga'], '{}'),
  ('codigos_web', array['purga'], '{}'),
  ('end_customers', array['purga', 'vencimiento', 'outbox'], '{}'),
  ('fallos_codigo_web', array['purga'], '{}'),
  ('inbound_messages', array['purga'], '{}'),
  ('notification_outbox', array['purga', 'vencimiento', 'outbox'], '{}'),
  ('notifications_log', array['purga'], '{}'),
  ('payments', array['purga'], '{}'),
  ('pedidos_codigo_web_global', array['resolucion'], '{}'),
  ('platform_admins', array['purga'], array['resolucion']),
  ('platform_settings', array['purga'], '{}'),
  ('professionals', array['purga', 'vencimiento'], '{}'),
  ('reservas_web_ip', array['purga'], '{}'),
  ('sesiones_web', array['purga'], '{}'),
  ('slugs_anteriores', array['purga', 'plataforma'], array['resolucion']),
  ('tenant_integrations', array['purga', 'outbox', 'plataforma'], array['resolucion']),
  ('tenant_user_permissions', array['purga'], '{}'),
  ('tenant_users', array['purga'], array['resolucion']),
  ('tenants', array['purga', 'vencimiento', 'plataforma'], array['resolucion']);

-- Funciones que declaran la capacidad (en su configuración o fijándola en el cuerpo) y no están en la lista.
create temp view funciones_con_capacidad_sin_lista as
  select p.proname::text as fn
    from pg_proc p
   where p.pronamespace = 'public'::regnamespace
     and (exists (select 1 from unnest(coalesce(p.proconfig, '{}'::text[])) c where c like 'application_name=cruza_negocios:%')
          or p.prosrc ~* 'cruza_negocios')
     and not exists (
       select 1 from excepciones e
        where e.fn = p.proname
          and coalesce(p.proconfig, '{}'::text[]) @> array['application_name=cruza_negocios:' || e.cap]);

create temp view excepciones_sin_funcion as
  select e.fn from excepciones e
   where not exists (
     select 1 from pg_proc p
      where p.pronamespace = 'public'::regnamespace and p.proname = e.fn and p.prosecdef
        and coalesce(p.proconfig, '{}'::text[]) @> array['application_name=cruza_negocios:' || e.cap]);

select is_empty($$select fn from funciones_con_capacidad_sin_lista$$,
  'toda función que cruza negocios está en la lista de excepciones, con su capacidad');  -- 2
select is_empty($$select fn from excepciones_sin_funcion$$,
  'toda excepción de la lista existe como SECURITY DEFINER con su capacidad declarada');  -- 3
select is_empty(
  $$select p.proname from pg_proc p
     where p.pronamespace = 'public'::regnamespace
       and exists (select 1 from unnest(coalesce(p.proconfig, '{}'::text[])) c where c like 'application_name=cruza_negocios:%')
       and not p.prosecdef$$,
  'las funciones con capacidad son SECURITY DEFINER (en una función común la capacidad no tendría quién la use)');  -- 4

-- Policies de cruce: exactamente las tablas y capacidades esperadas, siempre atadas al dueño de la tabla.
create temp view policies_de_cruce as
  select c.tabla, p.polname::text as policy, p.polcmd::text as cmd, pg_get_expr(p.polqual, p.polrelid) as qual,
         pg_get_expr(p.polwithcheck, p.polrelid) as chequeo
    from pg_policy p
    join pg_class t on t.oid = p.polrelid
    join cruce c on c.tabla = t.relname
   where t.relnamespace = 'public'::regnamespace;

select is_empty(
  $$select t.relname, p.polname
      from pg_policy p join pg_class t on t.oid = p.polrelid
     where t.relnamespace = 'public'::regnamespace
       and (pg_get_expr(p.polqual, p.polrelid) ~ 'cruza_negocios' or pg_get_expr(p.polwithcheck, p.polrelid) ~ 'cruza_negocios')
       and not (p.polname = 'dueno_cruza_negocios' and p.polcmd = '*'
                or p.polname = 'dueno_resolucion' and p.polcmd = 'r')$$,
  'ninguna otra policy menciona la capacidad');  -- 5
select is_empty(
  $$select tabla from (
      select c.tabla, c.caps, c.lectura,
             (select pg_get_expr(p.polqual, p.polrelid) from pg_policy p
               where p.polrelid = ('public.' || c.tabla)::regclass and p.polname = 'dueno_cruza_negocios') as q,
             (select pg_get_expr(p.polqual, p.polrelid) from pg_policy p
               where p.polrelid = ('public.' || c.tabla)::regclass and p.polname = 'dueno_resolucion') as ql
        from cruce c) x
    cross join unnest(array['purga', 'vencimiento', 'outbox', 'resolucion', 'plataforma']) cap
    where (cap = any (x.caps)) <> coalesce(x.q ~ ('[{,]cruza_negocios:' || cap || '[,}]'), false)
       or (cap = any (x.lectura)) <> coalesce(x.ql ~ ('[{,]cruza_negocios:' || cap || '[,}]'), false)$$,
  'cada tabla tiene policy de cruce solo para sus capacidades (escritura y lectura)');  -- 6
select is_empty(
  $$select tabla from policies_de_cruce
     where policy in ('dueno_cruza_negocios', 'dueno_resolucion')
       and (qual !~ 'pg_has_role' or (cmd = '*' and chequeo is distinct from qual))$$,
  'las policies de cruce exigen ser el dueño de la tabla, y la de escritura aplica el mismo chequeo a lo que se escribe');  -- 7
select is_empty(
  $$select t.relname from pg_class t
     where t.relnamespace = 'public'::regnamespace and t.relkind in ('r', 'p')
       and exists (select 1 from pg_policy p where p.polrelid = t.oid and p.polname in ('dueno_cruza_negocios', 'dueno_resolucion'))
       and not exists (select 1 from cruce c where c.tabla = t.relname)$$,
  'no hay policy de cruce en tablas fuera de la lista');  -- 8

-- Fixtures: una función con la capacidad que no está en la lista se detecta; una común no.
create function public.zz_cruza_en_config() returns integer language sql security definer set search_path = ''
  set application_name = 'cruza_negocios:purga' as $$ select 1 $$;
select is((select string_agg(fn, ',') from funciones_con_capacidad_sin_lista), 'zz_cruza_en_config',
  'una función con la capacidad en su configuración que no está en la lista se detecta');  -- 9
drop function public.zz_cruza_en_config();
create function public.zz_cruza_en_cuerpo() returns integer language plpgsql security definer set search_path = ''
  as $$ begin perform set_config('application_name', 'cruza_negocios:purga', true); return 1; end $$;
select is((select string_agg(fn, ',') from funciones_con_capacidad_sin_lista), 'zz_cruza_en_cuerpo',
  'una función que fija la capacidad en su cuerpo también se detecta');  -- 10
drop function public.zz_cruza_en_cuerpo();
create function public.zz_comun() returns integer language sql security definer set search_path = '' as $$ select 1 $$;
select is_empty($$select fn from funciones_con_capacidad_sin_lista$$,
  'una función definer común no se reporta, y sin las de prueba la lista vuelve a coincidir');  -- 11
drop function public.zz_comun();

-- ---------------------------------------------------------------------------
-- 3. Datos de dos negocios (se cargan antes de cambiar de dueño)
-- ---------------------------------------------------------------------------
do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['scheduler_job', 'bot_service', 'dashboard_service', 'web_reservas', 'enviador'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-000000009411', 'A', 'fuerza-a'),
  ('00000000-0000-0000-0000-000000009412', 'B', 'fuerza-b');
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-000000009421', '00000000-0000-0000-0000-000000009411', 'PA'),
  ('00000000-0000-0000-0000-000000009422', '00000000-0000-0000-0000-000000009412', 'PB');
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  ('00000000-0000-0000-0000-000000009431', '00000000-0000-0000-0000-000000009411', 'Corte', 30, 100),
  ('00000000-0000-0000-0000-000000009432', '00000000-0000-0000-0000-000000009412', 'Corte', 30, 100);
insert into public.end_customers (id, tenant_id, name) values
  ('00000000-0000-0000-0000-000000009441', '00000000-0000-0000-0000-000000009411', 'Ana'),
  ('00000000-0000-0000-0000-000000009442', '00000000-0000-0000-0000-000000009412', 'Beto');
insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) values
  ('00000000-0000-0000-0000-000000009411', '00000000-0000-0000-0000-000000009441', 'telegram', 'fa1', now()),
  ('00000000-0000-0000-0000-000000009412', '00000000-0000-0000-0000-000000009442', 'telegram', 'fb1', now());
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status, pending_expires_at) values
  ('00000000-0000-0000-0000-000000009451', '00000000-0000-0000-0000-000000009411', '00000000-0000-0000-0000-000000009441',
   '00000000-0000-0000-0000-000000009431', '00000000-0000-0000-0000-000000009421',
   tstzrange('2031-03-01 10:00+00', '2031-03-01 10:30+00'), 'pending', now() - interval '1 minute'),
  ('00000000-0000-0000-0000-000000009452', '00000000-0000-0000-0000-000000009412', '00000000-0000-0000-0000-000000009442',
   '00000000-0000-0000-0000-000000009432', '00000000-0000-0000-0000-000000009422',
   tstzrange('2031-03-02 10:00+00', '2031-03-02 10:30+00'), 'pending', now() - interval '1 minute');
insert into public.bot_sessions (tenant_id, channel, channel_user_id, updated_at) values
  ('00000000-0000-0000-0000-000000009411', 'telegram', 'fuerza-vieja-a', now() - interval '3 days'),
  ('00000000-0000-0000-0000-000000009412', 'telegram', 'fuerza-vieja-b', now() - interval '3 days');

create temp table dueno_original as
  select relowner::regrole::text as rol from pg_class where oid = 'public.tenants'::regclass;

-- ---------------------------------------------------------------------------
-- 4. El dueño de las tablas y de las funciones pasa a un rol propio sin BYPASSRLS
-- ---------------------------------------------------------------------------
create role zz_dueno nologin nobypassrls;
grant zz_dueno to current_user with inherit true, set true;
grant usage, create on schema public to zz_dueno;

create function pg_temp.cambiar_dueno(p_rol text) returns void language plpgsql as $$
declare
  r record;
begin
  for r in
    select c.oid::regclass::text as obj, c.relkind
      from pg_class c
     where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p', 'v', 'm', 'S')
       and (c.relkind <> 'S' or not exists (
         select 1 from pg_depend d
          where d.objid = c.oid and d.classid = 'pg_class'::regclass and d.deptype in ('a', 'i')))
  loop
    execute format('alter %s %s owner to %I',
      case r.relkind when 'S' then 'sequence' when 'v' then 'view' when 'm' then 'materialized view' else 'table' end,
      r.obj, p_rol);
  end loop;
  for r in
    select p.oid::regprocedure::text as f
      from pg_proc p
     where p.pronamespace = 'public'::regnamespace and p.prokind in ('f', 'p')
       and not exists (select 1 from pg_depend d
                        where d.objid = p.oid and d.classid = 'pg_proc'::regclass and d.deptype = 'e')
  loop
    execute format('alter function %s owner to %I', r.f, p_rol);
  end loop;
end
$$;

-- Ejecuta p_sql como p_rol con el negocio p_ctx ('' = sin contexto) y la capacidad p_marca ('' = ninguna; se fija en
-- application_name, que es donde la declaran las funciones). Postgres no deja a un rol sin superusuario fijar en la
-- configuración de una función una variable personalizada (`app.*`), y application_name es de uso libre.
-- Devuelve 'ok <filas>' o 'err <sqlstate>'. Siempre vuelve al rol original y limpia las dos variables.
create function pg_temp.como(p_rol text, p_ctx text, p_marca text, p_sql text) returns text
language plpgsql as $$
declare
  v_filas bigint;
begin
  perform set_config('app.current_tenant_id', coalesce(p_ctx, ''), true);
  perform set_config('application_name', case when coalesce(p_marca, '') = '' then '' else 'cruza_negocios:' || p_marca end, true);
  execute format('set role %I', p_rol);
  begin
    execute p_sql;
    get diagnostics v_filas = row_count;
    reset role;
    perform set_config('app.current_tenant_id', '', true);
    perform set_config('application_name', '', true);
    return 'ok ' || v_filas;
  exception when others then
    reset role;
    perform set_config('app.current_tenant_id', '', true);
    perform set_config('application_name', '', true);
    return 'err ' || sqlstate;
  end;
end
$$;

-- Igual, pero devuelve el único valor de texto de p_sql (o 'err <sqlstate>').
create function pg_temp.como_valor(p_rol text, p_sql text) returns text
language plpgsql as $$
declare
  v_res text;
begin
  perform set_config('app.current_tenant_id', '', true);
  execute format('set role %I', p_rol);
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

select pg_temp.cambiar_dueno('zz_dueno');
select is((select relowner::regrole::text from pg_class where oid = 'public.tenants'::regclass), 'zz_dueno',
  'las tablas de public pasaron al rol de prueba, que no tiene BYPASSRLS');  -- 12
select is((select count(*)::int from pg_proc p where p.pronamespace = 'public'::regnamespace and p.prosecdef
            and p.proowner <> 'zz_dueno'::regrole and not exists (
              select 1 from pg_depend d where d.objid = p.oid and d.classid = 'pg_proc'::regclass and d.deptype = 'e')),
  0, 'las funciones SECURITY DEFINER de public también');  -- 13

-- El dueño sin capacidad y sin contexto no ve nada, en cualquier tabla
select is(pg_temp.como('zz_dueno', '', '', 'select 1 from public.tenants'), 'ok 0',
  'dueño: sin contexto ni capacidad no ve ningún negocio');  -- 14
select is(pg_temp.como('zz_dueno', '', '', 'select 1 from public.end_customers'), 'ok 0',
  'dueño: sin contexto ni capacidad no ve ninguna ficha');  -- 15
select is(pg_temp.como('zz_dueno', '', '', 'select 1 from public.bookings'), 'ok 0',
  'dueño: sin contexto ni capacidad no ve ningún turno');  -- 16
select is(pg_temp.como('zz_dueno', '', '', 'select 1 from public.notification_outbox'), 'ok 0',
  'dueño: sin contexto ni capacidad no ve el outbox');  -- 17
-- Con su contexto de negocio ve solo lo de ese negocio, y no escribe en otro
select is(pg_temp.como('zz_dueno', '00000000-0000-0000-0000-000000009411', '', 'select 1 from public.end_customers'), 'ok 1',
  'dueño: con el contexto del negocio A ve solo sus fichas');  -- 18
select is(pg_temp.como('zz_dueno', '00000000-0000-0000-0000-000000009411', '',
  $$insert into public.end_customers (tenant_id, name) values ('00000000-0000-0000-0000-000000009412', 'Intruso')$$), 'err 42501',
  'dueño: con el contexto del negocio A no crea fichas en el negocio B');  -- 19
-- Cada capacidad abre solo sus tablas
select is(pg_temp.como('zz_dueno', '', 'purga', 'select 1 from public.tenants'), 'ok 2',
  'dueño con la capacidad de purga ve los dos negocios');  -- 20
select is(pg_temp.como('zz_dueno', '', 'vencimiento', 'select 1 from public.bookings'), 'ok 2',
  'dueño con la capacidad de vencimiento ve los turnos de los dos negocios');  -- 21
select is(pg_temp.como('zz_dueno', '', 'vencimiento', 'select 1 from public.bot_sessions'), 'ok 0',
  'dueño con la capacidad de vencimiento no ve las sesiones del bot');  -- 22
select is(pg_temp.como('zz_dueno', '', 'resolucion', 'select 1 from public.bookings'), 'ok 0',
  'dueño con la capacidad de resolución no ve los turnos');  -- 23
select is(pg_temp.como('zz_dueno', '', 'resolucion', 'select 1 from public.tenants'), 'ok 2',
  'dueño con la capacidad de resolución lee los negocios');  -- 24
select is(pg_temp.como('zz_dueno', '', 'resolucion', $$update public.tenants set name = name$$), 'ok 0',
  'dueño con la capacidad de resolución no modifica negocios (es de solo lectura)');  -- 25
select is(pg_temp.como('zz_dueno', '', 'inventada', 'select 1 from public.tenants'), 'ok 0',
  'una capacidad que no existe no abre nada');  -- 26
-- Los demás roles ignoran la capacidad: no son el dueño
select is(pg_temp.como('dashboard_service', '', 'purga', 'select 1 from public.tenants'), 'ok 0',
  'dashboard_service sin contexto no ve negocios aunque fije una capacidad');  -- 27
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009411', 'purga', 'select 1 from public.tenants'), 'ok 1',
  'dashboard_service con contexto y capacidad sigue viendo solo su negocio');  -- 28

-- ---------------------------------------------------------------------------
-- 5. Flujos reales con las funciones en manos del dueño sujeto a RLS
-- ---------------------------------------------------------------------------
select is(pg_temp.como_valor('scheduler_job', $q$
  select count(*)::text
    from public.tenants_con_vencimientos() t cross join lateral public.expire_pending_bookings(t.tenant_id) r
   where r.booking_id in ('00000000-0000-0000-0000-000000009451', '00000000-0000-0000-0000-000000009452')
$q$), '2', 'vencimiento: scheduler_job vence los turnos de los dos negocios');  -- 29
select cmp_ok(pg_temp.como_valor('scheduler_job', 'select public.prune_bot_sessions()::text')::int, '>=', 2,
  'poda: scheduler_job borra las sesiones viejas de los dos negocios');  -- 30
select is(pg_temp.como_valor('web_reservas', $q$select count(*)::text from public.resolver_slug_tenant('fuerza-a')$q$), '1',
  'resolución: web_reservas resuelve el negocio por su slug sin contexto');  -- 31
select is(pg_temp.como_valor('enviador', $q$
  select count(distinct c.tenant_id)::text from public.claim_notification_outbox(20, 300, 5) c
   where c.tenant_id in ('00000000-0000-0000-0000-000000009411', '00000000-0000-0000-0000-000000009412')
$q$), '2', 'outbox: el enviador reclama los avisos de los dos negocios');  -- 32

-- Aislamiento entre los dos negocios con los roles reales de la app (las tablas siguen en manos del dueño de prueba)
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009411', '',
  $$select 1 from public.end_customers where tenant_id = '00000000-0000-0000-0000-000000009412'$$), 'ok 0',
  'bot_service: el negocio A no ve las fichas del negocio B');  -- 33
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009411', '',
  $$update public.end_customers set name = 'X' where tenant_id = '00000000-0000-0000-0000-000000009412'$$), 'ok 0',
  'bot_service: el negocio A no modifica fichas del negocio B');  -- 34
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009411', '',
  $$insert into public.end_customers (tenant_id, phone) values ('00000000-0000-0000-0000-000000009412', '+5491100009411')$$),
  'err 42501', 'bot_service: el negocio A no crea fichas en el negocio B');  -- 35
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009412', '',
  $$select 1 from public.end_customers where tenant_id = '00000000-0000-0000-0000-000000009411'$$), 'ok 0',
  'dashboard_service: el negocio B no ve las fichas del negocio A');  -- 36
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009412', '',
  $$update public.end_customers set name = 'X' where tenant_id = '00000000-0000-0000-0000-000000009411'$$), 'ok 0',
  'dashboard_service: el negocio B no modifica fichas del negocio A');  -- 37
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009412', '',
  $$insert into public.end_customers (tenant_id, phone) values ('00000000-0000-0000-0000-000000009411', '+5491100009412')$$),
  'err 42501', 'dashboard_service: el negocio B no crea fichas en el negocio A');  -- 38
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009411', '',
  $$select 1 from public.end_customers where tenant_id = '00000000-0000-0000-0000-000000009411'$$), 'ok 1',
  'dashboard_service: el negocio A sí ve su ficha (control de los casos anteriores)');  -- 39

-- Se devuelve la propiedad al dueño real y se comprueba lo que dejaron los flujos
select pg_temp.cambiar_dueno((select rol from dueno_original));
select is((select count(*)::int from public.bookings
            where id in ('00000000-0000-0000-0000-000000009451', '00000000-0000-0000-0000-000000009452')
              and status = 'cancelled'), 2,
  'el vencimiento canceló el turno de cada negocio');  -- 40
select is((select count(*)::int from public.notification_outbox o
            where o.template = 'turno_vencido' and o.status = 'pending' and o.attempts = 1
              and o.tenant_id in ('00000000-0000-0000-0000-000000009411', '00000000-0000-0000-0000-000000009412')),
  2, 'cada negocio tiene su aviso de vencimiento, reclamado una sola vez');  -- 41
select is((select count(*)::int from public.bot_sessions where channel_user_id like 'fuerza-vieja-%'), 0,
  'la poda borró las sesiones viejas de los dos negocios');  -- 42
select is((select relowner::regrole::text from pg_class where oid = 'public.tenants'::regclass), (select rol from dueno_original),
  'las tablas volvieron al dueño original');  -- 43

select * from finish();
rollback;
