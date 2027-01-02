-- Aislamiento de una misma cuenta que es staff de varios negocios (ARCHITECTURE.md §2.7 y §3.1): el negocio activo es
-- app.current_tenant_id y bajo uno no se lee ni se escribe nada del otro, aunque la persona pertenezca a los dos.
--
-- Cada caso corre con el rol real (`set role dashboard_service`) y el contexto como lo fija platform_tenancy
-- (app.current_tenant_id y app.current_actor_id locales a la transacción). Los resultados se guardan en una tabla y las
-- aserciones de pgTAP corren después.
--
--   negocios: A = ...80a1, B = ...80a2 (la cuenta está en los dos), C = ...80a3 (la cuenta no está).
--   En los SQL de los casos, {A} {B} {C} son esos ids, {CTA} y {OTRA} son cuentas de Auth y {uA1} {uA2} {uB1} {uB2} {uC1}
--   son filas de tenant_users: la cuenta es uA1 (única owner de A) y uB1 (owner de B junto con la otra cuenta, uB2).
begin;

do $$
begin
  execute 'grant dashboard_service to current_user with inherit false, set true';
end
$$;

create function pg_temp.sustituir(p_sql text) returns text language sql as $$
  select replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(p_sql,
    '{A}', '00000000-0000-0000-0000-0000000080a1'),
    '{B}', '00000000-0000-0000-0000-0000000080a2'),
    '{C}', '00000000-0000-0000-0000-0000000080a3'),
    '{CTA}', '00000000-0000-0000-0000-0000000080c1'),
    '{OTRA}', '00000000-0000-0000-0000-0000000080c2'),
    '{uA1}', '00000000-0000-0000-0000-0000000080b1'),
    '{uA2}', '00000000-0000-0000-0000-0000000080b2'),
    '{uB1}', '00000000-0000-0000-0000-0000000080b3'),
    '{uB2}', '00000000-0000-0000-0000-0000000080b4'),
    '{uC1}', '00000000-0000-0000-0000-0000000080b5')
$$;

-- Fija el contexto como platform_tenancy: negocio ('A', 'B', 'C' o null) y actor (la cuenta compartida).
create function pg_temp.contexto(p_negocio text) returns void language plpgsql as $$
begin
  perform set_config('app.current_tenant_id',
    coalesce(pg_temp.sustituir('{' || p_negocio || '}'), ''), true);
  perform set_config('app.current_actor_id', pg_temp.sustituir('{CTA}'), true);
end
$$;

-- Valor único de `p_consulta` como dashboard_service en el contexto dado. Si falla: 'err <sqlstate> <mensaje>'.
create function pg_temp.valor(p_negocio text, p_consulta text) returns text language plpgsql as $$
declare
  v text;
  -- se sustituye antes de cambiar de rol: dashboard_service no tiene EXECUTE sobre las funciones temporales
  v_sql text := pg_temp.sustituir(p_consulta);
begin
  perform pg_temp.contexto(p_negocio);
  set role dashboard_service;
  begin
    execute v_sql into v;
  exception when others then
    reset role;
    return 'err ' || sqlstate || ' ' || sqlerrm;
  end;
  reset role;
  return coalesce(v, '');
end
$$;

-- Como `valor`, pero como dueño de las funciones: para las internas, que ningún rol de la aplicación ejecuta directo.
create function pg_temp.como_duenio(p_negocio text, p_consulta text) returns text language plpgsql as $$
declare
  v text;
begin
  perform pg_temp.contexto(p_negocio);
  begin
    execute pg_temp.sustituir(p_consulta) into v;
  exception when others then
    return 'err ' || sqlstate || ' ' || sqlerrm;
  end;
  return coalesce(v, '');
end
$$;

-- Ejecuta una sentencia como dashboard_service: 'ok <filas>' o 'err <sqlstate> <mensaje>'. Con p_persistir = false
-- los efectos se revierten (subtransacción abortada a propósito).
create function pg_temp.ejecutar(p_negocio text, p_sql text, p_persistir boolean default false) returns text
language plpgsql as $$
declare
  v_n bigint;
  v_sql text := pg_temp.sustituir(p_sql);
