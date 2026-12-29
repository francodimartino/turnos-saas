-- La purga de un negocio no toca las cuentas que pertenecen a otros (una misma cuenta puede ser staff de varios).
--
-- Sin este cambio, el job borraría en Auth toda cuenta del negocio purgado, y la FK de tenant_users (on delete set
-- null) la desvincularía también de sus otros negocios.
--
--   * unlink_platform_admin_accounts (mismo nombre y firma, para no cambiar el contrato del job) desvincula del negocio
--     en purga (auth_user_id a null) toda cuenta que sea de un platform_admin O tenga otra fila de tenant_users en un
--     negocio que no esté purged (activo, suspendido, dado de baja o en purga; con la pertenencia activa, desactivada o
--     sin aceptar), y devuelve esas cuentas para que el job no las borre. No toca ninguna fila de otros negocios. Toma
--     un lock de transacción por cuenta (el mismo de cuenta_tiene_otro_negocio): sin él, dos purgas simultáneas de dos
--     negocios que comparten una cuenta la omitirían las dos y quedaría huérfana. Llamarla de nuevo desvincula y
--     devuelve las cuentas que pasaron a estar compartidas desde la llamada anterior.
--   * purge_tenant_data anula además tenant_users.display_name (dato personal) de todo el negocio. El resto es igual a
--     la versión de 20260103004480.
--
-- mark_tenant_purged no cambia: sigue rechazando el cierre si queda una cuenta vinculada al negocio.
--
-- No es destructiva: solo redefine dos funciones; `create or replace` conserva dueño y grants (EXECUTE solo para
-- purge_job) y repite las cláusulas `set`, que si no se perderían. Cómo volver atrás: volver a crear con
-- `create or replace` las funciones como en 20260103002500 y 20260103004480, con
-- application_name = 'cruza_negocios:purga'.

create or replace function public.unlink_platform_admin_accounts(p_tenant_id uuid)
returns setof uuid
language plpgsql
volatile
security definer
set search_path = ''
set application_name = 'cruza_negocios:purga'
as $$
declare
  v_status text;
  v_cuenta uuid;
begin
  select t.status into v_status from public.tenants t where t.id = p_tenant_id for update;
  if not found then
    raise exception 'tenant inexistente' using errcode = 'no_data_found';
  end if;
  if v_status <> 'purging' then
    raise exception 'operacion rechazada: el tenant no esta en purga' using errcode = 'check_violation';
  end if;

  -- un lock por cuenta, en orden para que dos purgas no se traben entre sí; la consulta que sigue ya ve lo que haya
  -- confirmado quien lo tenía antes
  for v_cuenta in
    select tu.auth_user_id from public.tenant_users tu
     where tu.tenant_id = p_tenant_id and tu.auth_user_id is not null
     order by tu.auth_user_id
  loop
    perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('cuenta_staff:' || v_cuenta::text, 0));
  end loop;

  return query
    with compartidas as (
      select tu.id, tu.auth_user_id as cuenta
        from public.tenant_users tu
       where tu.tenant_id = p_tenant_id
         and tu.auth_user_id is not null
         and (exists (select 1 from public.platform_admins pa where pa.auth_user_id = tu.auth_user_id)
              or exists (select 1
                           from public.tenant_users otra
                           join public.tenants t on t.id = otra.tenant_id
                          where otra.auth_user_id = tu.auth_user_id
                            and otra.tenant_id <> p_tenant_id
                            and t.status <> 'purged'))
    ),
    desvinculadas as (
      update public.tenant_users tu set auth_user_id = null
        from compartidas c
       where tu.id = c.id
      returning c.id, c.cuenta
    )
    select d.cuenta from desvinculadas d order by d.id;
end
$$;

-- ---------------------------------------------------------------------------
-- Purga de datos: además anula el nombre por negocio
-- ---------------------------------------------------------------------------
create or replace function public.purge_tenant_data(p_tenant_id uuid)
returns table (auth_user_id uuid, logo_ruta text)
language plpgsql
security definer
set search_path = ''
set application_name = 'cruza_negocios:purga'
as $$
declare
  c_nombre_anonimo constant text := 'Profesional anonimizado';
  v_status text;
  v_actor_id uuid := nullif(current_setting('app.current_actor_id', true), '')::uuid;
  v_id uuid;
  v_n integer;
  v_profesionales integer;
  v_secret_ids uuid[];
  v_emails integer;
  v_outbox integer;
  v_sesiones integer;
  v_codigos integer;
  v_avisos_config integer;
  v_slugs integer;
  v_logo text;
