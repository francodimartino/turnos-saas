-- Cada negocio es ajeno a los otros: cada invitación se acepta por separado (ARCHITECTURE.md §2.9).
--
--   * invitaciones_de_cuenta(cuenta, email): el único lugar donde se calcula qué tiene una cuenta. Por cada negocio
--     no dado de baja, su membresía aceptada o, sin ella, UNA invitación pendiente y activa: la última que el negocio
--     mandó o reactivó (columna nueva tenant_users.invitada_at) entre la fila de la cuenta y las invitaciones sin
--     cuenta a su email confirmado. La usan la lista, la aceptación y la confirmación del email.
--   * aceptar_pertenencias_al_confirmar_email: acepta sola únicamente si en todo ese conjunto hay UNA y es de la fila
--     de la cuenta. Con más de una no se sabe qué enlace se usó: el del email no nombra el negocio, el disparador solo
--     ve la fila de auth.users y el de recuperar la contraseña también confirma. Tampoco se acepta sola una sin cuenta:
--     vincularla mueve la fila de la cuenta, y eso lo decide la persona.
--   * listar_invitaciones_de_cuenta(): las del conjunto que están pendientes en un negocio activo, con su nombre. Es
--     como la persona las encuentra sin el enlace del email. aceptar_pertenencia() acepta esas y ninguna más.
--   * Al aceptar una invitación sin cuenta de un negocio donde la cuenta ya tiene una fila con otro email, la anterior,
--     pendiente o dada de baja, pierde la cuenta y queda como invitación sin cuenta al email que el negocio ya veía: se
--     sigue viendo igual.
--   * dashboard_service puede insertar pending_invite_email: invitar un email que el negocio no conoce, de alguien que
--     ya tiene una fila en él, crea una invitación sin cuenta que se ve igual que la de cualquier email nuevo. Una
--     policy restrictiva limita ese INSERT a filas sin cuenta, sin rol de owner y pendientes; no hay SELECT ni UPDATE.
--
-- No es destructiva: agrega una columna (completada con created_at); las aceptaciones ya hechas siguen como están. Cómo volver atrás:
-- volver a crear con `create or replace` aceptar_pertenencias_al_confirmar_email como en 20260103005490 y
-- aceptar_pertenencia como en 20260103005420;
-- drop function public.listar_invitaciones_de_cuenta();
-- revoke insert (pending_invite_email) on public.tenant_users from dashboard_service;
-- drop policy invitacion_sin_cuenta_pendiente on public.tenant_users; drop function public.invitaciones_de_cuenta(uuid,
-- text); drop trigger tenant_users_anotar_invitacion on public.tenant_users; drop function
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

-- La única regla de qué tiene una cuenta: por cada negocio no dado de baja, la membresía aceptada o, sin ella, la
-- invitación pendiente y activa que vale, que es la última mandada o reactivada entre la fila de la cuenta y las
-- invitaciones sin cuenta a su email confirmado. Quien ya es parte activa del negocio, o tiene fila de owner, no tiene
-- otra que la suya. p_email lo pasa quien ya lo tiene (el disparador); sin él se lee de auth.users, y solo si hay
-- alguna invitación sin cuenta que comparar. No se concede a ningún rol.
create function public.invitaciones_de_cuenta(p_cuenta uuid, p_email text default null)
returns table (negocio uuid, fila uuid, estado text, con_cuenta boolean, aceptada boolean)
language plpgsql
stable
set search_path = ''
as $$
declare
  v_email text := pg_catalog.lower(p_email);
