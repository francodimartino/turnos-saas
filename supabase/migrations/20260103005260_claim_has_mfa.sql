-- Auth Hook: claim `has_mfa`.
--
-- `has_mfa` es verdadero cuando la cuenta tiene un factor MFA verificado. Los backends lo usan para exigir una sesión
-- `aal2` a esa cuenta aunque no sea owner ni administradora: sin él, quien tiene la contraseña de alguien que enroló un
-- TOTP entraría con una sesión `aal1` (solo contraseña). Un token emitido antes de esta migración no trae el claim y se
-- trata como "sin factor"; vive a lo sumo lo que dure el token de acceso.
--
-- El hook corre como `supabase_auth_admin` y es SECURITY DEFINER: lee `auth.mfa_factors` con los permisos del dueño.
-- `create or replace` reemplaza la configuración de la función: se vuelve a declarar su capacidad de cruce de negocios
-- (`cruza_negocios:resolucion`, la que fija la migración de FORCE RLS), que si no se perdería.

create or replace function public.custom_access_token_hook(event jsonb)
returns jsonb
language plpgsql
stable
security definer
set search_path = ''
set application_name = 'cruza_negocios:resolucion'
as $$
declare
  v_user uuid := (event ->> 'user_id')::uuid;
  v_tenant_id uuid;
  v_is_owner boolean;
begin
  select tu.tenant_id, tu.is_owner
    into v_tenant_id, v_is_owner
    from public.tenant_users tu
   where tu.auth_user_id = v_user and tu.is_active;

  return jsonb_set(
    event,
    '{claims}',
    coalesce(event -> 'claims', '{}'::jsonb) || jsonb_build_object(
      'tenant_id', v_tenant_id,
      'is_owner', coalesce(v_is_owner, false),
      'is_platform_admin', exists (select 1 from public.platform_admins pa where pa.auth_user_id = v_user),
      'has_mfa', exists (
        select 1 from auth.mfa_factors mf where mf.user_id = v_user and mf.status = 'verified'
      )
    )
  );
end
$$;

revoke all on function public.custom_access_token_hook(jsonb) from public, anon, authenticated, service_role;
grant execute on function public.custom_access_token_hook(jsonb) to supabase_auth_admin;