begin
  -- el lock evita que una reactivación concurrente cruce la validación
  select t.status into v_status from public.tenants t where t.id = p_tenant_id for update;
  if not found then
    raise exception 'tenant inexistente' using errcode = 'no_data_found';
  end if;
  if v_status = 'inactive' then
    -- valida inactive + gracia vencida bajo lock y pasa a purging (o rechaza): desde acá no se puede reactivar
    perform public.begin_tenant_purge(p_tenant_id);
  elsif v_status <> 'purging' then
    raise exception 'purga rechazada: el tenant no está inactive ni en purga' using errcode = 'check_violation';
  end if;

  -- 1) end_customers (anonymize_end_customer_core con actor system, como session_user = purge_job)
  --    y el nombre de los professionals del tenant
  v_n := 0;
  for v_id in
    select ec.id from public.end_customers ec
     where ec.tenant_id = p_tenant_id and ec.deleted_at is null
     order by ec.id
  loop
    perform public.anonymize_end_customer_core(v_id, 'system', v_actor_id);
    v_n := v_n + 1;
  end loop;

  -- avisos del outbox que pudieran quedar (p. ej. de un end_customer ya anonimizado antes): se borran todos
  delete from public.notification_outbox o where o.tenant_id = p_tenant_id;
  get diagnostics v_outbox = row_count;

  -- canales que pudieran quedar (de una ficha ya anonimizada antes): se borran todos
  delete from public.canales_cliente cc where cc.tenant_id = p_tenant_id;

  -- sesiones y códigos de la web (los códigos solo guardan hashes y no siempre se ligan a una ficha), la
  -- configuración de avisos al negocio y los slugs anteriores: no queda ninguna fila del tenant
  delete from public.sesiones_web sw where sw.tenant_id = p_tenant_id;
  get diagnostics v_sesiones = row_count;
  delete from public.codigos_web cw where cw.tenant_id = p_tenant_id;
  get diagnostics v_codigos = row_count;
  delete from public.avisos_negocio_config anc where anc.tenant_id = p_tenant_id;
  get diagnostics v_avisos_config = row_count;
  delete from public.slugs_anteriores sa where sa.tenant_id = p_tenant_id;
  get diagnostics v_slugs = row_count;

  -- ruta del logo en Storage: se devuelve para que el job borre el archivo. La purga no la quita de settings, así
  -- que si el job se interrumpe antes de borrar el archivo, la corrida siguiente la vuelve a recibir
  select t.settings ->> 'logo_ruta' into v_logo from public.tenants t where t.id = p_tenant_id;

  update public.professionals p
     set name = c_nombre_anonimo
   where p.tenant_id = p_tenant_id and p.name <> c_nombre_anonimo;
  get diagnostics v_profesionales = row_count;

  perform public.audit_log_append(p_tenant_id, 'system', v_actor_id, 'tenant_purge_step', 'tenants', p_tenant_id,
    jsonb_build_object('step', 'anonymize_end_customers', 'count', v_n,
                       'professionals_anonymized', v_profesionales,
                       'outbox_deleted', v_outbox,
                       'sesiones_web_deleted', v_sesiones, 'codigos_web_deleted', v_codigos,
                       'avisos_negocio_config_deleted', v_avisos_config, 'slugs_anteriores_deleted', v_slugs,
                       'logo_pendiente_de_borrar', v_logo is not null));

  -- 2) sesiones del bot que quedaron (de personas sin end_customer: su identificador es el teléfono)
  delete from public.bot_sessions bs where bs.tenant_id = p_tenant_id;
  get diagnostics v_n = row_count;
  perform public.audit_log_append(p_tenant_id, 'system', v_actor_id, 'tenant_purge_step', 'tenants', p_tenant_id,
    jsonb_build_object('step', 'delete_bot_sessions', 'count', v_n));

  -- 3) secrets de Vault de todas sus integraciones: las credenciales quedan inválidas
  select coalesce(array_agg(ti.secret_id), '{}'::uuid[]) into v_secret_ids
    from public.tenant_integrations ti
   where ti.tenant_id = p_tenant_id and ti.secret_id is not null;
  delete from vault.secrets s where s.id = any (v_secret_ids);
  get diagnostics v_n = row_count;
  update public.tenant_integrations ti set secret_id = null
   where ti.tenant_id = p_tenant_id and ti.secret_id is not null;
  perform public.audit_log_append(p_tenant_id, 'system', v_actor_id, 'tenant_purge_step', 'tenants', p_tenant_id,
    jsonb_build_object('step', 'delete_vault_secrets', 'count', v_n));

  -- 4) cuentas de Auth a eliminar por el job (la fila de tenant_users sobrevive con auth_user_id null)
  select count(*) into v_n
    from public.tenant_users tu
   where tu.tenant_id = p_tenant_id and tu.auth_user_id is not null;
  -- y el email y nombre de invitación pendiente (PII) de los que nunca vincularon cuenta
  update public.tenant_users tu set pending_invite_email = null, pending_invite_name = null
   where tu.tenant_id = p_tenant_id
     and (tu.pending_invite_email is not null or tu.pending_invite_name is not null);
  get diagnostics v_emails = row_count;
  -- y el nombre de la persona en este negocio, tenga o no cuenta
  update public.tenant_users tu set display_name = null
   where tu.tenant_id = p_tenant_id and tu.display_name is not null;
  perform public.audit_log_append(p_tenant_id, 'system', v_actor_id, 'tenant_purge_step', 'tenants', p_tenant_id,
    jsonb_build_object('step', 'collect_auth_users', 'count', v_n, 'pending_invite_emails_cleared', v_emails));

  -- una fila por cuenta de Auth, todas con la ruta del logo; si no hay cuentas pero sí logo, una única fila con la
  -- cuenta en null (quien consume el resultado ignora las cuentas nulas)
  return query
    select tu.auth_user_id, v_logo
      from public.tenant_users tu
     where tu.tenant_id = p_tenant_id and tu.auth_user_id is not null
     order by tu.id;
  if not found and v_logo is not null then
    return query select null::uuid, v_logo;
  end if;
end
$$;
