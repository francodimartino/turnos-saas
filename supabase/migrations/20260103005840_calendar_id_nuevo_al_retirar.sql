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
--     `calendar_scrub_targets_core` los suma.
--   * `anonymize_end_customer_core`, el paso común al panel, el bot, la web y la purga, anota la limpieza pendiente de
--     esos ids con su turno; `cerrar_retiro_calendar` hace lo mismo si la ficha se borró con el retiro pendiente.
--   * `calendar_eventos_en_retiros` dice desde qué conexión se alcanza cada id: ninguna si la actual es de otra cuenta
--     de Google, para que no se dé por limpio lo que no se tocó.
--   * `calendar_conexion_del_turno` hace lo mismo con el evento de un turno que ya había pasado al cambiar de cuenta.
--   * `calendar_cerrar_limpiados` (panel, bot y purga) cierra lo que la limpieza inmediata sí alcanzó.
--   * Lo anotado como `cuenta_anterior` solo lo cierra un registro sin conexión o que incluya las que no la dicen:
--     `discard_calendar_scrub`, `record_calendar_scrub_result` y `calendar_cerrar_limpiados` marcan eso solo si su
--     conexión es la del evento (`calendar_conexion_del_evento`). El descarte, además, lee los retiros del negocio.
--   * Al purgar un negocio no se anota nada: la purga limpia antes y registra ella lo que falla.
--
-- Conectar sigue sin cargar lo ya agendado. No es destructiva. El único permiso que suma es EXECUTE de
-- `calendar_cerrar_limpiados` para `bot_service`, `dashboard_service` y `purge_job`. Volver atrás: recrear las
-- funciones como en 20260103004600, 20260103005750, 20260103005720, 20260103005770, 20260103005820 y
-- 20260103005830, y borrar las nuevas.

-- Los ids que los retiros guardan de los turnos (por borrar, o que no se pudieron borrar), con la conexión desde la que
-- se alcanzan: la actual del profesional, salvo que sea de otra cuenta de Google que la del retiro (ahí Google contesta
-- que el evento no existe y se daría por limpio). Sin saber alguna de las dos cuentas, la actual. Quien llama pone el
-- contexto del negocio.
create function public.calendar_eventos_en_retiros(p_tenant_id uuid, p_end_customer_id uuid)
returns table (retiro_id uuid, estado text, booking_id uuid, event_id text, professional_id uuid, integration_id uuid)
language sql
stable
set search_path = ''
as $$
  select r.id, r.estado, e.booking_id, e.event_id, r.professional_id,
         (select ti.id
            from public.tenant_integrations ti
           where ti.tenant_id = r.tenant_id
             and ti.integration_type = 'google_calendar'
             and ti.professional_id = r.professional_id
             and (ti.config ->> 'cuenta_google' = r.cuenta_google) is not false)
    from public.calendar_retiro_eventos e
    join public.calendar_retiros r on r.id = e.retiro_id and r.tenant_id = e.tenant_id
    join public.bookings b on b.tenant_id = e.tenant_id and b.id = e.booking_id
   where e.tenant_id = p_tenant_id
     and (p_end_customer_id is null or b.end_customer_id = p_end_customer_id)
$$;

-- La conexión desde la que se alcanza el evento de un turno: la actual del profesional, salvo que el turno ya hubiera
-- pasado cuando se retiró una cuenta de Google distinta (su evento quedó en esa: el retiro solo se lleva los futuros).
-- Cuenta el primer retiro posterior al inicio del turno. Sin saber alguna de las dos cuentas, la actual.
create function public.calendar_conexion_del_turno(p_tenant_id uuid, p_professional_id uuid, p_inicio timestamptz)
returns uuid
language sql
stable
set search_path = ''
as $$
  select ti.id
    from public.tenant_integrations ti
   where ti.tenant_id = p_tenant_id
     and ti.integration_type = 'google_calendar'
     and ti.professional_id = p_professional_id
     and (ti.config ->> 'cuenta_google' = (
            select r.cuenta_google
              from public.calendar_retiros r
             where r.tenant_id = p_tenant_id and r.professional_id = p_professional_id and r.creado_at >= p_inicio
             order by r.creado_at, r.id
             limit 1)) is not false
