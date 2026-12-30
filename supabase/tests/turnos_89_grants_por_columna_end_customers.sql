-- Grants por columna de end_customers para bot_service y dashboard_service: ninguno escribe la aceptación de la política
-- (politica_version, politica_aceptada_at), el borrado lógico (deleted_at), el pseudónimo (channel_user_hash), la fecha de
-- alta ni el id. Las funciones SECURITY DEFINER (anonimizar, unir) corren como su dueño y siguen escribiéndolas.
-- Cubre: lista exacta por rol, prueba negativa por rol y por columna, operaciones normales de cada app, funciones
-- definer, aislamiento entre dos negocios con los roles reales y el rol web_reservas intacto.
begin;
select plan(54);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['bot_service', 'dashboard_service', 'platform_admin_readonly', 'web_reservas'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
  delete from vault.secrets where name = 'channel_user_hmac_key';
  perform vault.create_secret('clave-de-prueba-hmac', 'channel_user_hmac_key');
end
$$;

-- Ejecuta p_sql como p_rol con el contexto de tenant (y de actor); devuelve el texto o 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_tenant text, p_sql text) returns text
language plpgsql as $$
declare
  v_res text;
begin
  perform set_config('app.current_tenant_id', coalesce(p_tenant, ''), true);
  perform set_config('app.current_actor_id', '00000000-0000-0000-0000-0000000089f1', true);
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

-- Corre p_sql como el dueño de las funciones (el rol de pgTAP), con contexto de tenant y de actor. Las puertas públicas
-- (unir_end_customers, anonymize_end_customer) deducen el actor de session_user, que pgTAP no puede cambiar: se prueba
-- la función interna que ellas llaman, con los privilegios de su dueño; el recorrido por el rol real lo cubren los tests
-- de integración de bot y dashboard.
create function pg_temp.como_dueno(p_tenant text, p_sql text) returns text
language plpgsql as $$
declare
  v_res text;
begin
  perform set_config('app.current_tenant_id', coalesce(p_tenant, ''), true);
  perform set_config('app.current_actor_id', '00000000-0000-0000-0000-0000000089f1', true);
  begin
    execute p_sql into v_res;
  exception when others then
    return 'err ' || sqlstate;
  end;
  return v_res;
end
$$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000089a1', 'A', 'grants-col-a'),
  ('00000000-0000-0000-0000-0000000089b1', 'B', 'grants-col-b');
insert into public.end_customers (id, tenant_id, name, phone, email, politica_version, politica_aceptada_at) values
  ('00000000-0000-0000-0000-00000000a001', '00000000-0000-0000-0000-0000000089a1', 'Ana', '+5491100089001', 'ana@ejemplo.com', null, null),
  ('00000000-0000-0000-0000-00000000a002', '00000000-0000-0000-0000-0000000089a1', 'Aldo', '+5491100089002', null, 'v2', '2031-02-02 10:00+00'),
  ('00000000-0000-0000-0000-00000000a003', '00000000-0000-0000-0000-0000000089a1', 'Alma', '+5491100089003', null, 'v1', '2031-01-01 09:00+00'),
  ('00000000-0000-0000-0000-00000000b001', '00000000-0000-0000-0000-0000000089b1', 'Beto', '+5491100089011', null, 'v7', '2031-03-01 10:00+00');

-- ---------------------------------------------------------------------------
-- Lista exacta de columnas por rol y privilegio
-- ---------------------------------------------------------------------------
create temp table cols_reales as
select r.rol, p.priv, a.attname::text as col
  from unnest(array['bot_service', 'dashboard_service', 'platform_admin_readonly', 'web_reservas']) as r(rol)
 cross join unnest(array['SELECT', 'INSERT', 'UPDATE']) as p(priv)
 cross join pg_attribute a
 where a.attrelid = 'public.end_customers'::regclass and a.attnum > 0 and not a.attisdropped
   and has_column_privilege(r.rol, a.attrelid, a.attnum, p.priv);

create function pg_temp.lista(p_rol text, p_priv text) returns text language sql as $$
  select coalesce(string_agg(col, ',' order by col), '') from cols_reales where rol = p_rol and priv = p_priv
$$;

select is(pg_temp.lista('bot_service', 'SELECT'),
  'channel_user_hash,created_at,deleted_at,email,email_alias,extra_data,id,name,phone,politica_aceptada_at,politica_version,telefono_confiable,tenant_id',
  'bot_service lee todas las columnas de end_customers menos notas');
select is(pg_temp.lista('bot_service', 'INSERT'), 'phone,tenant_id', 'bot_service inserta solo tenant_id y phone');
select is(pg_temp.lista('bot_service', 'UPDATE'), 'name,phone', 'bot_service actualiza solo name y phone');
select is(pg_temp.lista('dashboard_service', 'SELECT'),
  'channel_user_hash,created_at,deleted_at,email,email_alias,extra_data,id,name,notas,phone,politica_aceptada_at,politica_version,telefono_confiable,tenant_id',
  'dashboard_service lee todas las columnas de end_customers');
