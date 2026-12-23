-- Cierra las sesiones de Supabase Auth (y sus refresh tokens) de un owner cuyo segundo factor se resetea.
--
--   El reset del TOTP deja al owner sin autenticador; una sesión que ya estaba abierta (quizá en manos de quien
--   tiene el celular perdido) seguiría viva hasta su vencimiento. Esta función la cierra: borra `auth.sessions`
--   del usuario y, en cascada, sus `auth.refresh_tokens`; el refresh con el token viejo devuelve 401.
--   platform_admin no tiene acceso al schema auth, por eso va por SECURITY DEFINER.
--
-- Autorización (session_user, no se puede esquivar con SET ROLE):
--   solo platform_admin, y solo sobre la cuenta de un owner de algún negocio: no sirve para cerrar la sesión
--   de un admin de plataforma ni de staff.
-- Devuelve cuántas sesiones cerró (0 si no tenía: repetirlo es inocuo). EXECUTE solo para platform_admin.

create function public.revoke_user_sessions(p_auth_user_id uuid)
returns integer
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_cerradas integer;
begin
  if session_user <> 'platform_admin' then
    raise exception 'rol no autorizado para revoke_user_sessions: %', session_user
      using errcode = 'insufficient_privilege';
  end if;
  if p_auth_user_id is null then
    raise exception 'p_auth_user_id es obligatorio' using errcode = 'null_value_not_allowed';
  end if;
  if not exists (
    select 1 from public.tenant_users tu where tu.auth_user_id = p_auth_user_id and tu.is_owner
  ) then
    raise exception 'la cuenta no es la de un owner' using errcode = 'insufficient_privilege';
  end if;

  delete from auth.sessions where user_id = p_auth_user_id;
  get diagnostics v_cerradas = row_count;
  -- Refresh tokens sin sesión (formato anterior de GoTrue): también se van.
  delete from auth.refresh_tokens where user_id = p_auth_user_id::text;
  return v_cerradas;
end
$$;

revoke all on function public.revoke_user_sessions(uuid) from public, anon, authenticated, service_role;
grant execute on function public.revoke_user_sessions(uuid) to platform_admin;
