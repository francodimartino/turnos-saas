-- Auth Hook: el JWT deja de elegir un negocio.
--
-- Una misma cuenta puede pertenecer a varios negocios (migración `20260103005400`), así que el token, que es de la
-- cuenta, ya no lleva `tenant_id`: el negocio activo lo declara cada request y el backend lo valida en vivo. Claims:
--   * `tiene_negocio`: hay al menos una pertenencia activa y aceptada en un negocio `active`.
--   * `is_owner`: es owner en alguna pertenencia activa y aceptada. No mira el estado del negocio: lo usa la exigencia
--     de `aal2` de la cuenta, y suspender un negocio no puede relajarla en los demás.
--   * `is_platform_admin` y `has_mfa`, sin cambios.
-- Ningún claim sale NULL. Un `tenant_id` que venga en el evento se descarta.
--
-- El hook corre como `supabase_auth_admin` y es SECURITY DEFINER. Lee todas las pertenencias de la cuenta, o sea que
-- cruza negocios: `create or replace` reemplaza la configuración de la función y por eso se vuelve a declarar su
-- capacidad (`cruza_negocios:resolucion`, la que fija la migración de FORCE RLS).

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
  v_tiene_negocio boolean;
  v_is_owner boolean;
begin
  select coalesce(bool_or(t.status = 'active'), false), coalesce(bool_or(tu.is_owner), false)
    into v_tiene_negocio, v_is_owner
    from public.tenant_users tu
    join public.tenants t on t.id = tu.tenant_id
   where tu.auth_user_id = v_user and tu.is_active and tu.aceptada_at is not null;

  return jsonb_set(
    event,
    '{claims}',
    (coalesce(event -> 'claims', '{}'::jsonb) - 'tenant_id') || jsonb_build_object(
      'tiene_negocio', v_tiene_negocio,
      'is_owner', v_is_owner,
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