begin
  perform pg_temp.contexto(p_negocio);
  set role dashboard_service;
  begin
    execute v_sql;
    get diagnostics v_n = row_count;
    if not p_persistir then
      raise exception 'revertir' using errcode = 'ZZ001';
    end if;
  exception when others then
    reset role;
    if sqlstate = 'ZZ001' then
      return 'ok ' || v_n;
    end if;
    return 'err ' || sqlstate || ' ' || sqlerrm;
  end;
  reset role;
  return 'ok ' || v_n;
end
$$;

-- Negocios de las filas visibles de una tabla y cuántas son: '<tenant_id>:<filas>[,...]'.
create function pg_temp.visibles(p_negocio text, p_tabla text) returns text language sql as $$
  select pg_temp.valor(p_negocio, format(
    $q$select string_agg(tenant_id::text || ':' || n, ',' order by tenant_id)
         from (select tenant_id, count(*) as n from public.%I group by tenant_id) g$q$, p_tabla))
$$;

-- ---------------------------------------------------------------------------
-- Datos de prueba (como dueño de las tablas, sin RLS)
-- ---------------------------------------------------------------------------
do $datos$
begin
  execute pg_temp.sustituir($sql$
    insert into auth.users (id, email) values
      ('{CTA}', 'compartida@ejemplo.invalid'), ('{OTRA}', 'otra@ejemplo.invalid');
    insert into public.tenants (id, name, slug) values
      ('{A}', 'Negocio A', 'mn-aisl-a'), ('{B}', 'Negocio B', 'mn-aisl-b'), ('{C}', 'Negocio C', 'mn-aisl-c');
    insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, display_name, aceptada_at) values
      ('{uA1}', '{A}', '{CTA}', true, 'Nombre en A', now()),
      ('{uA2}', '{A}', null, false, 'Colega de A', now()),
      ('{uB1}', '{B}', '{CTA}', true, 'Nombre en B', now()),
      ('{uB2}', '{B}', '{OTRA}', true, 'Colega de B', now()),
      ('{uC1}', '{C}', null, true, 'Owner de C', now()),
      -- invitación pendiente de la otra cuenta: nadie más que ella la puede aceptar
      ('00000000-0000-0000-0000-0000000080b6', '{C}', '{OTRA}', false, 'Invitada a C', null);
    insert into public.tenant_user_permissions (tenant_id, tenant_user_id, permission_key) values
      ('{A}', '{uA1}', 'view_bookings'), ('{A}', '{uA1}', 'edit_prices'), ('{B}', '{uB1}', 'manage_schedule');
    insert into public.professionals (id, tenant_id, name, tenant_user_id) values
      ('00000000-0000-0000-0000-0000000080d1', '{A}', 'Prof A', '{uA1}'),
      ('00000000-0000-0000-0000-0000000080d2', '{B}', 'Prof B', '{uB1}');
    insert into public.services (id, tenant_id, name, duration_minutes, price) values
      ('00000000-0000-0000-0000-0000000080e1', '{A}', 'Corte A', 30, 100),
      ('00000000-0000-0000-0000-0000000080e2', '{B}', 'Corte B', 30, 100);
    insert into public.end_customers (id, tenant_id, name) values
      ('00000000-0000-0000-0000-0000000080f1', '{A}', 'Cliente A'),
      ('00000000-0000-0000-0000-0000000080f2', '{B}', 'Cliente B');
    insert into public.bookings
      (tenant_id, end_customer_id, service_id, professional_id, time_range, status, google_calendar_event_id) values
      ('{A}', '00000000-0000-0000-0000-0000000080f1', '00000000-0000-0000-0000-0000000080e1',
       '00000000-0000-0000-0000-0000000080d1', tstzrange('2030-01-01 10:00+00', '2030-01-01 10:30+00'), 'confirmed', 'mn-evento-a'),
      ('{B}', '00000000-0000-0000-0000-0000000080f2', '00000000-0000-0000-0000-0000000080e2',
       '00000000-0000-0000-0000-0000000080d2', tstzrange('2030-01-01 10:00+00', '2030-01-01 10:30+00'), 'confirmed', 'mn-evento-b');
    insert into public.audit_log (tenant_id, actor_type, actor_id, action) values
      ('{A}', 'staff', '{CTA}', 'mn_accion_a'), ('{B}', 'staff', '{CTA}', 'mn_accion_b');
    insert into public.tenant_integrations (tenant_id, integration_type, config) values
      ('{A}', 'telegram_bot', '{"webhook_key": "mn-aisl-k-a"}'),
      ('{B}', 'telegram_bot', '{"webhook_key": "mn-aisl-k-b"}');
    insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at) values
      ('{A}', '{uA1}', 'nuevo-a@ejemplo.invalid', repeat('a', 64), now() + interval '1 hour'),
      ('{B}', '{uB1}', 'nuevo-b@ejemplo.invalid', repeat('b', 64), now() + interval '1 hour');
    insert into public.avisos_negocio_config (tenant_id, tenant_user_id) values ('{A}', '{uA1}'), ('{B}', '{uB1}');
  $sql$);
