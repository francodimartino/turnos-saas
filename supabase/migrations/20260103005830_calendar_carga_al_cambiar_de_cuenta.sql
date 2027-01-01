-- Al cambiar de cuenta de Google, los turnos futuros confirmados pasan al calendario nuevo (ARCHITECTURE.md §7.1).
--
-- Qué cambia: `store_professional_integration`, cuando reemplaza una conexión por otra cuenta de Google (las dos
-- conocidas), renueva el id con el que se crea el evento de cada turno futuro confirmado del profesional
-- (`bookings.calendar_id_traspaso`) y encola su fila `sincronizacion_calendar`. La primera conexión, reconectar la misma
-- cuenta o no conocer alguna de las dos no cambian ni encolan nada.
--
-- No es destructiva ni cambia permisos. Volver atrás: recrear `store_professional_integration` como en
-- 20260103005750.

-- Como en 20260103005750, encolando además los turnos futuros cuando cambia la cuenta de Google.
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
    -- Cada uno pasa a crearse con un id nuevo (el mismo para el panel, el bot y el enviador, así repetirlo no duplica):
    -- la cuenta nueva pudo haber sido retirada antes, y Google no deja reusar el id de un evento borrado. Va después del
    -- retiro, que anota los ids anteriores.
    update public.bookings b
       set calendar_id_traspaso = pg_catalog.replace(pg_catalog.gen_random_uuid()::text, '-', '')
     where b.tenant_id = v_ctx
       and b.professional_id = p_professional_id
       and b.status = 'confirmed'
       and pg_catalog.lower(b.time_range) > now();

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
