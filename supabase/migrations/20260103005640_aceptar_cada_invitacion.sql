-- Cada negocio es ajeno a los otros: cada invitación se acepta por separado (ARCHITECTURE.md §2.9).
--
--   * aceptar_pertenencias_al_confirmar_email: al confirmar el email solo se acepta la pertenencia de la cuenta que
--     tiene UNA sola vigente (activa y de un negocio que no está dado de baja). Con más de una no se sabe qué enlace
--     se usó: el del email no nombra el negocio, el disparador solo ve la fila de auth.users y el de recuperar la
--     contraseña también confirma. No se acepta ninguna y la persona acepta cada una con su sesión. Las dadas de baja
--     no cuentan ni se aceptan.
--   * listar_invitaciones_de_cuenta(): las invitaciones que la cuenta del actor puede aceptar (pendiente, activa y de
--     un negocio activo), con el nombre del negocio. Es como la persona las encuentra sin el enlace del email.
--   * dashboard_service puede insertar pending_invite_email: invitar un email que el negocio no conoce, de alguien que
--     ya tiene una fila en él, crea una invitación sin cuenta que se ve igual que la de cualquier email nuevo. Una
--     policy restrictiva limita ese INSERT a filas sin cuenta, sin rol de owner y pendientes; no hay SELECT ni UPDATE.
--
-- No es destructiva: no modifica datos ni columnas; las aceptaciones ya hechas siguen como están. Cómo volver atrás:
-- volver a crear con `create or replace` aceptar_pertenencias_al_confirmar_email como en 20260103005490;
-- drop function public.listar_invitaciones_de_cuenta();
-- revoke insert (pending_invite_email) on public.tenant_users from dashboard_service;
-- drop policy invitacion_sin_cuenta_pendiente on public.tenant_users;

create or replace function public.aceptar_pertenencias_al_confirmar_email()
returns trigger
language plpgsql
volatile
security definer
set search_path = ''
set application_name = 'cruza_negocios:resolucion'
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
  v_total bigint;
  v_tenant uuid;
begin
  select pg_catalog.count(*) into v_total
    from public.tenant_users tu
    join public.tenants t on t.id = tu.tenant_id
   where tu.auth_user_id = new.id and tu.is_active and t.status in ('active', 'suspended');
  if v_total <> 1 then
    return new;
  end if;
  select tu.tenant_id into v_tenant
    from public.tenant_users tu
    join public.tenants t on t.id = tu.tenant_id
   where tu.auth_user_id = new.id and tu.is_active and t.status in ('active', 'suspended') and tu.aceptada_at is null;
  if v_tenant is null then
    return new;
  end if;
  perform pg_catalog.set_config('app.current_tenant_id', v_tenant::text, true);
  update public.tenant_users tu
     set aceptada_at = pg_catalog.now()
   where tu.tenant_id = v_tenant and tu.auth_user_id = new.id and tu.is_active and tu.aceptada_at is null;
  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  return new;
end
$$;

revoke all on function public.aceptar_pertenencias_al_confirmar_email()
  from public, anon, authenticated, service_role;

create function public.listar_invitaciones_de_cuenta()
returns table (tenant_user_id uuid, nombre text)
language sql
stable
security definer
set search_path = ''
set application_name = 'cruza_negocios:resolucion'
as $$
  select tu.id, t.name
    from public.tenant_users tu
    join public.tenants t on t.id = tu.tenant_id
   where tu.auth_user_id = nullif(current_setting('app.current_actor_id', true), '')::uuid
     and tu.is_active
     and tu.aceptada_at is null
     and t.status = 'active'
   order by t.name, tu.id
$$;

revoke all on function public.listar_invitaciones_de_cuenta() from public, anon, authenticated, service_role;
grant execute on function public.listar_invitaciones_de_cuenta() to dashboard_service;

grant insert (pending_invite_email) on public.tenant_users to dashboard_service;

create policy invitacion_sin_cuenta_pendiente on public.tenant_users
  as restrictive for insert to dashboard_service
  with check (pending_invite_email is null or (auth_user_id is null and not is_owner and aceptada_at is null));
