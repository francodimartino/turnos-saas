-- El Google Calendar también se retira al cambiar o quitar la cuenta de un perfil, y en la baja de quien hizo la
-- conexión; una revocación que Google no acepta se distingue (ARCHITECTURE.md §7.1).
--
-- Qué cambia:
--   * `tenant_integrations.conectada_por`: la cuenta de Auth que hizo la conexión de Calendar. La pone un disparador
--     desde `app.current_actor_id`; las conexiones anteriores quedan sin dato y se toman como de la cuenta vinculada al
--     perfil.
--   * Cambiar o quitar `professionals.tenant_user_id` retira la conexión del perfil, la haya hecho quien la haya hecho.
--   * `calendar_retiros.cuenta_vinculada`: la cuenta del perfil. Junto con `cuenta` (quien conectó; sin ese dato, la
--     vinculada), ninguna de las dos puede quedarse sin permiso por una revocación.
--   * La baja de una cuenta retira además las conexiones que hizo en otros perfiles de ese negocio.
--   * No guarda una conexión quien ya no puede hacerla (dado de baja, o ni owner ni la cuenta del perfil).
--   * `calendar_retiros.estado` suma 'sin_revocar' y `cerrar_retiro_calendar` lo recibe y lo audita.
--
-- No es destructiva. Volver atrás: borrar el disparador `professionals_a_cambio_de_cuenta_retira_calendar` y su función
-- y volver a crear las funciones y disparadores de 20260103005650; la columna puede quedar.

alter table public.tenant_integrations add column conectada_por uuid;
-- La desconexión del panel decide con esta cuenta si puede revocar.
grant select (conectada_por) on public.tenant_integrations to dashboard_service;

alter table public.calendar_retiros add column cuenta_vinculada uuid;
create index calendar_retiros_cuenta_vinculada_idx on public.calendar_retiros (cuenta_vinculada)
  where estado = 'pendiente';

alter table public.calendar_retiros drop constraint calendar_retiros_estado_check;
alter table public.calendar_retiros
  add constraint calendar_retiros_estado_check check (estado in ('pendiente', 'completo', 'vencido', 'sin_revocar'));

-- No guarda una conexión una cuenta que ya no puede, ni queda una en el perfil de una cuenta dada de baja. Los
-- `for share` serializan con una baja en curso; el cambio de cuenta del perfil se serializa con el `for share` que
-- `store_professional_integration` toma sobre el profesional. Corre con los permisos de quien escribe (esa función).
create or replace function public.tenant_integrations_exige_cuenta_activa()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  v_actor uuid := nullif(current_setting('app.current_actor_id', true), '')::uuid;
  v_activa boolean;
  v_vinculada uuid;
  v_ficha record;
begin
  if tg_op = 'UPDATE' and new.secret_id is null then  -- la purga borra la credencial
    new.conectada_por := null;
    return new;
  end if;
  select u.is_active, u.id into v_activa, v_vinculada
    from public.professionals p
    join public.tenant_users u on u.id = p.tenant_user_id and u.tenant_id = p.tenant_id
   where p.id = new.professional_id and p.tenant_id = new.tenant_id
     for share of u;
  if v_activa is false then
    raise exception 'la cuenta del profesional esta dada de baja' using errcode = 'insufficient_privilege';
  end if;
  if v_actor is not null then
    select u.id, u.is_active, u.is_owner into v_ficha
      from public.tenant_users u
     where u.tenant_id = new.tenant_id and u.auth_user_id = v_actor
       for share;
    if found and (not v_ficha.is_active or (not v_ficha.is_owner and v_ficha.id is distinct from v_vinculada)) then
      raise exception 'la cuenta no puede conectar ese calendario' using errcode = 'insufficient_privilege';
    end if;
    new.conectada_por := v_actor;
  end if;
  return new;
end
$$;
drop trigger tenant_integrations_exige_cuenta_activa on public.tenant_integrations;
create trigger tenant_integrations_exige_cuenta_activa
  before insert or update of secret_id on public.tenant_integrations
  for each row when (new.integration_type = 'google_calendar' and new.professional_id is not null)
  execute function public.tenant_integrations_exige_cuenta_activa();

