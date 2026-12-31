-- Cada negocio es ajeno a los otros: el email y el nombre actuales de la cuenta (auth.users) solo los ve un negocio
-- de quien aceptó la pertenencia y sigue activo. De una invitación sin aceptar o de una persona dada de baja ve lo que
-- él mismo cargó o ya conocía, aunque la persona haya cambiado después sus datos desde otro negocio.
--
--   * tenant_users.identidad_congelada: la baja congela la identidad. Desde ahí el negocio ve solo lo conocido, aunque
--     la reactive; se descongela únicamente con una aceptación nueva de la persona (aceptada_at cambia a otro valor) sobre
--     una pertenencia activa.
--   * tenant_users.email_conocido y nombre_conocido (text, null): lo que este negocio conoce de la persona. Sin grants
--     nuevos: el panel del negocio no las lee ni las escribe (platform_admin las alcanza por su permiso de tabla). Las
--     completa el disparador tenant_users_conocer_identidad (SECURITY DEFINER, porque lee auth.users y el rol del panel
--     no puede): al vincular la cuenta, el email (la cuenta se buscó
--     o se creó con el que cargó el negocio); al dar de baja a quien había aceptado, el email y el nombre que el
--     negocio estaba viendo. Congelada, no los pisa.
--   * identidad_staff_de_tenant (la vista de un negocio) devuelve los datos de la cuenta solo con la pertenencia
--     aceptada, activa y sin congelar; si no, display_name, lo conocido o lo guardado en la invitación. Nunca raw_user_meta_data.
--   * get_tenant_staff_identity: igual para dashboard_service; platform_admin (soporte de la plataforma) sigue viendo
--     los datos actuales de la cuenta.
--   * purge_tenant_data anula además las dos columnas (dato personal). El resto es igual a la versión de
--     20260103005430.
--
-- Filas que ya existen: las dadas de baja quedan congeladas. Solo se completa el email de las cuentas que nunca confirmaron (no pudieron entrar, así que no
-- cambiaron el que se cargó). De las demás sin aceptar o dadas de baja no se sabe qué conocía el negocio: quedan en
-- null y el panel las muestra sin email.
--
-- No es destructiva. Cómo volver atrás: drop trigger tenant_users_conocer_identidad on public.tenant_users; drop
-- function public.tenant_users_conocer_identidad(); volver a crear con `create or replace`
-- identidad_staff_de_tenant y get_tenant_staff_identity como en 20260103005420 y purge_tenant_data como en
-- 20260103005430; alter table public.tenant_users drop column email_conocido, drop column nombre_conocido,
-- drop column identidad_congelada.

alter table public.tenant_users
  add column email_conocido text null,
  add column nombre_conocido text null,
  add column identidad_congelada boolean not null default false;

create function public.tenant_users_conocer_identidad()
returns trigger
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_email text;
  v_nombre text;
begin
  if tg_op = 'UPDATE' then
    -- La baja congela. Lo que se ve se guarda solo si no estaba ya congelada: reactivar y volver a dar de baja no lo pisa
    if old.is_active and not new.is_active then
      if not old.identidad_congelada and old.aceptada_at is not null and new.auth_user_id is not null then
        select au.email::text, au.raw_user_meta_data ->> 'full_name' into v_email, v_nombre
          from auth.users au where au.id = new.auth_user_id;
        new.email_conocido := v_email;
        new.nombre_conocido := v_nombre;
      end if;
      new.identidad_congelada := true;
    end if;
    -- Solo una aceptación nueva con la pertenencia activa descongela: confirmar la cuenta acepta también las dadas de
    -- baja (20260103005490), y esa aceptación no puede abrirle al negocio los datos actuales
    if new.is_active and new.aceptada_at is not null and new.aceptada_at is distinct from old.aceptada_at then
      new.identidad_congelada := false;
    end if;
    if old.auth_user_id is not distinct from new.auth_user_id then
      return new;
    end if;
  end if;
  -- al vincular la cuenta, salvo congelada
  if new.auth_user_id is not null and not new.identidad_congelada then
    select au.email::text into new.email_conocido from auth.users au where au.id = new.auth_user_id;
  end if;
  return new;
end
$$;

revoke all on function public.tenant_users_conocer_identidad()
  from public, anon, authenticated, service_role;

create trigger tenant_users_conocer_identidad
  before insert or update of auth_user_id, is_active, aceptada_at on public.tenant_users
  for each row execute function public.tenant_users_conocer_identidad();

-- Toca las filas de todos los negocios sin contexto: capacidad `purga` del dueño de la tabla (docs/force-rls.md).
select set_config('application_name', 'cruza_negocios:purga', true);
update public.tenant_users tu
   set email_conocido = au.email::text
  from auth.users au
 where au.id = tu.auth_user_id
   and au.email_confirmed_at is null;
update public.tenant_users set identidad_congelada = true where not is_active;
select set_config('application_name', '', true);

create or replace function public.identidad_staff_de_tenant(p_tenant_id uuid)
returns table (tenant_user_id uuid, email text, nombre text)
language sql
stable
set search_path = ''
as $$
  select tu.id,
         coalesce(au.email::text, tu.email_conocido, tu.pending_invite_email),
         coalesce(tu.display_name, au.raw_user_meta_data ->> 'full_name', tu.nombre_conocido, tu.pending_invite_name)
    from public.tenant_users tu
    -- sin pertenencia vigente no se lee la cuenta
    left join auth.users au on au.id = tu.auth_user_id and tu.is_active and tu.aceptada_at is not null
      and not tu.identidad_congelada
   where tu.tenant_id = p_tenant_id
   order by tu.created_at, tu.id
$$;

create or replace function public.get_tenant_staff_identity(p_tenant_id uuid)
returns table (tenant_user_id uuid, email text, nombre text)
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_caller_tenant uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
begin
  if session_user = 'platform_admin' then
    -- soporte de la plataforma: los datos actuales de la cuenta, sea cual sea el estado de la pertenencia
    return query
      select tu.id,
             coalesce(au.email::text, tu.pending_invite_email),
             coalesce(tu.display_name, au.raw_user_meta_data ->> 'full_name', tu.pending_invite_name)
        from public.tenant_users tu
        left join auth.users au on au.id = tu.auth_user_id
       where tu.tenant_id = p_tenant_id
       order by tu.created_at, tu.id;
    return;
  elsif session_user = 'dashboard_service' then
    if v_caller_tenant is null or v_caller_tenant is distinct from p_tenant_id then
      raise exception 'el tenant pedido no coincide con el contexto'
        using errcode = 'insufficient_privilege';
    end if;
  else
    raise exception 'rol no autorizado para get_tenant_staff_identity: %', session_user
      using errcode = 'insufficient_privilege';
  end if;

  return query select i.tenant_user_id, i.email, i.nombre from public.identidad_staff_de_tenant(p_tenant_id) i;
end
$$;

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
  -- y el nombre y lo que este negocio conocía de la persona, tenga o no cuenta
  update public.tenant_users tu set display_name = null, email_conocido = null, nombre_conocido = null
   where tu.tenant_id = p_tenant_id
     and (tu.display_name is not null or tu.email_conocido is not null or tu.nombre_conocido is not null);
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
