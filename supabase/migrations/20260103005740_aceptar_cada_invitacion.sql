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
--   * Entre varias invitaciones de un negocio para la misma persona vale UNA: la última que el negocio mandó o
--     reactivó (invitacion_vigente, sobre la columna nueva tenant_users.invitada_at). Es la única que se lista, se
--     acepta con la sesión o se acepta sola al confirmar; las otras responden como una que ya no está disponible.
--   * dashboard_service puede insertar pending_invite_email: invitar un email que el negocio no conoce, de alguien que
--     ya tiene una fila en él, crea una invitación sin cuenta que se ve igual que la de cualquier email nuevo. Una
--     policy restrictiva limita ese INSERT a filas sin cuenta, sin rol de owner y pendientes; no hay SELECT ni UPDATE.
--
-- No es destructiva: agrega una columna (completada con created_at); las aceptaciones ya hechas siguen como están. Cómo volver atrás:
-- volver a crear con `create or replace` aceptar_pertenencias_al_confirmar_email como en 20260103005490 y
-- aceptar_pertenencia como en 20260103005420;
-- drop function public.listar_invitaciones_de_cuenta();
-- revoke insert (pending_invite_email) on public.tenant_users from dashboard_service;
-- drop policy invitacion_sin_cuenta_pendiente on public.tenant_users; drop function public.invitacion_vigente(uuid,
-- uuid); drop trigger tenant_users_anotar_invitacion on public.tenant_users; drop function
-- public.tenant_users_anotar_invitacion(); alter table public.tenant_users drop column invitada_at.

-- Cuándo mandó o reactivó el negocio esta invitación. Lo pone la base: el panel solo puede pedir que se anote.
alter table public.tenant_users add column invitada_at timestamptz not null default pg_catalog.clock_timestamp();

-- Toca las filas de todos los negocios sin contexto: capacidad `purga` del dueño de la tabla (docs/force-rls.md).
select set_config('application_name', 'cruza_negocios:purga', true);
update public.tenant_users set invitada_at = created_at;
select set_config('application_name', '', true);

create function public.tenant_users_anotar_invitacion()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if new.invitada_at is distinct from old.invitada_at or (new.is_active and not old.is_active) then
    new.invitada_at := pg_catalog.clock_timestamp();
  end if;
  return new;
end
$$;

revoke all on function public.tenant_users_anotar_invitacion() from public, anon, authenticated, service_role;

create trigger tenant_users_anotar_invitacion
  before update of is_active, invitada_at on public.tenant_users
  for each row execute function public.tenant_users_anotar_invitacion();

grant update (invitada_at) on public.tenant_users to dashboard_service;

-- La única regla de cuál de las invitaciones de un negocio puede aceptar una cuenta: la última mandada o reactivada
-- entre la fila de la cuenta y las invitaciones sin cuenta a su email confirmado. Quien ya es parte activa del negocio,
-- o tiene fila de owner, no tiene otra que la suya. La usan la lista, la aceptación y la confirmación del email; no se
-- concede a ningún rol.
create function public.invitacion_vigente(p_tenant_id uuid, p_cuenta uuid)
returns uuid
language plpgsql
stable
set search_path = ''
as $$
declare
  v_email text;
begin
  -- auth.users solo se lee si hay una invitación sin cuenta que comparar
  if exists (
       select 1 from public.tenant_users tu
        where tu.tenant_id = p_tenant_id and tu.auth_user_id is null and not tu.is_owner
          and tu.pending_invite_email is not null and tu.is_active and tu.aceptada_at is null)
     and not exists (
       select 1 from public.tenant_users o
        where o.tenant_id = p_tenant_id and o.auth_user_id = p_cuenta
          and (o.is_owner or (o.is_active and o.aceptada_at is not null))) then
    select pg_catalog.lower(au.email::text) into v_email
      from auth.users au where au.id = p_cuenta and au.email_confirmed_at is not null;
  end if;
  return (
    select tu.id from public.tenant_users tu
     where tu.tenant_id = p_tenant_id and tu.is_active and tu.aceptada_at is null
       and (tu.auth_user_id = p_cuenta
            or (tu.auth_user_id is null and not tu.is_owner and pg_catalog.lower(tu.pending_invite_email) = v_email))
     order by tu.invitada_at desc, tu.id desc
     limit 1);
end
$$;

revoke all on function public.invitacion_vigente(uuid, uuid) from public, anon, authenticated, service_role;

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
  v_fila uuid;