select is(pg_temp.lista('dashboard_service', 'INSERT'), 'email,extra_data,name,notas,phone,tenant_id',
  'dashboard_service inserta solo tenant_id, phone, name, extra_data, email y notas');
select is(pg_temp.lista('dashboard_service', 'UPDATE'), 'email,extra_data,name,notas,phone',
  'dashboard_service actualiza solo phone, name, extra_data, email y notas');
select is(pg_temp.lista('platform_admin_readonly', 'INSERT') || pg_temp.lista('platform_admin_readonly', 'UPDATE'), '',
  'platform_admin_readonly no escribe ninguna columna');
select is(pg_temp.lista('web_reservas', 'INSERT'), 'email,name,phone,politica_aceptada_at,politica_version,tenant_id',
  'web_reservas conserva el INSERT de la aceptación de la política');
select is(pg_temp.lista('web_reservas', 'UPDATE'), 'email,name,phone,politica_aceptada_at,politica_version',
  'web_reservas conserva el UPDATE de la aceptación de la política');
select is((select count(*)::int from information_schema.table_privileges
            where table_schema = 'public' and table_name = 'end_customers'
              and grantee in ('bot_service', 'dashboard_service', 'web_reservas')
              and privilege_type in ('INSERT', 'UPDATE', 'DELETE')), 0,
  'ningún rol de aplicación conserva INSERT, UPDATE ni DELETE de tabla completa en end_customers');

-- ---------------------------------------------------------------------------
-- Prueba negativa por rol: columna que ya no se escribe -> permiso denegado (42501)
-- ---------------------------------------------------------------------------
create temp table denegado (n serial, rol text, sentencia text, descr text);
insert into denegado (rol, sentencia, descr)
select r.rol, format($q$update public.end_customers set %s where id = '00000000-0000-0000-0000-00000000a001'$q$, c.asignacion),
       r.rol || ' no actualiza ' || c.col
  from unnest(array['bot_service', 'dashboard_service']) as r(rol)
 cross join (values
   ('politica_version', $$politica_version = 'v1', politica_aceptada_at = now()$$),
   ('politica_aceptada_at', $$politica_aceptada_at = now()$$),
   ('deleted_at', $$deleted_at = now()$$),
   ('channel_user_hash', $$channel_user_hash = 'x'$$),
   ('created_at', $$created_at = now()$$),
   ('id', $$id = gen_random_uuid()$$),
   ('tenant_id', $$tenant_id = '00000000-0000-0000-0000-0000000089b1'$$)
 ) as c(col, asignacion);
insert into denegado (rol, sentencia, descr)
select r.rol, format($q$insert into public.end_customers (tenant_id, %s) values ('00000000-0000-0000-0000-0000000089a1', %s)$q$,
                     c.col, c.valor),
       r.rol || ' no inserta ' || c.col
  from unnest(array['bot_service', 'dashboard_service']) as r(rol)
 cross join (values
   ('politica_version', $$'v1'$$),
   ('politica_aceptada_at', $$now()$$),
   ('deleted_at', $$now()$$),
   ('channel_user_hash', $$'x'$$),
   ('created_at', $$now()$$)
 ) as c(col, valor);
-- el bot tampoco escribe email ni extra_data (el dashboard sí)
insert into denegado (rol, sentencia, descr) values
  ('bot_service', $$update public.end_customers set email = 'x@ejemplo.com' where id = '00000000-0000-0000-0000-00000000a001'$$, 'bot_service no actualiza email'),
  ('bot_service', $$update public.end_customers set extra_data = '{}'::jsonb where id = '00000000-0000-0000-0000-00000000a001'$$, 'bot_service no actualiza extra_data'),
  ('bot_service', $$delete from public.end_customers where id = '00000000-0000-0000-0000-00000000a001'$$, 'bot_service no borra'),
  ('dashboard_service', $$delete from public.end_customers where id = '00000000-0000-0000-0000-00000000a001'$$, 'dashboard_service no borra'),
  ('platform_admin_readonly', $$update public.end_customers set name = 'x' where id = '00000000-0000-0000-0000-00000000a001'$$, 'platform_admin_readonly no actualiza');

select is(pg_temp.como(rol, '00000000-0000-0000-0000-0000000089a1', sentencia), 'err 42501', descr)
  from denegado order by n;