-- Interna: retira la conexión de un perfil. `p_cuenta` es la cuenta vinculada a tomar si el perfil acaba de cambiarla;
-- sin ella, la vinculada ahora.
drop function public.iniciar_retiro_calendar(uuid, uuid);
create function public.iniciar_retiro_calendar(p_tenant_id uuid, p_professional_id uuid, p_cuenta uuid default null)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
  v_actor uuid := nullif(current_setting('app.current_actor_id', true), '')::uuid;
  v_integracion uuid;
  v_secret uuid;
  v_autor uuid;
  v_vinculada uuid;
  v_retiro uuid;
begin
  perform pg_catalog.set_config('app.current_tenant_id', p_tenant_id::text, true);
  -- el mismo lock que toman las desconexiones del panel
  perform pg_catalog.pg_advisory_xact_lock(
    pg_catalog.hashtextextended('google_calendar:' || p_professional_id::text, 0));

  delete from public.tenant_integrations ti
   where ti.tenant_id = p_tenant_id
     and ti.professional_id = p_professional_id
     and ti.integration_type = 'google_calendar'
  returning ti.id, ti.secret_id, ti.conectada_por into v_integracion, v_secret, v_autor;

  if v_integracion is not null and v_secret is not null then
    v_vinculada := coalesce(p_cuenta, (
      select u.auth_user_id
        from public.professionals p
        join public.tenant_users u on u.id = p.tenant_user_id and u.tenant_id = p.tenant_id
       where p.tenant_id = p_tenant_id and p.id = p_professional_id));

    -- La espera cubre las escrituras a Google que ya estaban en vuelo (ninguna dura más de 40 s).
    insert into public.calendar_retiros
      (tenant_id, professional_id, cuenta, cuenta_vinculada, secret_id, proximo_intento_at, vence_at)
    values (p_tenant_id, p_professional_id, coalesce(v_autor, v_vinculada), v_vinculada, v_secret,
            now() + interval '2 minutes', now() + interval '24 hours')
    returning id into v_retiro;

    -- Los turnos futuros que tienen o pueden tener evento: sin id guardado, el determinístico (el id del turno sin
    -- guiones, `id_evento_de_turno`).
    insert into public.calendar_retiro_eventos (retiro_id, tenant_id, booking_id, event_id)
    select v_retiro, b.tenant_id, b.id, coalesce(b.google_calendar_event_id, pg_catalog.replace(b.id::text, '-', ''))
      from public.bookings b
     where b.tenant_id = p_tenant_id
       and b.professional_id = p_professional_id
       and pg_catalog.lower(b.time_range) > now()
       and (b.google_calendar_event_id is not null or b.status = 'confirmed');

    -- Sin conexión, el turno ya no tiene evento que sincronizar: el id queda en el retiro.
    update public.bookings b
       set google_calendar_event_id = null
     where b.tenant_id = p_tenant_id
       and b.professional_id = p_professional_id
       and pg_catalog.lower(b.time_range) > now()
       and b.google_calendar_event_id is not null;

    perform public.audit_log_append(
      p_tenant_id, case when v_actor is null then 'system' else 'staff' end, v_actor,
      'calendar_retiro_iniciado', 'professionals', p_professional_id, '{}'::jsonb);
  end if;

  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
end
$$;

-- El perfil pasa a otra cuenta o se queda sin ella: su conexión se retira, la haya hecho quien la haya hecho (como en la
-- baja). La cuenta anterior se pasa porque la función ya no la ve en el perfil.
create function public.professionals_cambio_de_cuenta_retira_calendar()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
  v_anterior uuid;
begin
  perform pg_catalog.set_config('app.current_tenant_id', new.tenant_id::text, true);
  select u.auth_user_id into v_anterior
    from public.tenant_users u where u.tenant_id = new.tenant_id and u.id = old.tenant_user_id;
  perform public.iniciar_retiro_calendar(new.tenant_id, new.id, v_anterior);
  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  return null;