end
$datos$;

-- audit_log y la escritura de tenant_integrations no tienen grants para dashboard_service. Para probar que la policy
-- aísla por sí sola (y no solo la falta de privilegio), primero se comprueba la falta y después se otorgan solo dentro
-- de esta transacción.
create temp table casos (n serial, descr text, esperado text, real text);

insert into casos (descr, esperado, real)
select 'dashboard_service no lee audit_log ni con contexto ' || c, 'err 42501 permission denied%',
       pg_temp.valor(c, 'select count(*)::text from public.audit_log')
  from unnest(array['A', 'B']) c;
insert into casos (descr, esperado, real) values
  ('dashboard_service no inserta audit_log directo', 'err 42501 permission denied%',
    pg_temp.ejecutar('A', $q$insert into public.audit_log (tenant_id, actor_type, action) values ('{A}', 'staff', 'x')$q$)),
  ('dashboard_service no inserta tenant_integrations', 'err 42501 permission denied%',
    pg_temp.ejecutar('A', $q$insert into public.tenant_integrations (tenant_id, integration_type) values ('{A}', 'mercadopago')$q$));

grant select, insert on public.audit_log to dashboard_service;
-- el disparador de la cadena de hash corre con los privilegios de quien inserta
grant execute on function public.audit_log_calcular_hash(bytea, uuid, uuid, text, uuid, text, text, uuid, jsonb, timestamptz)
  to dashboard_service;
grant insert, update, delete on public.tenant_integrations to dashboard_service;

-- ---------------------------------------------------------------------------
-- Lectura: bajo A solo filas de A, bajo B solo filas de B, sin contexto nada
-- ---------------------------------------------------------------------------
create temp table tablas (t text);
insert into tablas values ('tenant_users'), ('tenant_user_permissions'), ('professionals'), ('bookings'),
  ('end_customers'), ('audit_log'), ('tenant_integrations'), ('solicitudes_cambio_email'), ('avisos_negocio_config');

-- la cantidad esperada se cuenta como dueño de las tablas: todas las filas del negocio
create function pg_temp.del_negocio(p_negocio text, p_tabla text) returns text language plpgsql as $$
declare
  v text;
begin
  execute format('select case when count(*) > 0 then %L || '':'' || count(*) else ''sin datos'' end
                    from public.%I where tenant_id = %L',
                 pg_temp.sustituir('{' || p_negocio || '}'), p_tabla, pg_temp.sustituir('{' || p_negocio || '}'))
    into v;
  return v;
end
$$;

insert into casos (descr, esperado, real)
select 'con contexto ' || c || ' en ' || t.t || ' se ven solo las filas de ' || c,
       pg_temp.del_negocio(c, t.t), pg_temp.visibles(c, t.t)
  from tablas t cross join unnest(array['A', 'B']) c;

insert into casos (descr, esperado, real)
select 'sin app.current_tenant_id no se ve nada en ' || t.t, '', pg_temp.visibles(null, t.t)
  from tablas t;

