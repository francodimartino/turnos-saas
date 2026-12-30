-- end_customers sin las columnas viejas del canal: estructura, grants exactos y permisos de las funciones recreadas.
-- El comportamiento (anonimizar, unir, liberar, recontacto) está en los tests de cada función.
begin;
select plan(17);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['bot_service', 'dashboard_service', 'platform_admin_readonly', 'web_reservas'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

-- Estructura
select hasnt_column('public', 'end_customers', 'channel', 'end_customers no tiene channel');  -- 1
select hasnt_column('public', 'end_customers', 'channel_user_id', 'end_customers no tiene channel_user_id');  -- 2
select is(  -- 3
  (select string_agg(attname::text, ',' order by attname) from pg_attribute
    where attrelid = 'public.end_customers'::regclass and attnum > 0 and not attisdropped),
  'channel_user_hash,created_at,deleted_at,email,email_alias,extra_data,id,name,notas,phone,politica_aceptada_at,politica_version,telefono_confiable,tenant_id',
  'las columnas de end_customers son exactamente estas');
select has_index('public', 'end_customers', 'end_customers_tenant_hash_idx',  -- 4
  'el recontacto busca el pseudónimo por (tenant_id, channel_user_hash)');
select is((select count(*)::int from pg_constraint  -- 5
            where conrelid = 'public.end_customers'::regclass
              and pg_get_constraintdef(oid) ~ '\mchannel(_user_id)?\M'), 0,
  'ninguna restricción de end_customers nombra el canal viejo');
select is((select count(*)::int from pg_constraint  -- 6
            where conrelid = 'public.canales_cliente'::regclass and contype = 'u'
              and pg_get_constraintdef(oid) = 'UNIQUE (tenant_id, canal, identificador)'), 1,
  'la unicidad (tenant, canal, identificador) es la de canales_cliente');
select hasnt_function('public', 'reflejar_canal_en_end_customer', 'ya no existe la función que copiaba el canal');  -- 7
select is((select count(*)::int from pg_trigger where tgname = 'canales_cliente_reflejar_en_end_customer'), 0,  -- 8
  'ya no existe el trigger que copiaba el canal');

-- bot_sessions conserva sus columnas
select has_column('public', 'bot_sessions', 'channel', 'bot_sessions conserva channel');  -- 9
select has_column('public', 'bot_sessions', 'channel_user_id', 'bot_sessions conserva channel_user_id');  -- 10

-- Grants exactos sobre las columnas de end_customers
select is(  -- 11
  (select string_agg(x.rol || ':' || x.priv || ':' || x.col, ',' order by x.rol, x.priv, x.col) from (
     select r.rol, p.priv, a.attname::text as col
       from unnest(array['bot_service', 'dashboard_service', 'platform_admin_readonly']) as r(rol)
      cross join unnest(array['SELECT', 'INSERT', 'UPDATE']) as p(priv)
      cross join pg_attribute a
      where a.attrelid = 'public.end_customers'::regclass and a.attnum > 0 and not a.attisdropped
        and has_column_privilege(r.rol, a.attrelid, a.attnum, p.priv)
  ) x),
  (select string_agg(r || ':' || p || ':' || c, ',' order by r, p, c) from (
     select r, 'SELECT' as p, c
       from unnest(array['bot_service', 'dashboard_service', 'platform_admin_readonly']) as r
      cross join unnest(array['channel_user_hash', 'created_at', 'deleted_at', 'email', 'email_alias', 'extra_data', 'id', 'name',
                              'phone', 'politica_aceptada_at', 'politica_version', 'telefono_confiable',
                              'tenant_id']) as c
     union all
     select r, 'SELECT', 'notas' from unnest(array['dashboard_service', 'platform_admin_readonly']) as r
     union all
     select 'bot_service', 'INSERT', c from unnest(array['phone', 'tenant_id']) as c
     union all
     select 'bot_service', 'UPDATE', c from unnest(array['name', 'phone']) as c
     union all
     select 'dashboard_service', 'INSERT', c
       from unnest(array['email', 'extra_data', 'name', 'notas', 'phone', 'tenant_id']) as c
     union all
     select 'dashboard_service', 'UPDATE', c from unnest(array['email', 'extra_data', 'name', 'notas', 'phone']) as c
  ) y),
  'grants exactos de bot_service, dashboard_service y platform_admin_readonly sobre end_customers');
select is(  -- 12
  (select string_agg(x.priv || ':' || x.col, ',' order by x.priv, x.col) from (
     select p.priv, a.attname::text as col
       from unnest(array['SELECT', 'INSERT', 'UPDATE']) as p(priv)
      cross join pg_attribute a
      where a.attrelid = 'public.end_customers'::regclass and a.attnum > 0 and not a.attisdropped
        and has_column_privilege('web_reservas', a.attrelid, a.attnum, p.priv)
  ) x),
  (select string_agg(e, ',' order by e) from unnest(array[
     'SELECT:id', 'SELECT:tenant_id', 'SELECT:name', 'SELECT:phone', 'SELECT:email', 'SELECT:email_alias', 'SELECT:created_at',
     'SELECT:deleted_at', 'SELECT:politica_version', 'SELECT:politica_aceptada_at',
     'INSERT:tenant_id', 'INSERT:name', 'INSERT:phone', 'INSERT:email', 'INSERT:politica_version',
     'INSERT:politica_aceptada_at',
     'UPDATE:name', 'UPDATE:phone', 'UPDATE:email', 'UPDATE:politica_version', 'UPDATE:politica_aceptada_at'
  ]) as e),
  'grants exactos de web_reservas sobre end_customers (sin el pseudónimo)');

-- EXECUTE de las funciones recreadas: los mismos de antes
select is(  -- 13
  (select string_agg(r, ',' order by r) from unnest(array['bot_service', 'dashboard_service', 'web_reservas',
     'platform_admin', 'platform_admin_readonly', 'purge_job', 'scheduler_job', 'enviador', 'anon', 'authenticated',
     'service_role']) r
    where has_function_privilege(r, 'public.release_expired_pending_overlaps(uuid, tstzrange)', 'execute')),
  'bot_service,dashboard_service,web_reservas', 'release_expired_pending_overlaps: mismos roles que antes');
select is(  -- 14
  (select string_agg(r, ',' order by r) from unnest(array['bot_service', 'dashboard_service', 'web_reservas',
     'platform_admin', 'platform_admin_readonly', 'purge_job', 'scheduler_job', 'enviador', 'anon', 'authenticated',
     'service_role']) r
    where has_function_privilege(r, 'public.find_dormant_end_customer(text, text)', 'execute')),
  'bot_service', 'find_dormant_end_customer: solo bot_service');
select is(  -- 15
  (select string_agg(r, ',' order by r) from unnest(array['bot_service', 'dashboard_service', 'web_reservas',
     'platform_admin', 'platform_admin_readonly', 'purge_job', 'scheduler_job', 'enviador', 'anon', 'authenticated',
     'service_role']) r
    where has_function_privilege(r, 'public.reactivate_end_customer(uuid, text, text)', 'execute')),
  'bot_service', 'reactivate_end_customer: solo bot_service');
select is(  -- 16
  (select string_agg(r, ',' order by r) from unnest(array['bot_service', 'dashboard_service', 'web_reservas',
     'platform_admin', 'platform_admin_readonly', 'purge_job', 'scheduler_job', 'enviador', 'anon', 'authenticated',
     'service_role']) r
    where has_function_privilege(r, 'public.anonymize_end_customer_core(uuid, text, uuid)', 'execute')
       or has_function_privilege(r, 'public.unir_end_customers_core(uuid, uuid, text, uuid)', 'execute')),
  null, 'las funciones internas de anonimizar y unir no las ejecuta ningún rol de aplicación');
select hasnt_function('public', 'reclamar_avisos_telegram', 'reclamar_avisos_telegram ya no existe');  -- 17

select * from finish();
rollback;
