-- Funciones de cuenta para "la misma cuenta en varios negocios". La RLS impide ver las filas de otros negocios, así
-- que lo que es propio de la CUENTA (y no de un negocio) va por funciones SECURITY DEFINER con la capacidad
-- `resolucion` (docs/force-rls.md), que solo abre lectura:
--
--   * listar_negocios_de_cuenta(): los negocios de la cuenta que figura en app.current_actor_id (nunca de un
--     parámetro). Solo pertenencias aceptadas y activas de negocios activos; no devuelve nada de los demás integrantes.
--   * buscar_cuenta_por_email(email): el id de la cuenta de Auth de un email (sin distinguir mayúsculas) o null. Las
--     cuentas de SSO no cuentan: Auth solo garantiza el email único entre las demás.
--   * aceptar_pertenencia(tenant_user_id): pone aceptada_at = now() si la fila es de la cuenta del actor, está
--     pendiente y activa, y el negocio está activo. Devuelve una fila (tenant_id, aceptada_ahora) si la pertenencia
--     queda aceptada (aceptada_ahora = false si ya lo estaba) y ninguna si no corresponde: una fila ajena no se
--     distingue de una inexistente. La escritura no usa ninguna capacidad de cruce: fija el contexto del negocio de la
--     fila solo mientras escribe y lo deja como estaba, así la policy tenant_isolation la limita a ese negocio.
--
-- Una pertenencia sin aceptar (aceptada_at null) no da acceso.
--
-- get_tenant_staff_identity pasa a devolver como nombre coalesce(display_name, full_name de Auth, nombre de la
-- invitación pendiente), y sigue devolviendo solo el staff del negocio pedido. Su consulta se mueve a
-- identidad_staff_de_tenant (función común, sin EXECUTE para ningún rol: solo la alcanza la definer, que valida al
-- llamador), para poder probarla en pgTAP, donde session_user no es un rol de la aplicación.
--
-- No es destructiva: no borra ni modifica datos ni columnas. Cómo volver atrás:
--   drop function public.listar_negocios_de_cuenta();
--   drop function public.buscar_cuenta_por_email(text);
--   drop function public.aceptar_pertenencia(uuid);
--   volver a crear get_tenant_staff_identity como en 20260103000800 y drop function
--   public.identidad_staff_de_tenant(uuid).

create function public.listar_negocios_de_cuenta()
returns table (tenant_id uuid, nombre text, is_owner boolean)
language sql
stable
security definer
set search_path = ''
set application_name = 'cruza_negocios:resolucion'
as $$
  select t.id, t.name, tu.is_owner
    from public.tenant_users tu
    join public.tenants t on t.id = tu.tenant_id
   where tu.auth_user_id = nullif(current_setting('app.current_actor_id', true), '')::uuid
     and tu.is_active
     and tu.aceptada_at is not null
     and t.status = 'active'
   order by t.name, t.id
$$;

revoke all on function public.listar_negocios_de_cuenta() from public, anon, authenticated, service_role;
grant execute on function public.listar_negocios_de_cuenta() to dashboard_service;

create function public.buscar_cuenta_por_email(p_email text)
returns uuid
language sql
stable
security definer
set search_path = ''
set application_name = 'cruza_negocios:resolucion'
as $$
  select au.id
    from auth.users au
   where pg_catalog.lower(au.email) = pg_catalog.lower(p_email)
     and not au.is_sso_user
   order by au.created_at, au.id
   limit 1
$$;

revoke all on function public.buscar_cuenta_por_email(text) from public, anon, authenticated, service_role;
grant execute on function public.buscar_cuenta_por_email(text) to dashboard_service, platform_admin;

create function public.aceptar_pertenencia(p_tenant_user_id uuid)
returns table (tenant_id uuid, aceptada_ahora boolean)
language plpgsql
volatile
security definer
set search_path = ''
set application_name = 'cruza_negocios:resolucion'
as $$
#variable_conflict use_column
declare
  v_actor uuid := nullif(current_setting('app.current_actor_id', true), '')::uuid;
  v_previo text := current_setting('app.current_tenant_id', true);
  v_tenant uuid;
  v_filas bigint;
begin
  select tu.tenant_id into v_tenant
    from public.tenant_users tu
    join public.tenants t on t.id = tu.tenant_id
   where tu.id = p_tenant_user_id
     and tu.auth_user_id = v_actor
     and tu.is_active
     and t.status = 'active';
  if v_tenant is null then
    return;
  end if;

  -- El contexto del negocio de la fila, solo mientras se escribe
  perform pg_catalog.set_config('app.current_tenant_id', v_tenant::text, true);
  update public.tenant_users tu
     set aceptada_at = pg_catalog.now()
   where tu.id = p_tenant_user_id
     and tu.auth_user_id = v_actor
     and tu.is_active
     and tu.aceptada_at is null;
  get diagnostics v_filas = row_count;
  -- Sin filas escritas solo vale si ya estaba aceptada: otra transacción pudo cambiarla después de la lectura
  if v_filas = 0 then
    perform 1
       from public.tenant_users tu
      where tu.id = p_tenant_user_id
        and tu.auth_user_id = v_actor
        and tu.is_active
        and tu.aceptada_at is not null;
    if not found then
      v_tenant := null;
    end if;
  end if;
  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);

  if v_tenant is null then
    return;
  end if;
  return query select v_tenant, v_filas > 0;
end
$$;

revoke all on function public.aceptar_pertenencia(uuid) from public, anon, authenticated, service_role;
grant execute on function public.aceptar_pertenencia(uuid) to dashboard_service;

-- ---------------------------------------------------------------------------
-- Identidad del staff: el nombre de la persona en ESE negocio
-- ---------------------------------------------------------------------------
create function public.identidad_staff_de_tenant(p_tenant_id uuid)
returns table (tenant_user_id uuid, email text, nombre text)
language sql
stable
set search_path = ''
as $$
  select tu.id,
         coalesce(au.email::text, tu.pending_invite_email),
         coalesce(tu.display_name, au.raw_user_meta_data ->> 'full_name', tu.pending_invite_name)
    from public.tenant_users tu
    left join auth.users au on au.id = tu.auth_user_id
   where tu.tenant_id = p_tenant_id
   order by tu.created_at, tu.id
$$;

revoke all on function public.identidad_staff_de_tenant(uuid) from public, anon, authenticated, service_role;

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
    null;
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

revoke all on function public.get_tenant_staff_identity(uuid)
  from public, anon, authenticated, service_role;
grant execute on function public.get_tenant_staff_identity(uuid)
  to dashboard_service, platform_admin;