$$;

-- La conexión del turno que guarda ese id de evento: la que la cola le asigna a una anotación que no la dice.
create function public.calendar_conexion_del_evento(p_tenant_id uuid, p_event_id text)
returns uuid
language sql
stable
set search_path = ''
as $$
  select x.conexion
    from (select b.id,
                 public.calendar_conexion_del_turno(b.tenant_id, b.professional_id, pg_catalog.lower(b.time_range))
                   as conexion
            from public.bookings b
           where b.tenant_id = p_tenant_id and b.google_calendar_event_id = p_event_id) x
   where x.conexion is not null
   order by x.id
   limit 1
$$;

-- Anota la limpieza pendiente de lo que un retiro ya cerrado no borró de las fichas borradas. Sin conexión no lleva
-- profesional: otro retiro suyo la daría por resuelta. Suma los turnos pasados cuyo evento quedó en una cuenta anterior.
-- En un negocio en purga no anota: la purga limpia los eventos antes y registra ella lo que falla.
create function public.calendar_anotar_sin_borrar(p_tenant_id uuid, p_end_customer_id uuid, p_retiro_id uuid default null)
returns void
language plpgsql
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
begin
  if exists (select 1 from public.tenants t where t.id = p_tenant_id and t.status in ('purging', 'purged')) then
    return;
  end if;
  perform pg_catalog.set_config('app.current_tenant_id', p_tenant_id::text, true);
  perform public.audit_log_append(
      p_tenant_id, 'system', null, 'calendar_scrub_pending', 'bookings', x.booking_id,
      jsonb_strip_nulls(jsonb_build_object(
        'event_id', x.event_id, 'booking_id', x.booking_id, 'integration_id', x.integration_id,
        'professional_id', case when x.integration_id is not null then x.professional_id end,
        'motivo', 'retiro_sin_borrar')))
    from public.calendar_eventos_en_retiros(p_tenant_id, p_end_customer_id) x
    join public.bookings b on b.tenant_id = p_tenant_id and b.id = x.booking_id
    join public.end_customers ec on ec.tenant_id = p_tenant_id and ec.id = b.end_customer_id
   where x.estado <> 'pendiente'
     and ec.deleted_at is not null
     and (p_retiro_id is null or x.retiro_id = p_retiro_id);
  -- Solo al borrar la ficha: hay una conexión, pero no es la de la cuenta donde quedó el evento.
  if p_retiro_id is null then
    perform public.audit_log_append(
        p_tenant_id, 'system', null, 'calendar_scrub_pending', 'bookings', b.id,
        jsonb_build_object('event_id', b.google_calendar_event_id, 'booking_id', b.id, 'motivo', 'cuenta_anterior'))
      from public.bookings b
      join public.end_customers ec on ec.tenant_id = b.tenant_id and ec.id = b.end_customer_id
     where b.tenant_id = p_tenant_id
       and (p_end_customer_id is null or b.end_customer_id = p_end_customer_id)
       and ec.deleted_at is not null
       and b.google_calendar_event_id is not null
       and exists (select 1 from public.tenant_integrations ti
                    where ti.tenant_id = b.tenant_id and ti.integration_type = 'google_calendar'
                      and ti.professional_id = b.professional_id)
       and public.calendar_conexion_del_turno(b.tenant_id, b.professional_id, pg_catalog.lower(b.time_range)) is null;
  end if;
  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
end
$$;

revoke all on function public.calendar_eventos_en_retiros(uuid, uuid)
  from public, anon, authenticated, service_role;
revoke all on function public.calendar_anotar_sin_borrar(uuid, uuid, uuid)
  from public, anon, authenticated, service_role;
revoke all on function public.calendar_conexion_del_turno(uuid, uuid, timestamptz)
  from public, anon, authenticated, service_role;
revoke all on function public.calendar_conexion_del_evento(uuid, text)
  from public, anon, authenticated, service_role;