end
$$;
-- El nombre ordena antes que `professionals_baja_retira_calendar`: si el mismo cambio además desactiva el perfil, la
-- cuenta anterior todavía se conoce.
create trigger professionals_a_cambio_de_cuenta_retira_calendar
  after update of tenant_user_id on public.professionals
  for each row when (old.tenant_user_id is not null and old.tenant_user_id is distinct from new.tenant_user_id)
  execute function public.professionals_cambio_de_cuenta_retira_calendar();

-- La baja de una cuenta: sus perfiles y las conexiones que hizo en perfiles ajenos, siempre dentro de su negocio.
create or replace function public.tenant_users_baja_retira_calendar()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
  v_profesional uuid;
begin
  perform pg_catalog.set_config('app.current_tenant_id', new.tenant_id::text, true);
  for v_profesional in
    select p.id from public.professionals p where p.tenant_id = new.tenant_id and p.tenant_user_id = new.id
    union
    select i.professional_id from public.tenant_integrations i
     where i.tenant_id = new.tenant_id and i.integration_type = 'google_calendar'
       and i.professional_id is not null and i.conectada_por = new.auth_user_id
    order by 1
  loop
    perform public.iniciar_retiro_calendar(new.tenant_id, v_profesional);
  end loop;
  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  return null;
end
$$;

-- Una conexión usa el permiso de la cuenta que la hizo y, por no saberse en las anteriores, de la vinculada al perfil.
create or replace function public.retiro_calendar_permiso_en_uso(p_id uuid, p_intentos integer)
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
set application_name = 'cruza_negocios:resolucion'
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_retiro public.calendar_retiros;
  v_cuentas uuid[];
  v_ficha record;
  v_usa boolean;
begin
  select r.* into v_retiro from public.calendar_retiros r
   where r.id = p_id and r.intentos = p_intentos and r.tenant_id = v_ctx;
  if not found then
    return true;  -- sin reclamo no se revoca
  end if;
  -- Quien conectó y la cuenta del perfil: el permiso puede ser de cualquiera de las dos.
  v_cuentas := pg_catalog.array_remove(array[v_retiro.cuenta, v_retiro.cuenta_vinculada], null);
  -- Deciden las cuentas. Solo sin ninguna conocida, una conexión del mismo perfil impide revocar.
  v_usa := pg_catalog.cardinality(v_cuentas) = 0
    and exists (select 1 from public.tenant_integrations ti
                 where ti.tenant_id = v_ctx and ti.professional_id = v_retiro.professional_id
                   and ti.integration_type = 'google_calendar');
  -- Otro retiro de la cuenta impide revocar solo mientras le queden eventos por borrar: así, con dos a la vez, el
  -- último en terminar de borrar revoca.
  if not v_usa then
    for v_ficha in
      select r.id, r.tenant_id from public.calendar_retiros r
       where (r.cuenta = any (v_cuentas) or r.cuenta_vinculada = any (v_cuentas))
         and r.id <> p_id and r.estado = 'pendiente'
    loop
      perform pg_catalog.set_config('app.current_tenant_id', v_ficha.tenant_id::text, true);
      v_usa := exists (select 1 from public.calendar_retiro_eventos e
                        where e.retiro_id = v_ficha.id and e.tenant_id = v_ficha.tenant_id);
      exit when v_usa;
    end loop;
    perform pg_catalog.set_config('app.current_tenant_id', v_ctx::text, true);
  end if;
  if not v_usa then
    for v_ficha in
      select tu.id, tu.tenant_id, tu.auth_user_id from public.tenant_users tu
       where tu.auth_user_id = any (v_cuentas) order by tu.tenant_id
    loop
      perform pg_catalog.set_config('app.current_tenant_id', v_ficha.tenant_id::text, true);
      v_usa := exists (select 1 from public.tenant_integrations i
                         left join public.professionals p on p.tenant_id = i.tenant_id and p.id = i.professional_id
                        where i.tenant_id = v_ficha.tenant_id and i.integration_type = 'google_calendar'
                          and (i.conectada_por = v_ficha.auth_user_id or p.tenant_user_id = v_ficha.id));
      exit when v_usa;
    end loop;
    perform pg_catalog.set_config('app.current_tenant_id', v_ctx::text, true);
  end if;
  return v_usa;
