-- Conectar Google Calendar exige poder ver turnos; perder ese acceso o cambiar de cuenta de Google retira la conexión
-- anterior (ARCHITECTURE.md §7.1).
--
-- Qué cambia:
--   * No guarda una conexión quien no es owner y no tiene `view_bookings`.
--   * Quitar `view_bookings`, o dejar de ser owner, retira las conexiones que esa cuenta ya no podría hacer hoy.
--   * `config.cuenta_google` (el `sub` de Google) y `calendar_retiros.cuenta_google`: reemplazar la conexión por otra
--     cuenta de Google retira la anterior; su permiso se revoca salvo que otra conexión, de cualquier negocio, use esa
--     misma cuenta.
--
-- No es destructiva. Volver atrás: borrar los disparadores `*_sin_permiso_retira_calendar` y sus funciones y volver a
-- crear las funciones de 20260103004800, 005650 y 005730; la columna puede quedar.

alter table public.calendar_retiros add column cuenta_google text;

-- La conexión nueva la revisa este disparador (ahora también el permiso de ver turnos).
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
    -- Fuera del owner, solo la cuenta del perfil y mientras pueda ver turnos: los eventos los muestran.
    if found and (not v_ficha.is_active or (not v_ficha.is_owner and (
          v_ficha.id is distinct from v_vinculada
          or not exists (select 1 from public.tenant_user_permissions tp
                          where tp.tenant_user_id = v_ficha.id and tp.permission_key = 'view_bookings')))) then
      raise exception 'la cuenta no puede conectar ese calendario' using errcode = 'insufficient_privilege';
    end if;
    new.conectada_por := v_actor;
  end if;
  return new;
end
$$;

-- Igual que antes, guardando además la cuenta de Google del retiro.
create or replace function public.iniciar_retiro_calendar(p_tenant_id uuid, p_professional_id uuid, p_cuenta uuid default null)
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
  v_cuenta_google text;
begin
  perform pg_catalog.set_config('app.current_tenant_id', p_tenant_id::text, true);
  -- el mismo lock que toman las desconexiones del panel
  perform pg_catalog.pg_advisory_xact_lock(
    pg_catalog.hashtextextended('google_calendar:' || p_professional_id::text, 0));

  delete from public.tenant_integrations ti
   where ti.tenant_id = p_tenant_id
     and ti.professional_id = p_professional_id
     and ti.integration_type = 'google_calendar'
  returning ti.id, ti.secret_id, ti.conectada_por, ti.config ->> 'cuenta_google'
    into v_integracion, v_secret, v_autor, v_cuenta_google;

  if v_integracion is not null and v_secret is not null then
    v_vinculada := coalesce(p_cuenta, (
      select u.auth_user_id
        from public.professionals p
        join public.tenant_users u on u.id = p.tenant_user_id and u.tenant_id = p.tenant_id
       where p.tenant_id = p_tenant_id and p.id = p_professional_id));

    -- La espera cubre las escrituras a Google que ya estaban en vuelo (ninguna dura más de 40 s).
    insert into public.calendar_retiros
      (tenant_id, professional_id, cuenta, cuenta_vinculada, cuenta_google, secret_id, proximo_intento_at, vence_at)
    values (p_tenant_id, p_professional_id, coalesce(v_autor, v_vinculada), v_vinculada,
            v_cuenta_google, v_secret,
            now() + interval '2 minutes', now() + interval '24 hours')
    returning id into v_retiro;

    -- Los turnos futuros que tienen o pueden tener evento, con todos los ids que puede tener hoy: el guardado y el que
    -- lo reemplaza si se borró a mano o, sin ninguno guardado, el id con el que se crearía. Antes de vaciar el guardado.
    insert into public.calendar_retiro_eventos (retiro_id, tenant_id, booking_id, event_id)
    select v_retiro, b.tenant_id, b.id, ids.id
      from public.bookings b
     cross join lateral pg_catalog.unnest(
             public.calendar_ids_vigentes(b.id, b.google_calendar_event_id, b.calendar_id_traspaso)) as ids (id)
     where b.tenant_id = p_tenant_id
       and b.professional_id = p_professional_id
       and pg_catalog.lower(b.time_range) > now()
       and (b.google_calendar_event_id is not null or b.status = 'confirmed')
    on conflict do nothing;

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

