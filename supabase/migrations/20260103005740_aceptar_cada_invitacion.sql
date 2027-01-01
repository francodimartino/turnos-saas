-- Cada negocio es ajeno a los otros: cada invitación se acepta por separado (ARCHITECTURE.md §2.9).
--
--   * aceptar_pertenencias_al_confirmar_email: al confirmar el email solo se acepta la pertenencia de la cuenta que
--     tiene UNA sola vigente (activa y de un negocio que no está dado de baja). Con más de una no se sabe qué enlace
--     se usó: el del email no nombra el negocio, el disparador solo ve la fila de auth.users y el de recuperar la
--     contraseña también confirma. No se acepta ninguna y la persona acepta cada una con su sesión. Las dadas de baja
--     no cuentan ni se aceptan.
--   * listar_invitaciones_de_cuenta(): las invitaciones que la cuenta del actor puede aceptar (pendiente, activa y de
--     un negocio activo), con el nombre del negocio. Es como la persona las encuentra sin el enlace del email.
--   * La cuenta que ya tiene una fila en el negocio con otro email acepta además la invitación sin cuenta de su email
--     (confirmado): listar_invitaciones_de_cuenta() la muestra y aceptar_pertenencia() la vincula. La fila anterior,
--     pendiente o dada de baja, pierde la cuenta y queda como invitación sin cuenta al email que el negocio ya veía: se
--     sigue viendo igual. Si ya es parte activa de ese negocio, o su fila es de owner, no hay nada más que aceptar.
--     Mientras haya una invitación más nueva para el email actual, la lista no ofrece además la anterior.
--   * dashboard_service puede insertar pending_invite_email: invitar un email que el negocio no conoce, de alguien que
--     ya tiene una fila en él, crea una invitación sin cuenta que se ve igual que la de cualquier email nuevo. Una
--     policy restrictiva limita ese INSERT a filas sin cuenta, sin rol de owner y pendientes; no hay SELECT ni UPDATE.
--
-- No es destructiva: no modifica datos ni columnas; las aceptaciones ya hechas siguen como están. Cómo volver atrás:
-- volver a crear con `create or replace` aceptar_pertenencias_al_confirmar_email como en 20260103005490 y
-- aceptar_pertenencia como en 20260103005420;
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
  with actor as (
    select a.id,
           (select pg_catalog.lower(au.email::text) from auth.users au
             where au.id = a.id and au.email_confirmed_at is not null) as email
      from (select nullif(current_setting('app.current_actor_id', true), '')::uuid as id) a
  )
  select tu.id, t.name
    from actor a
    join public.tenant_users tu
      on (tu.auth_user_id = a.id
          -- la anterior no se ofrece junto a una más nueva para el email actual: elegirla perdería la nueva
          and (tu.is_owner or not exists (
                select 1 from public.tenant_users n
                 where n.tenant_id = tu.tenant_id and n.auth_user_id is null and not n.is_owner and n.is_active
                   and n.aceptada_at is null and pg_catalog.lower(n.pending_invite_email) = a.email
                   and n.created_at > tu.created_at)))
      or (tu.auth_user_id is null and not tu.is_owner
          and pg_catalog.lower(tu.pending_invite_email) = a.email
          and not exists (
                select 1 from public.tenant_users o
                 where o.tenant_id = tu.tenant_id and o.auth_user_id = a.id
                   and (o.is_owner or (o.is_active and o.aceptada_at is not null))))
    join public.tenants t on t.id = tu.tenant_id
   where tu.is_active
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

-- Igual que en 20260103005420, más la invitación sin cuenta del email de la cuenta.
create or replace function public.aceptar_pertenencia(p_tenant_user_id uuid)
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
  -- el mismo lock por cuenta que toma el alta: dos aceptaciones a la vez se ven una a la otra
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('cuenta_staff:' || v_actor::text, 0));
  select tu.tenant_id into v_tenant
    from public.tenant_users tu
    join public.tenants t on t.id = tu.tenant_id
   where tu.id = p_tenant_user_id
     and tu.auth_user_id = v_actor
     and tu.is_active
     and t.status = 'active';

  if v_tenant is null then
    select tu.tenant_id into v_tenant
      from public.tenant_users tu
      join public.tenants t on t.id = tu.tenant_id
      join auth.users au on au.id = v_actor and au.email_confirmed_at is not null
     where tu.id = p_tenant_user_id
       and tu.auth_user_id is null
       and not tu.is_owner
       and tu.is_active
       and tu.aceptada_at is null
       and t.status = 'active'
       and pg_catalog.lower(tu.pending_invite_email) = pg_catalog.lower(au.email::text)
       and not exists (
             select 1 from public.tenant_users o
              where o.tenant_id = tu.tenant_id and o.auth_user_id = v_actor
                and (o.is_owner or (o.is_active and o.aceptada_at is not null)));
    if v_tenant is null then
      return;
    end if;
    perform pg_catalog.set_config('app.current_tenant_id', v_tenant::text, true);
    -- bloqueada antes de soltar la fila anterior: el negocio pudo retirarla recién
    perform 1
       from public.tenant_users tu
      where tu.id = p_tenant_user_id and tu.auth_user_id is null and tu.is_active and tu.aceptada_at is null
        for update;
    if not found then
      perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
      return;
    end if;
    -- una cuenta tiene una sola fila por negocio: la anterior queda como invitación al email que el negocio ya veía
    update public.tenant_users tu
       set auth_user_id = null, pending_invite_email = tu.email_conocido
     where tu.tenant_id = v_tenant and tu.auth_user_id = v_actor;
    update public.tenant_users tu
       set auth_user_id = v_actor, aceptada_at = pg_catalog.now()
     where tu.id = p_tenant_user_id;
    perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
    return query select v_tenant, true;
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