-- ---------------------------------------------------------------------------
-- Operaciones normales de cada app
-- ---------------------------------------------------------------------------
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000089a1',
  $$with i as (insert into public.end_customers as ec (tenant_id, phone) values ('00000000-0000-0000-0000-0000000089a1', '+5491100089090')
               returning ec.id, ec.tenant_id, ec.phone, ec.name, ec.extra_data, ec.deleted_at) select count(*)::text from i$$),
  '1', 'bot_service da de alta una ficha con tenant_id y phone y la lee de vuelta');
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000089a1',
  $$with u as (update public.end_customers set name = 'Ana Bot', phone = '+5491100089091'
                where id = '00000000-0000-0000-0000-00000000a001' and tenant_id = '00000000-0000-0000-0000-0000000089a1' returning 1)
    select count(*)::text from u$$), '1', 'bot_service actualiza name y phone');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000089a1',
  $$with i as (insert into public.end_customers (tenant_id, phone, name, extra_data, email)
               values ('00000000-0000-0000-0000-0000000089a1', '+5491100089092', 'Nuevo', '{"nota": "x"}'::jsonb, 'nuevo@ejemplo.com') returning 1)
    select count(*)::text from i$$), '1', 'dashboard_service da de alta una ficha con sus cinco columnas');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000089a1',
  $$with u as (update public.end_customers set phone = '+5491100089093', name = 'Ana Panel', extra_data = '{}'::jsonb,
                      email = 'ana.panel@ejemplo.com'
                where id = '00000000-0000-0000-0000-00000000a001' and deleted_at is null returning 1)
    select count(*)::text from u$$), '1', 'dashboard_service actualiza phone, name, extra_data y email de una ficha viva');

-- ---------------------------------------------------------------------------
-- Funciones SECURITY DEFINER: corren como su dueño, el grant por columna no las afecta
-- ---------------------------------------------------------------------------
select is((select count(*)::int from pg_proc p
            where p.pronamespace = 'public'::regnamespace
              and p.proname in ('anonymize_end_customer', 'unir_end_customers', 'reactivate_end_customer')
              and p.prosecdef
              and pg_get_userbyid(p.proowner) not in ('bot_service', 'dashboard_service', 'web_reservas')), 3,
  'las funciones que escriben politica_version y deleted_at son SECURITY DEFINER con un dueño que no es un rol de aplicación');
select is(pg_temp.como_dueno('00000000-0000-0000-0000-0000000089a1',
  $$select public.unir_end_customers_core('00000000-0000-0000-0000-00000000a001', '00000000-0000-0000-0000-00000000a002', 'staff',
                                          '00000000-0000-0000-0000-0000000089f1')::text like '{%'$$),
  'true', 'unir fichas escribe politica_version aunque dashboard_service no tenga ese grant');
select is((select politica_version || '|' || politica_aceptada_at::text from public.end_customers
            where id = '00000000-0000-0000-0000-00000000a001'),
  'v2|' || '2031-02-02 10:00+00'::timestamptz::text, 'la unión traspasó la aceptación de la política a la ficha principal');
select is((select deleted_at is not null from public.end_customers where id = '00000000-0000-0000-0000-00000000a002'),
  true, 'la unión anonimizó la ficha absorbida (escribió deleted_at)');
select is(pg_temp.como_dueno('00000000-0000-0000-0000-0000000089a1',
  $$select public.anonymize_end_customer_core('00000000-0000-0000-0000-00000000a003', 'bot', null)::text is not null$$),
  'true', 'anonimizar una ficha escribe deleted_at aunque bot_service no tenga ese grant');
select is((select deleted_at is not null and politica_version is null and politica_aceptada_at is null
             from public.end_customers where id = '00000000-0000-0000-0000-00000000a003'),
  true, 'la anonimización escribió deleted_at y limpió la política');

-- ---------------------------------------------------------------------------
-- Aislamiento entre dos negocios con los roles reales
-- ---------------------------------------------------------------------------
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000089a1',
  $$with u as (update public.end_customers set name = 'hack' where id = '00000000-0000-0000-0000-00000000b001' returning 1) select count(*)::text from u$$),
  '0', 'bot_service del negocio A no modifica fichas de B');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000089a1',
  $$with u as (update public.end_customers set name = 'hack', email = 'hack@ejemplo.com' where id = '00000000-0000-0000-0000-00000000b001' returning 1) select count(*)::text from u$$),
  '0', 'dashboard_service del negocio A no modifica fichas de B');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000089a1',
  $$insert into public.end_customers (tenant_id, name) values ('00000000-0000-0000-0000-0000000089b1', 'cruzada') returning 'ok'$$),
  'err 42501', 'dashboard_service del negocio A no inserta fichas en B');
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000089b1',
  $$select count(*)::text from public.end_customers where tenant_id = '00000000-0000-0000-0000-0000000089a1'$$),
  '0', 'bot_service del negocio B no ve fichas de A');
select is((select name || '|' || politica_version from public.end_customers where id = '00000000-0000-0000-0000-00000000b001'),
  'Beto|v7', 'la ficha de B quedó intacta tras los intentos desde A');

select * from finish();
rollback;
