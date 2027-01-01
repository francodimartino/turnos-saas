-- Retirar un calendario les da a sus turnos un id de evento nuevo (ARCHITECTURE.md §7.1): sus eventos se borran y
-- Google no deja reusar esos ids, así que volver a conectar la misma cuenta dejaba sin sincronizar lo que se tocara.
--
-- Qué cambia:
--   * `iniciar_retiro_calendar`, al vaciar el id guardado, renueva `bookings.calendar_id_traspaso` de esos turnos; y
--     anota él mismo el id de traspaso anterior de los confirmados.
--   * `calendar_retiro_toma_limpiezas` deja de sumar los ids de traspaso: corre al confirmar la transacción y anotaría
--     los nuevos.
--   * `store_professional_integration` ya no los renueva: el cambio de cuenta pasa por el retiro.
--   * `cerrar_retiro_calendar` conserva los ids de los eventos que no pudo borrar (antes los borraba) y
--     `calendar_scrub_targets_core` los suma, así anonimizar a un cliente los alcanza al volver a conectar esa cuenta.
--
-- Conectar sigue sin cargar lo ya agendado. No es destructiva ni cambia permisos. Volver atrás: recrear las funciones
-- como en 20260103005750, 20260103005720, 20260103005820 y 20260103005830.

-- Como en 20260103005750, renovando el id de lo que entra al retiro.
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
             public.calendar_ids_vigentes(b.id, b.google_calendar_event_id, b.calendar_id_traspaso)
             -- y el de traspaso de un confirmado, que además del guardado puede estar creándose ahora
             || case when b.status = 'confirmed' then b.calendar_id_traspaso end) as ids (id)
     where b.tenant_id = p_tenant_id
       and b.professional_id = p_professional_id
       and pg_catalog.lower(b.time_range) > now()
       and (b.google_calendar_event_id is not null or b.status = 'confirmed')
       and ids.id is not null
    on conflict do nothing;

    -- Sin conexión, el turno ya no tiene evento que sincronizar: el id queda en el retiro. Los ids anotados se van a
    -- borrar y Google no deja reusar el id de un evento borrado: lo que se cree después, en cualquier calendario, usa uno
    -- nuevo (el mismo para el panel, el bot y el enviador).
    update public.bookings b
       set google_calendar_event_id = null,
           calendar_id_traspaso = pg_catalog.replace(pg_catalog.gen_random_uuid()::text, '-', '')
     where b.tenant_id = p_tenant_id
       and b.professional_id = p_professional_id
       and pg_catalog.lower(b.time_range) > now()
       and (b.google_calendar_event_id is not null or b.status = 'confirmed');

    perform public.audit_log_append(
      p_tenant_id, case when v_actor is null then 'system' else 'staff' end, v_actor,
      'calendar_retiro_iniciado', 'professionals', p_professional_id, '{}'::jsonb);
  end if;

  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
end
$$;

-- Como en 20260103005720, sin los ids de traspaso.
create or replace function public.calendar_retiro_toma_limpiezas()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
  v_limpieza record;
begin
  perform pg_catalog.set_config('app.current_tenant_id', new.tenant_id::text, true);
  if tg_op = 'INSERT' then
    insert into public.calendar_retiro_eventos (retiro_id, tenant_id, booking_id, event_id)
    select distinct on (c.event_id) new.id, new.tenant_id, (a.metadata ->> 'booking_id')::uuid, c.event_id
      from public.calendar_scrubs_pending_core(new.tenant_id) c
      join public.audit_log a
        on a.tenant_id = new.tenant_id
       and a.action in ('calendar_scrub_pending', 'calendar_scrub_failed')
       and a.metadata ->> 'event_id' = c.event_id
       and a.metadata ->> 'professional_id' = new.professional_id::text
       and a.metadata ->> 'booking_id' is not null
    on conflict do nothing;
  end if;
  for v_limpieza in
    select c.event_id, c.integration_id
      from public.calendar_scrubs_pending_core(new.tenant_id) c
     where exists (select 1 from public.audit_log a
                    where a.tenant_id = new.tenant_id
                      and a.action in ('calendar_scrub_pending', 'calendar_scrub_failed',
                                       'calendar_scrub_retry_failed')
                      and a.metadata ->> 'event_id' = c.event_id
                      and a.metadata ->> 'professional_id' = new.professional_id::text
                      and (tg_op = 'INSERT' or a.created_at >= new.creado_at))
       and case when tg_op = 'INSERT'
                then exists (select 1 from public.calendar_retiro_eventos e
                              where e.retiro_id = new.id and e.event_id = c.event_id)
                     -- la limpieza pendiente en el calendario de otra persona no es de este retiro
                     and not exists (select 1 from public.tenant_integrations ti
                                      where ti.tenant_id = new.tenant_id and ti.id = c.integration_id
                                        and ti.professional_id is distinct from new.professional_id)
                else not exists (select 1 from public.tenant_integrations ti
                                  where ti.tenant_id = new.tenant_id and ti.id = c.integration_id) end
  loop
    perform public.audit_log_append(new.tenant_id, 'system', null, 'calendar_scrub_resolved', 'tenants', new.tenant_id,
      jsonb_strip_nulls(jsonb_build_object('event_id', v_limpieza.event_id,
                                           'integration_id', v_limpieza.integration_id)));
  end loop;
  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  return null;
end
$$;