-- Cierra las limpiezas pendientes de los eventos que se acaban de reescribir (pares conexión y evento). Solo escribe por
-- las que estaban pendientes: cada registro cierra la de su conexión y, si esa es la que alcanza el evento
-- (`calendar_conexion_del_evento`), también lo anotado sin conexión.
create function public.calendar_cerrar_limpiados_core(
  p_tenant_id uuid, p_integration_ids uuid[], p_event_ids text[], p_actor_type text
)
returns void
language plpgsql
set search_path = ''
as $$
declare
  v_actor_id uuid := nullif(current_setting('app.current_actor_id', true), '')::uuid;
  v_previo text := current_setting('app.current_tenant_id', true);
begin
  if p_actor_type is null or p_actor_type not in ('bot', 'staff', 'system') then
    raise exception 'rol no autorizado para cerrar limpiezas' using errcode = 'insufficient_privilege';
  end if;
  if p_tenant_id is null then
    raise exception 'tenant_id requerido' using errcode = 'invalid_parameter_value';
  end if;
  if p_actor_type = 'system' then
    if not exists (select 1 from public.list_tenants_due_for_purge() l where l.tenant_id = p_tenant_id) then
      raise exception 'purga rechazada: el negocio no está por purgarse' using errcode = 'check_violation';
    end if;
  elsif p_tenant_id is distinct from nullif(v_previo, '')::uuid then
    raise exception 'tenant mismatch: el tenant pedido no es el del contexto'
      using errcode = 'insufficient_privilege';
  end if;

  perform pg_catalog.set_config('app.current_tenant_id', p_tenant_id::text, true);
  perform public.audit_log_append(
      p_tenant_id, p_actor_type, v_actor_id, 'calendar_scrub_resolved', 'tenants', p_tenant_id,
      jsonb_build_object('event_id', c.event_id, 'integration_id', c.integration_id, 'por_conexion', true,
        -- también las anotadas sin conexión, si esta es la del turno que guarda el id (como en la cola)
        'incluye_sin_conexion',
        coalesce(c.integration_id = public.calendar_conexion_del_evento(p_tenant_id, c.event_id), false)))
    from public.calendar_scrubs_pending_core(p_tenant_id) c
    join unnest(p_integration_ids, p_event_ids) as l (integration_id, event_id)
      on l.integration_id = c.integration_id and l.event_id = c.event_id;
  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
end
$$;

create function public.calendar_cerrar_limpiados(p_tenant_id uuid, p_integration_ids uuid[], p_event_ids text[])
returns void
language plpgsql
volatile
security definer
set search_path = ''
as $$
begin
  perform public.calendar_cerrar_limpiados_core(
    p_tenant_id, p_integration_ids, p_event_ids, public.audit_actor_type(session_user));
end
$$;

revoke all on function public.calendar_cerrar_limpiados_core(uuid, uuid[], text[], text)
  from public, anon, authenticated, service_role;
revoke all on function public.calendar_cerrar_limpiados(uuid, uuid[], text[])
  from public, anon, authenticated, service_role;
grant execute on function public.calendar_cerrar_limpiados(uuid, uuid[], text[])
  to bot_service, dashboard_service, purge_job;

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
  -- Lo que quedó de una ficha borrada mientras el retiro estaba pendiente.
  perform public.calendar_anotar_sin_borrar(v_ctx, null, p_id);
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
  -- Sin conexión desde la que alcanzarlo (integration_id nulo: no hay una actual, o es de otra cuenta que la del
  -- evento) el evento solo sale si hubo conexión: la registra calendar_conexiones, o la prueba un id de evento
  -- guardado en el turno. Un turno pasado sin id anterior a un cambio de cuenta sale así a propósito: una creación
  -- cuya respuesta se perdió pudo dejar el evento, y se prefiere un pendiente de más a ocultarlo.
  return query
    select distinct x.integ, x.evento
      from (
        select public.calendar_conexion_del_turno(b.tenant_id, b.professional_id, pg_catalog.lower(b.time_range))
                 as integ,
               coalesce(b.google_calendar_event_id, b.calendar_id_traspaso, replace(b.id::text, '-', '')) as evento,
               b.professional_id as profesional,
               b.google_calendar_event_id as guardado
          from public.bookings b
         where b.tenant_id = p_tenant_id
           and (b.google_calendar_event_id is not null or b.status <> 'pending')
           and (p_end_customer_id is null or b.end_customer_id = p_end_customer_id)
        union all
        -- Los ids que un retiro todavía no borró, o no pudo borrar: el turno ya se crea con otro.
        select c.integration_id, c.event_id, c.professional_id, c.event_id
          from public.calendar_eventos_en_retiros(p_tenant_id, p_end_customer_id) c
         -- De un retiro pendiente sin conexión que lo alcance no se anota nada todavía: lo borra el retiro y, si no
         -- puede, se anota al cerrarse. Al purgar el negocio sale todo: los retiros se van con él.
         where p_end_customer_id is null or c.estado <> 'pendiente' or c.integration_id is not null
      ) x
     where x.integ is not null
        or x.guardado is not null
        or exists (select 1
                     from public.calendar_conexiones c
                    where c.tenant_id = p_tenant_id and c.professional_id = x.profesional)
     order by 2, 1;