end
$$;

create or replace function public.cuenta_tiene_calendar_conectado()
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
set application_name = 'cruza_negocios:resolucion'
as $$
declare
  v_actor uuid := nullif(current_setting('app.current_actor_id', true), '')::uuid;
  v_previo text := current_setting('app.current_tenant_id', true);
  v_ficha record;
  v_conectado boolean := false;
begin
  if v_actor is null then
    raise exception 'falta la cuenta en el contexto' using errcode = 'insufficient_privilege';
  end if;

  for v_ficha in
    select tu.id, tu.tenant_id from public.tenant_users tu where tu.auth_user_id = v_actor order by tu.tenant_id
  loop
    perform pg_catalog.set_config('app.current_tenant_id', v_ficha.tenant_id::text, true);
    select exists (
      select 1
        from public.tenant_integrations i
        left join public.professionals p on p.tenant_id = i.tenant_id and p.id = i.professional_id
       where i.tenant_id = v_ficha.tenant_id
         and i.integration_type = 'google_calendar'
         and (i.conectada_por = v_actor or p.tenant_user_id = v_ficha.id)
    ) into v_conectado;
    exit when v_conectado;
  end loop;

  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  -- Un retiro pendiente todavía necesita el permiso para borrar sus eventos.
  return v_conectado
      or exists (select 1 from public.calendar_retiros r
                  where (r.cuenta = v_actor or r.cuenta_vinculada = v_actor) and r.estado = 'pendiente');
end
$$;

-- Borra el secret y los ids pendientes, y deja cuántos eventos pudieron quedar en Google. Con `p_sin_revocar` (Google
-- no aceptó la revocación, o no hubo con qué pedirla) el retiro queda 'sin_revocar' y auditado.
drop function public.cerrar_retiro_calendar(uuid, integer);
create function public.cerrar_retiro_calendar(p_id uuid, p_intentos integer, p_sin_revocar boolean default false)
returns integer
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_retiro public.calendar_retiros;
  v_quedan integer;
begin
  select r.* into v_retiro from public.calendar_retiros r
   where r.id = p_id and r.intentos = p_intentos and r.estado = 'pendiente' and r.tenant_id = v_ctx
     for update;
  if not found then
    return null;
  end if;
  delete from public.calendar_retiro_eventos e where e.retiro_id = p_id and e.tenant_id = v_ctx;
  get diagnostics v_quedan = row_count;
  delete from vault.secrets s where s.id = v_retiro.secret_id;
  update public.calendar_retiros r
     set estado = case when p_sin_revocar then 'sin_revocar' when v_quedan = 0 then 'completo' else 'vencido' end,
         eventos_sin_borrar = v_quedan, secret_id = null, cerrado_at = now()
   where r.id = p_id;
  perform public.audit_log_append(
    v_ctx, 'system', null, 'calendar_retiro_cerrado', 'professionals', v_retiro.professional_id,
    jsonb_build_object('eventos_sin_borrar', v_quedan));
  if p_sin_revocar then
    perform public.audit_log_append(
      v_ctx, 'system', null, 'google_calendar_revocation_failed', 'professionals', v_retiro.professional_id,
      jsonb_build_object('motivo', 'retiro'));
  end if;
  return v_quedan;
end
$$;

revoke all on function
  public.iniciar_retiro_calendar(uuid, uuid, uuid), public.professionals_cambio_de_cuenta_retira_calendar(),
  public.cerrar_retiro_calendar(uuid, integer, boolean)
  from public, anon, authenticated, service_role;
grant execute on function public.cerrar_retiro_calendar(uuid, integer, boolean) to enviador;