-- Igual que antes, retirando primero la conexión de otra cuenta de Google y tomando las pertenencias antes del candado.
create or replace function public.store_professional_integration(
  p_integration_type text,
  p_professional_id uuid,
  p_config jsonb,
  p_secret text
)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_actor_id uuid := nullif(current_setting('app.current_actor_id', true), '')::uuid;
  v_config jsonb := coalesce(p_config, '{}'::jsonb);
  v_id uuid;
  v_secret_id uuid;
  v_cuenta_google text;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;
  if p_integration_type is distinct from 'google_calendar' then
    raise exception 'solo se admiten integraciones por-profesional de tipo google_calendar'
      using errcode = 'invalid_parameter_value';
  end if;
  if p_secret is null or p_secret = '' then
    raise exception 'el secret es obligatorio' using errcode = 'invalid_parameter_value';
  end if;
  if jsonb_typeof(v_config) <> 'object' then
    raise exception 'config debe ser un objeto JSON' using errcode = 'invalid_parameter_value';
  end if;

  perform 1
    from public.professionals p
   where p.id = p_professional_id and p.tenant_id = v_ctx and p.is_active
   for share;
  if not found then
    raise exception 'profesional inexistente, inactivo o de otro tenant' using errcode = 'insufficient_privilege';
  end if;

  -- Las pertenencias que este guardado va a mirar (la del actor y la del perfil), antes que el candado del calendario:
  -- quitar un permiso, el rol de owner o dar de baja toman primero `tenant_users` y después ese candado. Al revés, las
  -- dos operaciones se cortan entre sí.
  perform 1 from public.tenant_users u
   where u.tenant_id = v_ctx
     and (u.auth_user_id = v_actor_id
          or u.id = (select p.tenant_user_id from public.professionals p
                      where p.id = p_professional_id and p.tenant_id = v_ctx))
   order by u.id
     for share;

  -- El lock del retiro, antes que el de la fila: el mismo orden que las desconexiones del panel.
  perform pg_catalog.pg_advisory_xact_lock(
    pg_catalog.hashtextextended('google_calendar:' || p_professional_id::text, 0));

  -- Otra cuenta de Google: la anterior se retira (sus eventos futuros y su permiso) antes de guardar la nueva. Sin saber
  -- alguna de las dos no se retira: la misma cuenta perdería los eventos que se vuelven a conectar.
  select ti.config ->> 'cuenta_google' into v_cuenta_google
    from public.tenant_integrations ti
   where ti.tenant_id = v_ctx
     and ti.integration_type = p_integration_type
     and ti.professional_id = p_professional_id;
  if v_cuenta_google <> (v_config ->> 'cuenta_google') then
    perform public.iniciar_retiro_calendar(v_ctx, p_professional_id);
  end if;

  select ti.id, ti.secret_id
    into v_id, v_secret_id
    from public.tenant_integrations ti
   where ti.tenant_id = v_ctx
     and ti.integration_type = p_integration_type
     and ti.professional_id = p_professional_id
   for update;

  if found then
    if v_secret_id is null then
      v_secret_id := vault.create_secret(
        p_secret, 'tenant_integration:' || gen_random_uuid()::text, p_integration_type || ' de un profesional');
    else
      perform vault.update_secret(v_secret_id, p_secret);
    end if;
    update public.tenant_integrations
       set secret_id = v_secret_id, config = v_config, last_used_at = now()
     where id = v_id;
  else
    v_id := gen_random_uuid();
    v_secret_id := vault.create_secret(
      p_secret, 'tenant_integration:' || gen_random_uuid()::text, p_integration_type || ' de un profesional');
    insert into public.tenant_integrations (id, tenant_id, integration_type, professional_id, secret_id, config)
    values (v_id, v_ctx, p_integration_type, p_professional_id, v_secret_id, v_config);
  end if;

  perform public.audit_log_append(
    v_ctx, 'staff', v_actor_id, 'connect_google_calendar', 'tenant_integrations', v_id,
    jsonb_build_object('professional_id', p_professional_id));

  return v_id;
end
$$;

-- Igual que antes, sin sacar eventos del retiro de otra cuenta de Google.
create or replace function public.bookings_evento_tras_retiro()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  if exists (select 1 from public.tenant_integrations ti
              where ti.tenant_id = new.tenant_id and ti.professional_id = new.professional_id
                and ti.integration_type = 'google_calendar') then
    delete from public.calendar_retiro_eventos e
     using public.calendar_retiros r, public.tenant_integrations ti
     where r.id = e.retiro_id and r.tenant_id = new.tenant_id and r.professional_id = new.professional_id
       and ti.tenant_id = new.tenant_id and ti.professional_id = new.professional_id
       and ti.integration_type = 'google_calendar'
       -- El retiro de otra cuenta de Google conserva el evento: el de la conexión nueva es otro, en otro calendario.
       and (r.cuenta_google = ti.config ->> 'cuenta_google') is not false
       and e.tenant_id = new.tenant_id and e.event_id = new.google_calendar_event_id;
  elsif pg_catalog.lower(new.time_range) > now() then
    insert into public.calendar_retiro_eventos (retiro_id, tenant_id, booking_id, event_id)
    select r.id, r.tenant_id, new.id, new.google_calendar_event_id
      from public.calendar_retiros r
     where r.tenant_id = new.tenant_id and r.professional_id = new.professional_id and r.estado = 'pendiente'
     order by r.creado_at desc
     limit 1
    on conflict do nothing;
  end if;
  return null;