begin
  if v_email is null and exists (
       select 1 from public.tenant_users tu
        where tu.auth_user_id is null and not tu.is_owner and tu.pending_invite_email is not null
          and tu.is_active and tu.aceptada_at is null) then
    select pg_catalog.lower(au.email::text) into v_email
      from auth.users au where au.id = p_cuenta and au.email_confirmed_at is not null;
  end if;
  return query
    with candidatas as (
      select tu.tenant_id, tu.id, true as propia, tu.aceptada_at is not null as ya, tu.invitada_at
        from public.tenant_users tu
       where tu.auth_user_id = p_cuenta and tu.is_active
      union all
      select tu.tenant_id, tu.id, false, false, tu.invitada_at
        from public.tenant_users tu
       where tu.auth_user_id is null and not tu.is_owner and tu.is_active and tu.aceptada_at is null
         and pg_catalog.lower(tu.pending_invite_email) = v_email
         and not exists (
           select 1 from public.tenant_users o
            where o.tenant_id = tu.tenant_id and o.auth_user_id = p_cuenta
              and (o.is_owner or (o.is_active and o.aceptada_at is not null)))
    )
    select distinct on (c.tenant_id) c.tenant_id, c.id, t.status, c.propia, c.ya
      from candidatas c
      join public.tenants t on t.id = c.tenant_id and t.status in ('active', 'suspended')
     order by c.tenant_id, c.ya desc, c.invitada_at desc, c.id desc;
end
$$;

revoke all on function public.invitaciones_de_cuenta(uuid, text) from public, anon, authenticated, service_role;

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
  v_propia boolean;
  v_aceptada boolean;
begin
  -- el mismo lock por cuenta que toman el alta y la aceptación con sesión
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('cuenta_staff:' || new.id::text, 0));
  -- con el email que se está confirmando: cuenta también las invitaciones sin cuenta
  select i.negocio, i.fila, i.con_cuenta, i.aceptada, pg_catalog.count(*) over ()
    into v_tenant, v_fila, v_propia, v_aceptada, v_total
    from public.invitaciones_de_cuenta(new.id, coalesce(new.email::text, '')) i
   limit 1;
  if v_total is distinct from 1 or v_aceptada or not v_propia then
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
  select i.fila, t.name
    from public.invitaciones_de_cuenta(nullif(current_setting('app.current_actor_id', true), '')::uuid) i
    join public.tenants t on t.id = i.negocio
   where i.estado = 'active' and not i.aceptada
   order by t.name, i.fila
$$;

revoke all on function public.listar_invitaciones_de_cuenta() from public, anon, authenticated, service_role;
grant execute on function public.listar_invitaciones_de_cuenta() to dashboard_service;

grant insert (pending_invite_email) on public.tenant_users to dashboard_service;

create policy invitacion_sin_cuenta_pendiente on public.tenant_users
  as restrictive for insert to dashboard_service
  with check (pending_invite_email is null or (auth_user_id is null and not is_owner and aceptada_at is null));

-- Acepta las que lista listar_invitaciones_de_cuenta() y ninguna más; una ya aceptada se informa sin escribir.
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
  v_sin_cuenta boolean;
  v_filas bigint;
begin
  -- el mismo lock por cuenta que toma el alta: ni dos aceptaciones ni una invitación nueva se cruzan con esta
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('cuenta_staff:' || v_actor::text, 0));
  select tu.tenant_id into v_tenant
    from public.tenant_users tu
    join public.tenants t on t.id = tu.tenant_id
   where tu.id = p_tenant_user_id and tu.auth_user_id = v_actor and tu.is_active and t.status = 'active'
     and tu.aceptada_at is not null;
  if v_tenant is not null then
    return query select v_tenant, false;
    return;
  end if;
  select i.negocio, not i.con_cuenta into v_tenant, v_sin_cuenta
    from public.invitaciones_de_cuenta(v_actor) i
   where i.fila = p_tenant_user_id and i.estado = 'active';
  if v_tenant is null then
    return;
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
  -- de nuevo con las filas bloqueadas: lo que valía antes de esperar puede haber cambiado
  if not exists (
       select 1 from public.invitaciones_de_cuenta(v_actor) i
        where i.fila = p_tenant_user_id and i.estado = 'active') then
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