-- Como en 20260103005830, sin renovar ids.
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
  v_cambio_de_cuenta boolean;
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
  v_cambio_de_cuenta := v_cuenta_google <> (v_config ->> 'cuenta_google');  -- nulo si no se conoce alguna
  if v_cambio_de_cuenta then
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

  -- El calendario nuevo no tiene los turnos ya agendados: se pide la sincronización de cada confirmado futuro, la misma
  -- fila que deja la web al reservar, en esta transacción.
  if v_cambio_de_cuenta then
    -- El enviador lee cada turno al procesar su fila. Se reparten de a 5 por segundo, empezando por los más próximos,
    -- para no tapar los avisos que se encolen después.
    perform public.encolar_aviso_negocio('sincronizacion_calendar', jsonb_build_object('booking_id', t.id),
                                         least((t.n - 1) / 5, 86400)::integer)
      from (select b.id, row_number() over (order by lower(b.time_range), b.id) as n
              from public.bookings b
             where b.tenant_id = v_ctx
               and b.professional_id = p_professional_id
               and b.status = 'confirmed'
               and lower(b.time_range) > now()) t;
  end if;

  perform public.audit_log_append(
    v_ctx, 'staff', v_actor_id, 'connect_google_calendar', 'tenant_integrations', v_id,
    jsonb_build_object('professional_id', p_professional_id));

  return v_id;
end
$$;

-- Como en 20260103005820, sin borrar los ids que quedan.
create or replace function public.cerrar_retiro_calendar(p_id uuid, p_intentos integer, p_sin_revocar boolean default false)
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
  -- Un turno puede tener varios ids anotados (los que su evento puede tener): se cuenta una vez. Los que no se pudieron
  -- borrar quedan anotados: su evento sigue en Google, y anonimizar al cliente tiene que alcanzarlo si vuelven a
  -- conectar esa cuenta (`calendar_scrub_targets_core`).
  select count(distinct q.booking_id)::integer into v_quedan
    from public.calendar_retiro_eventos q where q.retiro_id = p_id and q.tenant_id = v_ctx;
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

-- Como en 20260103005720, más los ids de los retiros.
create or replace function public.calendar_scrub_targets_core(p_tenant_id uuid, p_end_customer_id uuid, p_actor_type text)
returns table (integration_id uuid, google_calendar_event_id text)
language plpgsql
set search_path = ''
as $$
declare
  v_caller_tenant uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
begin
  if p_actor_type is null or p_actor_type not in ('bot', 'staff', 'platform_admin', 'system') then
    raise exception 'actor_type no autorizado para calendar_scrub_targets'
      using errcode = 'insufficient_privilege';
  end if;

  if p_tenant_id is null then
    raise exception 'tenant_id requerido' using errcode = 'invalid_parameter_value';
  end if;

  if p_actor_type in ('bot', 'staff') then
    if v_caller_tenant is null or v_caller_tenant <> p_tenant_id then
      raise exception 'tenant mismatch: el tenant pedido no es el del contexto'
        using errcode = 'insufficient_privilege';
    end if;
  elsif p_actor_type = 'system' then
    if not exists (select 1 from public.list_tenants_due_for_purge() l where l.tenant_id = p_tenant_id) then
      raise exception 'purga rechazada: el tenant no está inactive con el período de gracia vencido'
        using errcode = 'check_violation';
    end if;
  end if;

  -- Eventos de los turnos del negocio (o solo los de la ficha): el id guardado, o el determinístico si no se guardó.
  -- Sin conexión actual del profesional (integration_id nulo) el evento solo sale si hubo conexión: la registra
  -- calendar_conexiones, o la prueba un id de evento guardado en el turno.
  return query
    select distinct x.integ, x.evento
      from (
        select (select ti.id
                  from public.tenant_integrations ti
                 where ti.tenant_id = b.tenant_id
                   and ti.integration_type = 'google_calendar'
                   and ti.professional_id = b.professional_id) as integ,
               coalesce(b.google_calendar_event_id, b.calendar_id_traspaso, replace(b.id::text, '-', '')) as evento,
               b.professional_id as profesional,
               b.google_calendar_event_id as guardado
          from public.bookings b
         where b.tenant_id = p_tenant_id
           and (b.google_calendar_event_id is not null or b.status <> 'pending')
           and (p_end_customer_id is null or b.end_customer_id = p_end_customer_id)
        union all
        -- Los ids que un retiro todavía no borró, o no pudo borrar: el turno ya se crea con otro.
        select (select ti.id
                  from public.tenant_integrations ti
                 where ti.tenant_id = r.tenant_id
                   and ti.integration_type = 'google_calendar'
                   and ti.professional_id = r.professional_id),
               e.event_id,
               r.professional_id,
               e.event_id
          from public.calendar_retiro_eventos e
          join public.calendar_retiros r on r.id = e.retiro_id and r.tenant_id = e.tenant_id
          join public.bookings b on b.tenant_id = e.tenant_id and b.id = e.booking_id
         where e.tenant_id = p_tenant_id
           and (p_end_customer_id is null or b.end_customer_id = p_end_customer_id)
      ) x
     where x.integ is not null
        or x.guardado is not null
        or exists (select 1
                     from public.calendar_conexiones c
                    where c.tenant_id = p_tenant_id and c.professional_id = x.profesional)
     order by 2, 1;
end
$$;