-- ---------------------------------------------------------------------------
-- Escritura bajo A: lo propio sí, lo de B no (ni siendo la misma persona)
-- ---------------------------------------------------------------------------
insert into casos (descr, esperado, real)
select 'bajo A no inserta en ' || v.t || ' con tenant_id de B', 'err 42501 new row violates%',
       pg_temp.ejecutar('A', v.q)
  from (values
    ('tenant_users', $q$insert into public.tenant_users (tenant_id) values ('{B}')$q$),
    ('professionals', $q$insert into public.professionals (tenant_id, name) values ('{B}', 'x')$q$),
    ('end_customers', $q$insert into public.end_customers (tenant_id) values ('{B}')$q$),
    ('audit_log', $q$insert into public.audit_log (tenant_id, actor_type, action) values ('{B}', 'staff', 'x')$q$),
    ('tenant_integrations', $q$insert into public.tenant_integrations (tenant_id, integration_type)
       values ('{B}', 'mercadopago')$q$),
    ('avisos_negocio_config', $q$insert into public.avisos_negocio_config (tenant_id, tenant_user_id)
       values ('{B}', '{uB2}')$q$),
    ('solicitudes_cambio_email', $q$insert into public.solicitudes_cambio_email
       (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
       values ('{B}', '{uB2}', 'x@ejemplo.invalid', repeat('c', 64), now() + interval '1 hour')$q$)
  ) v(t, q);

-- en estas dos tablas un disparador deriva tenant_id del padre, que bajo A no se ve
insert into casos (descr, esperado, real) values
  ('bajo A no otorga permisos a la cuenta en B', 'err 23503%',
    pg_temp.ejecutar('A', $q$insert into public.tenant_user_permissions (tenant_id, tenant_user_id, permission_key)
      values ('{B}', '{uB1}', 'edit_prices')$q$)),
  ('bajo A no inserta un turno con datos de B', 'err 23503%',
    pg_temp.ejecutar('A', $q$insert into public.bookings
      (tenant_id, end_customer_id, service_id, professional_id, time_range, status)
      values ('{B}', '00000000-0000-0000-0000-0000000080f2', '00000000-0000-0000-0000-0000000080e2',
        '00000000-0000-0000-0000-0000000080d2', tstzrange('2030-03-01 10:00+00', '2030-03-01 10:30+00'),
        'confirmed')$q$));

-- declarar tenant_id de B con datos de A no lleva la fila a B: el disparador la deja en A
insert into casos (descr, esperado, real) values
  ('un turno con datos de A y tenant_id de B queda en A', '00000000-0000-0000-0000-0000000080a1',
    pg_temp.valor('A', $q$insert into public.bookings
      (tenant_id, end_customer_id, service_id, professional_id, time_range, status)
      values ('{B}', '00000000-0000-0000-0000-0000000080f1', '00000000-0000-0000-0000-0000000080e1',
        '00000000-0000-0000-0000-0000000080d1', tstzrange('2030-04-01 10:00+00', '2030-04-01 10:30+00'),
        'confirmed') returning tenant_id::text$q$));
delete from public.bookings where time_range = tstzrange('2030-04-01 10:00+00', '2030-04-01 10:30+00');

insert into casos (descr, esperado, real)
select 'bajo A inserta en ' || v.t || ' lo propio', 'ok 1', pg_temp.ejecutar('A', v.q)
  from (values
    ('tenant_users', $q$insert into public.tenant_users (tenant_id) values ('{A}')$q$),
    ('tenant_user_permissions', $q$insert into public.tenant_user_permissions
       (tenant_id, tenant_user_id, permission_key) values ('{A}', '{uA2}', 'view_bookings')$q$),
    ('professionals', $q$insert into public.professionals (tenant_id, name) values ('{A}', 'x')$q$),
    ('end_customers', $q$insert into public.end_customers (tenant_id) values ('{A}')$q$),
    ('audit_log', $q$insert into public.audit_log (tenant_id, actor_type, action) values ('{A}', 'staff', 'x')$q$),
    ('tenant_integrations', $q$insert into public.tenant_integrations (tenant_id, integration_type)
       values ('{A}', 'mercadopago')$q$),
    ('avisos_negocio_config', $q$insert into public.avisos_negocio_config (tenant_id, tenant_user_id)
       values ('{A}', '{uA2}')$q$),
    ('solicitudes_cambio_email', $q$insert into public.solicitudes_cambio_email
       (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
       values ('{A}', '{uA2}', 'x@ejemplo.invalid', repeat('d', 64), now() + interval '1 hour')$q$)
  ) v(t, q);

-- UPDATE y DELETE sin filtro de negocio: afectan exactamente las filas del negocio activo (audit_log es inmutable)
insert into casos (descr, esperado, real)
select 'bajo ' || c || ' ' || v.op || ' en ' || v.t || ' sin filtro solo alcanza filas de ' || c,
       'ok ' || split_part(pg_temp.del_negocio(c, v.t), ':', 2), pg_temp.ejecutar(c, v.q)
  from (values
    ('tenant_users', 'update', 'update public.tenant_users set display_name = display_name'),
    ('tenant_user_permissions', 'delete', 'delete from public.tenant_user_permissions
       where permission_key <> ''x'''),
    ('professionals', 'update', 'update public.professionals set name = name'),
    ('bookings', 'update', 'update public.bookings set status = status'),
    ('end_customers', 'update', 'update public.end_customers set name = name'),
    ('tenant_integrations', 'update', 'update public.tenant_integrations set integration_type = integration_type'),
    ('solicitudes_cambio_email', 'update', 'update public.solicitudes_cambio_email set usada_at = now()'),
    ('avisos_negocio_config', 'update', 'update public.avisos_negocio_config set recibe_avisos = recibe_avisos')
  ) v(t, op, q)
  cross join unnest(array['A', 'B']) c;

insert into casos (descr, esperado, real)
select 'bajo A no borra filas de B en ' || v.t, 'ok 0',
       pg_temp.ejecutar('A', format('delete from public.%I where tenant_id = ''{B}''', v.t))
  from unnest(array['tenant_user_permissions', 'professionals', 'tenant_integrations', 'solicitudes_cambio_email',
                    'avisos_negocio_config']) v(t);

-- ---------------------------------------------------------------------------
-- La misma persona: nombre, permisos e is_owner son de cada negocio
-- ---------------------------------------------------------------------------
create temp view consulta_persona as
select $q$select coalesce(string_agg(tu.display_name || '|' || tu.is_owner || '|' || coalesce((
              select string_agg(p.permission_key, '+' order by p.permission_key)
                from public.tenant_user_permissions p where p.tenant_user_id = tu.id), ''), ';'), '')
          from public.tenant_users tu where tu.auth_user_id = '{CTA}'$q$::text as q;

insert into casos (descr, esperado, real) values
  ('bajo A la persona se ve con su nombre y permisos de A', 'Nombre en A|true|edit_prices+view_bookings',
    pg_temp.valor('A', (select q from consulta_persona))),
  ('bajo B no se ven el nombre ni los permisos de A', 'Nombre en B|true|manage_schedule',
    pg_temp.valor('B', (select q from consulta_persona))),
  ('bajo B no se ve la fila de A ni pidiéndola por id', '0',
    pg_temp.valor('B', $q$select count(*)::text from public.tenant_users where id = '{uA1}'$q$)),
  ('bajo B no se ven los permisos de la fila de A', '0',
    pg_temp.valor('B', $q$select count(*)::text from public.tenant_user_permissions where tenant_user_id = '{uA1}'$q$));

-- el último owner se cuenta por negocio: la persona es owner de B (con otra owner) pero la única de A
insert into casos (descr, esperado, real) values
  ('no se le quita is_owner a la única owner de A aunque sea owner de B', 'err 23514%último owner%',
    pg_temp.ejecutar('A', $q$update public.tenant_users set is_owner = false where id = '{uA1}'$q$)),
  ('tampoco se la desactiva en A', 'err 23514%último owner%',
    pg_temp.ejecutar('A', $q$update public.tenant_users set is_active = false where id = '{uA1}'$q$)),
  ('en B, que tiene otra owner, sí se le quita is_owner', 'ok 1',
    pg_temp.ejecutar('B', $q$update public.tenant_users set is_owner = false where id = '{uB1}'$q$));

-- cambios que quedan hechos en A: B no se mueve
create temp view estado_b as
select jsonb_build_object(
  'usuarios', (select jsonb_agg(to_jsonb(tu) order by tu.id) from public.tenant_users tu
                where tu.tenant_id = pg_temp.sustituir('{B}')::uuid),
  'permisos', (select jsonb_agg(to_jsonb(p) order by p.tenant_user_id, p.permission_key)
                 from public.tenant_user_permissions p
                where p.tenant_id = pg_temp.sustituir('{B}')::uuid))::text as estado;
create temp table antes as select estado from estado_b;

insert into casos (descr, esperado, real) values
  ('bajo A se hace owner a una colega', 'ok 1',
    pg_temp.ejecutar('A', $q$update public.tenant_users set is_owner = true where id = '{uA2}'$q$, true)),
  ('bajo A se le quita is_owner a la persona: un update por cuenta toca solo su fila de A', 'ok 1',
    pg_temp.ejecutar('A', $q$update public.tenant_users set is_owner = false where auth_user_id = '{CTA}'$q$, true)),
  ('bajo A se le cambian los permisos (baja)', 'ok 2',
    pg_temp.ejecutar('A', $q$delete from public.tenant_user_permissions
      where tenant_user_id in ('{uA1}', '{uB1}')$q$, true)),
  ('bajo A se le cambian los permisos (alta)', 'ok 1',
    pg_temp.ejecutar('A', $q$insert into public.tenant_user_permissions (tenant_id, tenant_user_id, permission_key)
      values ('{A}', '{uA1}', 'manage_staff')$q$, true));
insert into casos (descr, esperado, real) values
  ('en A quedaron los cambios', 'Nombre en A|false|manage_staff', pg_temp.valor('A', (select q from consulta_persona))),
  ('en B no cambió ninguna fila ni permiso', 'true',
    (select (a.estado = b.estado)::text from antes a, estado_b b));

-- ---------------------------------------------------------------------------
-- Funciones que cruzan negocios: ninguna devuelve filas de otra cuenta
-- ---------------------------------------------------------------------------
-- Las que dashboard_service puede ejecutar. Si aparece una nueva, este caso falla hasta que se la pruebe acá.
insert into casos (descr, esperado, real) values
  ('funciones cruza_negocios ejecutables por dashboard_service',
   'aceptar\_pertenencia,buscar\_cuenta\_por\_email,calendar\_scrub\_targets,consume\_oauth\_state\_nonce,'
     || 'cuenta\_tiene\_calendar\_conectado,'
     || 'descartar\_solicitudes\_cambio\_email,listar\_invitaciones\_de\_cuenta,listar\_negocios\_de\_cuenta',
   (select string_agg(distinct p.proname::text, ',' order by p.proname::text)
      from pg_proc p
     where p.pronamespace = 'public'::regnamespace and p.prosecdef
       and exists (select 1 from unnest(p.proconfig) c where c like 'application\_name=cruza\_negocios:%')
       and has_function_privilege('dashboard_service', p.oid, 'EXECUTE'))),
  ('listar_negocios_de_cuenta devuelve solo los negocios de la cuenta del actor', 'Negocio A,Negocio B',
    pg_temp.valor('A', $q$select string_agg(nombre, ',' order by nombre) from public.listar_negocios_de_cuenta()$q$)),
  ('listar_invitaciones_de_cuenta no recibe ningún parámetro: la cuenta sale solo de la sesión', '0',
    (select pronargs::text from pg_proc where oid = 'public.listar_invitaciones_de_cuenta()'::regprocedure)),
  ('listar_invitaciones_de_cuenta no muestra la invitación pendiente de otra cuenta, ni bajo ese negocio', '',
    pg_temp.valor('C', $q$select string_agg(nombre, ',') from public.listar_invitaciones_de_cuenta()$q$)),
  ('aceptar_pertenencia no devuelve la invitación pendiente de otra cuenta', '0',
    pg_temp.valor('C', $q$select count(*)::text
      from public.aceptar_pertenencia('00000000-0000-0000-0000-0000000080b6')$q$)),
  ('buscar_cuenta_por_email devuelve solo el id del email pedido', '00000000-0000-0000-0000-0000000080c2',
    pg_temp.valor('A', $q$select public.buscar_cuenta_por_email('otra@ejemplo.invalid')::text$q$)),
  ('cuenta_tiene_calendar_conectado solo responde sí o no', 'false',
    pg_temp.valor('A', $q$select public.cuenta_tiene_calendar_conectado()::text$q$));

-- La otra cuenta sí ve la suya (`valor` siempre fija la cuenta compartida: acá se fija la otra)
do $$
declare
  v text;
  v_sql text := 'select string_agg(nombre, '','') from public.listar_invitaciones_de_cuenta()';
begin
  perform set_config('app.current_tenant_id', '', true);
  perform set_config('app.current_actor_id', pg_temp.sustituir('{OTRA}'), true);
  set role dashboard_service;
  execute v_sql into v;
  reset role;
  insert into casos (descr, esperado, real)
  values ('listar_invitaciones_de_cuenta devuelve las de la cuenta de la sesión', 'Negocio C', coalesce(v, ''));
end
$$;

-- descartar_solicitudes_cambio_email no devuelve nada y solo borra las de la cuenta del actor, en todos sus negocios
do $$
begin
  execute pg_temp.sustituir($sql$
    insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at) values
      ('{B}', '{uB2}', 'de-la-otra@ejemplo.invalid', repeat('e', 64), now() + interval '1 hour')
  $sql$);
end
$$;
insert into casos (descr, esperado, real) values
  ('descartar_solicitudes_cambio_email no devuelve nada', 'ok',
    pg_temp.valor('A', $q$select 'ok' from (select public.descartar_solicitudes_cambio_email()) x$q$));
insert into casos (descr, esperado, real) values
  ('borra las pendientes de la cuenta en A y en B y deja la de la otra cuenta', 'e',
    (select string_agg(left(token_hash, 1), ',' order by token_hash) from public.solicitudes_cambio_email
      where token_hash in (repeat('a', 64), repeat('b', 64), repeat('e', 64))));

insert into casos (descr, esperado, real) values
  ('la invitación pendiente de la otra cuenta sigue sin aceptar', 'true',
    (select (aceptada_at is null)::text from public.tenant_users
      where id = '00000000-0000-0000-0000-0000000080b6'));

-- calendar_scrub_targets rechaza por session_user antes de mirar el negocio (en pgTAP no es un rol de la aplicación):
-- el aislamiento se prueba en la función interna, con el actor que le pasaría dashboard_service
insert into casos (descr, esperado, real) values
  ('calendar_scrub_targets bajo A no entrega eventos de B, donde la cuenta también está', 'err 42501 tenant mismatch%',
    pg_temp.como_duenio('A', $q$select string_agg(google_calendar_event_id, ',')
      from public.calendar_scrub_targets_core('{B}', null, 'staff')$q$)),
  ('calendar_scrub_targets bajo A devuelve solo los eventos de A', 'mn-evento-a',
    pg_temp.como_duenio('A', $q$select string_agg(google_calendar_event_id, ',' order by google_calendar_event_id)
      from public.calendar_scrub_targets_core('{A}', null, 'staff')$q$));

-- consume_oauth_state_nonce: el mismo nonce es independiente en cada negocio. `valor` no revierte lo consumido; una
-- sentencia por llamada fija el orden
create temp view consumir_nonce as
select $q$select public.consume_oauth_state_nonce('mn-nonce', now() + interval '1 hour')::text$q$::text as q;

insert into casos (descr, esperado, real)
  select 'bajo A se consume el nonce', 'true', pg_temp.valor('A', q) from consumir_nonce;
insert into casos (descr, esperado, real)
  select 'consumido en A, bajo B sigue disponible: no lo consume ni lo revela', 'true', pg_temp.valor('B', q)
    from consumir_nonce;
insert into casos (descr, esperado, real)
  select 'bajo A no se consume dos veces', 'false', pg_temp.valor('A', q) from consumir_nonce;
insert into casos (descr, esperado, real)
  select 'bajo B tampoco', 'false', pg_temp.valor('B', q) from consumir_nonce;

-- ---------------------------------------------------------------------------
-- Cambiar de negocio dentro de la misma conexión y transacción, como tenant_tx
-- ---------------------------------------------------------------------------
create function pg_temp.recorrido() returns text language plpgsql as $$
declare
  v_negocio text;
  v_vista text;
  v_salida text := '';
  v_sql text := pg_temp.sustituir($q$
      select coalesce((select string_agg(display_name, '+') from public.tenant_users
                        where auth_user_id = '{CTA}'), 'nada')
          || '/' || coalesce((select string_agg(name, '+') from public.professionals), 'nada')
          || '/' || coalesce((select string_agg(name, '+') from public.end_customers), 'nada')
          || '/' || (select count(*) from public.bookings)$q$);
begin
  foreach v_negocio in array array['A', 'B', 'C', 'A'] loop
    perform pg_temp.contexto(v_negocio);
    set role dashboard_service;
    execute v_sql into v_vista;
    reset role;
    v_salida := v_salida || v_negocio || '=' || v_vista || ';';
  end loop;
  return v_salida;
end
$$;

insert into casos (descr, esperado, real) values
  ('cambiar de negocio cambia lo visible; donde la cuenta no está, su pertenencia no existe',
   'A=Nombre en A/Prof A/Cliente A/1;B=Nombre en B/Prof B/Cliente B/1;C=nada/nada/nada/0;A=Nombre en A/Prof A/Cliente A/1;',
   pg_temp.recorrido());

select plan((select count(*)::int from casos));

select alike(real, esperado, descr) from casos order by n;

select * from finish();
rollback;