end
$$;

-- Igual que antes, distinguiendo cuentas de Google cuando se conocen; la misma cuenta de Google se busca en todos los
-- negocios (`dueno_resolucion` le da la lectura de `tenant_integrations`).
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
       where (r.cuenta_google = v_retiro.cuenta_google
              or ((r.cuenta_google = v_retiro.cuenta_google) is null
                  and (r.cuenta = any (v_cuentas) or r.cuenta_vinculada = any (v_cuentas))))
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
    -- La misma cuenta de Google puede haberla conectado otra cuenta del panel, en cualquier negocio: revocar le cortaría
    -- la conexión. Solo se devuelve sí o no.
    v_usa := exists (select 1 from public.tenant_integrations i
                      where i.integration_type = 'google_calendar'
                        and i.config ->> 'cuenta_google' = v_retiro.cuenta_google);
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
                          -- Una conexión de otra cuenta de Google conocida no usa este permiso.
                          and (v_retiro.cuenta_google = i.config ->> 'cuenta_google') is not false
                          and (i.conectada_por = v_ficha.auth_user_id or p.tenant_user_id = v_ficha.id));
      exit when v_usa;
    end loop;
    perform pg_catalog.set_config('app.current_tenant_id', v_ctx::text, true);
  end if;
  return v_usa;
end
$$;

-- Interna: retira las conexiones que una cuenta hizo y ya no podría hacer (no es owner, y el perfil no es suyo o no
-- puede ver turnos). Sin autor guardado se toma la cuenta del perfil. La baja tiene su propio disparador.
create function public.retirar_calendar_sin_permiso(p_tenant_id uuid, p_tenant_user_id uuid)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
  v_profesional uuid;
begin
  perform pg_catalog.set_config('app.current_tenant_id', p_tenant_id::text, true);
  for v_profesional in
    select i.professional_id
      from public.tenant_users u
      join public.tenant_integrations i on i.tenant_id = u.tenant_id and i.integration_type = 'google_calendar'
      join public.professionals p on p.id = i.professional_id and p.tenant_id = i.tenant_id
      left join public.tenant_users v on v.id = p.tenant_user_id and v.tenant_id = p.tenant_id
     where u.tenant_id = p_tenant_id and u.id = p_tenant_user_id and u.is_active and not u.is_owner
       and coalesce(i.conectada_por, v.auth_user_id) = u.auth_user_id
       and (p.tenant_user_id is distinct from u.id
            or not exists (select 1 from public.tenant_user_permissions tp
                            where tp.tenant_user_id = u.id and tp.permission_key = 'view_bookings'))
     order by 1
  loop
    perform public.iniciar_retiro_calendar(p_tenant_id, v_profesional);
  end loop;
  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
end
$$;

create function public.tenant_users_sin_permiso_retira_calendar()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  perform public.retirar_calendar_sin_permiso(new.tenant_id, new.id);
  return null;
end
$$;
create trigger tenant_users_sin_permiso_retira_calendar
  after update of is_owner on public.tenant_users
  for each row when (old.is_owner and not new.is_owner and new.is_active)
  execute function public.tenant_users_sin_permiso_retira_calendar();

create function public.tenant_user_permissions_sin_permiso_retira_calendar()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  -- Al borrar el negocio entero no queda a dónde anotar el retiro.
  if exists (select 1 from public.tenants t where t.id = old.tenant_id) then
    perform public.retirar_calendar_sin_permiso(old.tenant_id, old.tenant_user_id);
  end if;
  return null;
end
$$;
create trigger tenant_user_permissions_sin_permiso_retira_calendar
  after delete or update on public.tenant_user_permissions
  for each row when (old.permission_key = 'view_bookings')
  execute function public.tenant_user_permissions_sin_permiso_retira_calendar();

revoke all on function
  public.retirar_calendar_sin_permiso(uuid, uuid), public.tenant_users_sin_permiso_retira_calendar(),
  public.tenant_user_permissions_sin_permiso_retira_calendar()
  from public, anon, authenticated, service_role;