begin
  -- el mismo lock por cuenta que toman el alta y la aceptación con sesión
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('cuenta_staff:' || new.id::text, 0));
  select pg_catalog.count(*) into v_total
    from public.tenant_users tu
    join public.tenants t on t.id = tu.tenant_id
   where tu.auth_user_id = new.id and tu.is_active and t.status in ('active', 'suspended');
  if v_total <> 1 then
    return new;
  end if;
  select tu.tenant_id, tu.id into v_tenant, v_fila
    from public.tenant_users tu
    join public.tenants t on t.id = tu.tenant_id
   where tu.auth_user_id = new.id and tu.is_active and t.status in ('active', 'suspended') and tu.aceptada_at is null;
  if v_tenant is null or public.invitacion_vigente(v_tenant, new.id) is distinct from v_fila then
    return new;
  end if;
  perform pg_catalog.set_config('app.current_tenant_id', v_tenant::text, true);
  update public.tenant_users tu
     set aceptada_at = pg_catalog.now()
   where tu.tenant_id = v_tenant and tu.id = v_fila and tu.is_active and tu.aceptada_at is null;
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
  with actor as (select nullif(current_setting('app.current_actor_id', true), '')::uuid as id),
  negocios as (
    select tu.tenant_id from actor a join public.tenant_users tu on tu.auth_user_id = a.id
    union
    select tu.tenant_id
      from actor a
      join auth.users au on au.id = a.id and au.email_confirmed_at is not null
      join public.tenant_users tu
        on tu.auth_user_id is null and pg_catalog.lower(tu.pending_invite_email) = pg_catalog.lower(au.email::text)
  )
  select v.id, t.name
    from negocios n
    join public.tenants t on t.id = n.tenant_id and t.status = 'active'
    cross join actor a
    cross join lateral (select public.invitacion_vigente(n.tenant_id, a.id) as id) v
   where v.id is not null
   order by t.name, v.id
$$;

revoke all on function public.listar_invitaciones_de_cuenta() from public, anon, authenticated, service_role;
grant execute on function public.listar_invitaciones_de_cuenta() to dashboard_service;

grant insert (pending_invite_email) on public.tenant_users to dashboard_service;

create policy invitacion_sin_cuenta_pendiente on public.tenant_users
  as restrictive for insert to dashboard_service
  with check (pending_invite_email is null or (auth_user_id is null and not is_owner and aceptada_at is null));

-- Igual que en 20260103005420, más la invitación sin cuenta del email de la cuenta; solo acepta la vigente.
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
  v_sin_cuenta boolean := false;
  v_aceptada boolean;
  v_filas bigint;
begin
  -- el mismo lock por cuenta que toma el alta: ni dos aceptaciones ni una invitación nueva se cruzan con esta
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('cuenta_staff:' || v_actor::text, 0));
  select tu.tenant_id, tu.aceptada_at is not null into v_tenant, v_aceptada
    from public.tenant_users tu
    join public.tenants t on t.id = tu.tenant_id
   where tu.id = p_tenant_user_id
     and tu.auth_user_id = v_actor
     and tu.is_active
     and t.status = 'active';
  if v_aceptada then
    return query select v_tenant, false;
    return;
  end if;
  if v_tenant is null then
    select tu.tenant_id into v_tenant
      from public.tenant_users tu
      join public.tenants t on t.id = tu.tenant_id
      join auth.users au on au.id = v_actor and au.email_confirmed_at is not null
     where tu.id = p_tenant_user_id
       and tu.auth_user_id is null
       and t.status = 'active'
       and pg_catalog.lower(tu.pending_invite_email) = pg_catalog.lower(au.email::text);
    if v_tenant is null then
      return;
    end if;
    v_sin_cuenta := true;
  end if;

  -- El contexto del negocio de la fila, solo mientras se escribe
  perform pg_catalog.set_config('app.current_tenant_id', v_tenant::text, true);
  -- bloqueadas en orden de id las que pueden competir, también las dadas de baja: una reactivación en curso se espera
  perform 1
     from public.tenant_users tu
    where tu.tenant_id = v_tenant
      and (tu.auth_user_id = v_actor or (tu.auth_user_id is null and tu.pending_invite_email is not null))
    order by tu.id
      for update;
  if public.invitacion_vigente(v_tenant, v_actor) is distinct from p_tenant_user_id then
    perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
    return;
  end if;
  if v_sin_cuenta then
    -- una cuenta tiene una sola fila por negocio: la anterior queda como invitación al email que el negocio ya veía
    update public.tenant_users tu
       set auth_user_id = null, pending_invite_email = tu.email_conocido
     where tu.tenant_id = v_tenant and tu.auth_user_id = v_actor;
  end if;
  update public.tenant_users tu
     set auth_user_id = v_actor, aceptada_at = pg_catalog.now()
   where tu.id = p_tenant_user_id;
  get diagnostics v_filas = row_count;
  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  -- Si no se escribió, no se informa como aceptada; la anterior no puede quedar suelta: se deshace todo
  if v_filas = 0 then
    if v_sin_cuenta then
      raise exception 'la invitación no se pudo aceptar';
    end if;
    return;
  end if;
  return query select v_tenant, true;
end
$$;