end
$$;

-- Como en 20260103004600, anotando lo que los retiros de Calendar no borraron.
create or replace function public.anonymize_end_customer_core(p_id uuid, p_actor_type text, p_actor_id uuid)
returns void
language plpgsql
set search_path = ''
as $$
declare
  v_caller_tenant uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_tenant_id uuid;
  v_cancelados integer;
  v_canal_chat text;
  v_identificador_chat text;
  v_hash text;
  v_pedido_canal text := nullif(current_setting('app.requesting_channel', true), '');
  v_pedido_id text := nullif(current_setting('app.requesting_channel_user_id', true), '');
begin
  if p_actor_type is null or p_actor_type not in ('bot', 'staff', 'web', 'platform_admin', 'system') then
    raise exception 'actor_type no autorizado para anonimizar' using errcode = 'insufficient_privilege';
  end if;

  if p_actor_type in ('platform_admin', 'system') then
    select ec.tenant_id
      into v_tenant_id
      from public.end_customers ec
     where ec.id = p_id
       for update;
    if not found then
      raise exception 'end_customer inexistente' using errcode = 'no_data_found';
    end if;
  else
    -- NULL <> tenant no dispararía la excepción (NULL se trata como false en un IF): se exige no nulo
    if v_caller_tenant is null then
      raise exception 'tenant mismatch: contexto de tenant requerido' using errcode = 'insufficient_privilege';
    end if;
    select ec.tenant_id
      into v_tenant_id
      from public.end_customers ec
     where ec.id = p_id and ec.tenant_id = v_caller_tenant
       for update;
    if not found then
      raise exception 'tenant mismatch: end_customer inexistente o de otro tenant'
        using errcode = 'insufficient_privilege';
    end if;
  end if;

  -- El canal de chat (telegram o whatsapp) de la persona vive en canales_cliente. La ficha guarda un único
  -- pseudónimo: el del canal desde el que se pidió el borrado (el bot lo informa en app.requesting_channel y
  -- app.requesting_channel_user_id, y solo vale si ese canal es de esta ficha), para que el recontacto funcione desde
  -- esa cuenta; sin ese dato, el de Telegram y, si no, el más antiguo.
  select cc.canal, cc.identificador
    into v_canal_chat, v_identificador_chat
    from public.canales_cliente cc
   where cc.tenant_id = v_tenant_id
     and cc.end_customer_id = p_id
     and cc.canal in ('telegram', 'whatsapp')
   order by (cc.canal = v_pedido_canal and cc.identificador = v_pedido_id) desc,
            (cc.canal = 'telegram') desc, cc.created_at, cc.id
   limit 1;

  -- Sin la clave HMAC en Vault (o con más de una) pseudonymize_channel_user devuelve NULL: falla cerrada, antes de
  -- tocar nada, en vez de anonimizar sin dejar el pseudónimo.
  if v_identificador_chat is not null then
    v_hash := public.pseudonymize_channel_user(v_tenant_id, v_canal_chat, v_identificador_chat);
    if v_hash is null then
      raise exception 'no se pudo calcular el pseudónimo del canal: falta la clave en Vault o hay más de una'
        using errcode = 'check_violation';
    end if;
  end if;

  -- Idempotente: sin canal de chat (ya anonimizado o sin canal) se conserva el pseudónimo que ya tuviera.
  update public.end_customers ec
     set phone = null,
         name = null,
         email = null,
         politica_version = null,
         politica_aceptada_at = null,
         extra_data = '{}'::jsonb,
         deleted_at = coalesce(ec.deleted_at, now()),
         channel_user_hash = coalesce(v_hash, ec.channel_user_hash)
   where ec.id = p_id;

  -- Los eventos que un retiro de Calendar no pudo borrar siguen con el nombre: quedan anotados para limpiar.
  perform public.calendar_anotar_sin_borrar(v_tenant_id, p_id);

  -- copias de PII fuera de end_customers (§2.10)

  -- datos del pagador en el payload crudo del webhook (de los bookings y packs del cliente);
  -- provider_payment_id y el resto del payload se conservan: permiten consultar el pago en Mercado Pago
  update public.payments p
     set webhook_payload = (((p.webhook_payload - 'payer') #- '{additional_info,payer}') #- '{card,cardholder}')
   where p.tenant_id = v_tenant_id
     and p.webhook_payload is not null
     and ((p.payable_type = 'booking_deposit'
           and p.payable_id in (select b.id from public.bookings b
                                 where b.tenant_id = v_tenant_id and b.end_customer_id = p_id))
          or (p.payable_type = 'booking_pack'
              and p.payable_id in (select bp.id from public.booking_packs bp
                                    where bp.tenant_id = v_tenant_id and bp.end_customer_id = p_id)));

  update public.notifications_log nl
     set last_error = null
   where nl.end_customer_id = p_id and nl.tenant_id = v_tenant_id;

  -- avisos pendientes de enviar (notification_outbox): se borran, no se anonimizan; la anonimización los descarta
  delete from public.notification_outbox o
   where o.end_customer_id = p_id and o.tenant_id = v_tenant_id;

  -- sesiones de todos los canales de chat de la ficha (con el identificador en claro), antes de borrar los canales
  delete from public.bot_sessions bs
   using public.canales_cliente cc
   where cc.tenant_id = v_tenant_id
     and cc.end_customer_id = p_id
     and bs.tenant_id = v_tenant_id
     and bs.channel = cc.canal
     and bs.channel_user_id = cc.identificador;

  -- canales de la ficha (canales_cliente): guardan el identificador en claro (p. ej. el id de Telegram), así que se
  -- borran; la unicidad (tenant, canal, identificador) queda libre
  delete from public.canales_cliente cc
   where cc.end_customer_id = p_id and cc.tenant_id = v_tenant_id;

  -- acceso web: las sesiones de la ficha y los códigos que se pidieron para ella
  delete from public.sesiones_web sw
   where sw.tenant_id = v_tenant_id and sw.end_customer_id = p_id;
  delete from public.codigos_web cw
   where cw.tenant_id = v_tenant_id and cw.end_customer_id = p_id;

  -- turnos futuros pendientes: se cancelan y liberan el horario (decisión de §3.5). La sesión del pack, si
  -- usaban una, la devuelve el trigger AFTER UPDATE de bookings, nunca esta función. Los confirmed quedan:
  -- el dashboard los muestra "sin cliente identificable" (end_customers.deleted_at).
  update public.bookings b
     set status = 'cancelled',
         pending_expires_at = null
   where b.tenant_id = v_tenant_id
     and b.end_customer_id = p_id
     and b.status = 'pending'
     and lower(b.time_range) > now();
  get diagnostics v_cancelados = row_count;


  -- constancia del borrado: fecha, actor y campos, sin retener ningún valor original
  perform public.audit_log_append(
    v_tenant_id, p_actor_type, p_actor_id, 'anonymize_end_customer', 'end_customers', p_id,
    jsonb_build_object('fields_anonymized',
      jsonb_build_array('phone', 'name', 'email', 'extra_data', 'channel_user_id', 'politica_version',
                        'politica_aceptada_at', 'payments.payer', 'notifications_log.last_error',
                        'notification_outbox', 'canales_cliente', 'sesiones_web', 'codigos_web'),
      'bookings_cancelled', v_cancelados));
end
$$;

-- Como en 20260103005770, tomando la conexión del turno con `calendar_conexion_del_turno`.
create or replace function public.calendar_scrubs_pending_core(p_tenant_id uuid default null, p_event_id text default null)
returns table (tenant_id uuid, integration_id uuid, event_id text, attempts integer,
               first_failed_at timestamptz, last_failed_at timestamptz, last_motivo text)
language sql
stable
set search_path = ''
as $$
  with filas as (
    select a.tenant_id, a.metadata ->> 'event_id' as event_id, a.action, a.chain_seq, a.created_at,
           a.metadata ->> 'motivo' as motivo,
           case when a.metadata ->> 'integration_id' ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                then (a.metadata ->> 'integration_id')::uuid end as integration_id,
           -- descarte por conexión: cierra solo la suya
           (a.metadata ->> 'por_conexion') is not distinct from 'true' as por_conexion,
           (a.metadata ->> 'incluye_sin_conexion') is not distinct from 'true' as incluye_sin_conexion
      from public.audit_log a
     where a.action in ('calendar_scrub_pending', 'calendar_scrub_failed', 'calendar_scrub_retry_failed',
                        'calendar_scrub_resolved', 'calendar_scrub_discarded')
       and a.tenant_id is not null
       and a.metadata ->> 'event_id' is not null
       and (p_tenant_id is null or a.tenant_id = p_tenant_id)
       and (p_event_id is null or a.metadata ->> 'event_id' = p_event_id)
  ), pendientes as (
    -- sin conexión anotada se toma la del turno que guarda ese id
    select f.tenant_id, f.event_id, f.chain_seq, f.created_at, f.motivo,
           coalesce(f.integration_id,
                    public.calendar_conexion_del_evento(f.tenant_id, f.event_id)) as integration_id
      from filas f
     where f.action in ('calendar_scrub_pending', 'calendar_scrub_failed', 'calendar_scrub_retry_failed')
       -- Una resolución, o un descarte de todas, sin conexión cierra todas; con conexión, la suya y las que no la dicen.
       -- Uno «por conexión» (el descarte elegido o el cierre de lo reescrito) cierra la suya y, si las que no la dicen
       -- son de esa, también esas.
       and not exists (select 1 from filas ok
                        where ok.action in ('calendar_scrub_resolved', 'calendar_scrub_discarded')
                          and ok.tenant_id = f.tenant_id and ok.event_id = f.event_id and ok.chain_seq > f.chain_seq
                          -- Lo anotado como `cuenta_anterior` es la excepción: solo lo cierra un registro sin conexión
                          -- o que incluya las que no la dicen, no lo hecho en la cuenta actual.
                          and case when f.motivo = 'cuenta_anterior'
                                   then ok.integration_id is null or ok.incluye_sin_conexion
                                   when ok.por_conexion
                                   then f.integration_id is not distinct from ok.integration_id
                                        or (ok.incluye_sin_conexion and f.integration_id is null)
                                   else ok.integration_id is null or f.integration_id is null
                                        or ok.integration_id = f.integration_id end)
  )
  select p.tenant_id, p.integration_id, p.event_id,
         count(*)::integer,
         min(p.created_at),
         max(p.created_at),
         left((array_agg(p.motivo order by p.chain_seq desc))[1], 200)
    from pendientes p
   group by p.tenant_id, p.event_id, p.integration_id
   order by min(p.created_at), p.tenant_id, p.event_id, p.integration_id
$$;

-- Como en 20260103005720, marcando si cierra también las anotadas sin conexión.
create or replace function public.record_calendar_scrub_result(
  p_tenant_id uuid, p_event_id text, p_resuelta boolean, p_motivo text default null,
  p_integration_id uuid default null)
returns void
language plpgsql
volatile
security definer
set search_path = ''
set application_name = 'cruza_negocios:purga'
as $$
declare
  v_fila record;
  v_motivo text := left(nullif(btrim(coalesce(p_motivo, '')), ''), 200);
begin
  if p_tenant_id is null or p_event_id is null or btrim(p_event_id) = '' or p_resuelta is null then
    raise exception 'tenant_id, event_id y resuelta son obligatorios' using errcode = 'invalid_parameter_value';
  end if;
  if not p_resuelta and v_motivo is null then
    raise exception 'un reintento fallido requiere motivo' using errcode = 'invalid_parameter_value';
  end if;

  perform pg_advisory_xact_lock(hashtextextended('calendar_scrub:' || p_tenant_id::text || ':' || p_event_id, 0));

  select * into v_fila from public.calendar_scrubs_pending_core(p_tenant_id, p_event_id) c
   where p_integration_id is null or c.integration_id is null or c.integration_id = p_integration_id
   order by (c.integration_id is distinct from p_integration_id)
   limit 1;
  if not found then
    raise exception 'limpieza inexistente o ya resuelta' using errcode = 'no_data_found';
  end if;

  if p_resuelta then
    perform public.audit_log_append(p_tenant_id, 'system', null, 'calendar_scrub_resolved', 'tenants', p_tenant_id,
      jsonb_strip_nulls(jsonb_build_object('event_id', p_event_id, 'integration_id', v_fila.integration_id))
        || jsonb_build_object('incluye_sin_conexion', coalesce(
             v_fila.integration_id = public.calendar_conexion_del_evento(p_tenant_id, p_event_id), false)));
  else
    perform public.audit_log_append(p_tenant_id, 'system', null, 'calendar_scrub_retry_failed', 'tenants',
      p_tenant_id,
      jsonb_strip_nulls(jsonb_build_object('event_id', p_event_id, 'integration_id', v_fila.integration_id,
                                           'motivo', v_motivo, 'attempt', v_fila.attempts + 1)));
  end if;
end
$$;

-- Como en 20260103005770, leyendo en el contexto del negocio pedido y con la conexión del evento.
create or replace function public.discard_calendar_scrub(
  p_tenant_id uuid, p_event_id text, p_motivo text,
  p_integration_id uuid default null, p_por_conexion boolean default false)
returns void
language plpgsql
volatile
security definer
set search_path = ''
set application_name = 'cruza_negocios:plataforma'
as $$
declare
  v_fila record;
  v_motivo text := left(nullif(btrim(coalesce(p_motivo, '')), ''), 200);
  v_actor_id uuid := nullif(current_setting('app.current_actor_id', true), '')::uuid;
  -- Sin conexión y sin `p_por_conexion` se descartan todas; con `p_por_conexion`, una conexión nula es la limpieza que
  -- no la tiene.
  v_por_conexion boolean := coalesce(p_por_conexion, false) or p_integration_id is not null;
  v_incluye_sin_conexion boolean := false;
  v_registro jsonb;
  v_previo text := current_setting('app.current_tenant_id', true);
begin
  if p_tenant_id is null or p_event_id is null or btrim(p_event_id) = '' or v_motivo is null then
    raise exception 'tenant_id, event_id y motivo son obligatorios' using errcode = 'invalid_parameter_value';
  end if;

  -- La capacidad de plataforma no ve los retiros: la cola los necesita, así que se lee en el contexto del negocio.
  perform pg_catalog.set_config('app.current_tenant_id', p_tenant_id::text, true);

  perform pg_advisory_xact_lock(hashtextextended('calendar_scrub:' || p_tenant_id::text || ':' || p_event_id, 0));

  select * into v_fila from public.calendar_scrubs_pending_core(p_tenant_id, p_event_id) c
   where not v_por_conexion or c.integration_id is not distinct from p_integration_id;
  if not found then
    raise exception 'limpieza inexistente o ya resuelta' using errcode = 'no_data_found';
  end if;

  v_registro := jsonb_build_object('event_id', p_event_id, 'motivo', v_motivo);
  if v_por_conexion then
    -- Las anotaciones sin conexión se cuentan en la del turno que guarda el id (como en la cola): si es esta, se van
    -- con ella.
    v_incluye_sin_conexion := p_integration_id = public.calendar_conexion_del_evento(p_tenant_id, p_event_id);
    v_registro := v_registro || jsonb_strip_nulls(jsonb_build_object('integration_id', p_integration_id))
      || jsonb_build_object('por_conexion', true, 'incluye_sin_conexion', coalesce(v_incluye_sin_conexion, false));
  end if;

  perform public.audit_log_append(p_tenant_id, 'platform_admin', v_actor_id, 'calendar_scrub_discarded', 'tenants',
    p_tenant_id, v_registro);
  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
end
$$;
