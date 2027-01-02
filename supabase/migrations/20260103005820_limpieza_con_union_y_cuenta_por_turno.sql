-- Dos ajustes de Google Calendar sobre 20260103005720 y 20260103005730.
--
--   * `calendar_scrub_debe_limpiarse` bloquea el turno en una sentencia y lo lee en otra: si esperó a una unión de
--     fichas, decide con el turno y la ficha nuevos en lugar de darlo por inexistente.
--   * `cerrar_retiro_calendar` cuenta en `eventos_sin_borrar` turnos y no ids anotados: desde que el retiro anota todos
--     los ids que puede tener un evento (20260103005750), un turno puede tener más de uno.
--
-- No borra datos ni cambia permisos. Volver atrás: recrear las dos funciones como en 20260103005720 y 20260103005730.

create or replace function public.calendar_scrub_debe_limpiarse(p_tenant_id uuid, p_event_id text, p_integration_id uuid default null)
returns text
language plpgsql
volatile
security definer
set search_path = ''
set application_name = 'cruza_negocios:purga'
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
  v_registro jsonb;
  v_booking uuid;
  v_estado text;
  v_profesional uuid;
  v_evento text;
  v_traspaso text;
  v_futuro boolean;
  v_anonimizada boolean;
  v_encontrado boolean;
  v_conexion_actual uuid;
  v_uuid constant text := '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$';
begin
  select a.metadata
    into v_registro
    from public.audit_log a
   where a.tenant_id = p_tenant_id
     and a.action in ('calendar_scrub_pending', 'calendar_scrub_failed', 'calendar_scrub_retry_failed')
     and a.metadata ->> 'event_id' = p_event_id
     and a.metadata ->> 'booking_id' ~ v_uuid
     and (p_integration_id is null or a.metadata ->> 'integration_id' is null
          or a.metadata ->> 'integration_id' = p_integration_id::text)
   order by a.chain_seq desc
   limit 1;
  if v_registro is null then
    return 'anonimizar';
  end if;
  v_booking := (v_registro ->> 'booking_id')::uuid;

  -- Con la fila del turno bloqueada: un cambio a medio confirmar se espera y se decide con lo que quedó. El bloqueo
  -- necesita el contexto del negocio, como cualquier escritura. Se bloquea en una sentencia y se lee en otra: tras
  -- esperar a una unión de fichas, una sola sentencia compararía el turno nuevo con la ficha vieja y no lo encontraría.
  perform pg_catalog.set_config('app.current_tenant_id', p_tenant_id::text, true);
  perform 1 from public.bookings b where b.tenant_id = p_tenant_id and b.id = v_booking
     for update;
  select b.status::text, b.professional_id, b.google_calendar_event_id, b.calendar_id_traspaso,
         lower(b.time_range) > now(), ec.deleted_at is not null
    into v_estado, v_profesional, v_evento, v_traspaso, v_futuro, v_anonimizada
    from public.bookings b
    join public.end_customers ec on ec.tenant_id = b.tenant_id and ec.id = b.end_customer_id
   where b.tenant_id = p_tenant_id and b.id = v_booking;
  v_encontrado := found;
  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  if not v_encontrado then
    return 'anonimizar';
  end if;
  select ti.id into v_conexion_actual from public.tenant_integrations ti
   where ti.tenant_id = p_tenant_id and ti.integration_type = 'google_calendar'
     and ti.professional_id = v_profesional;

  -- Vigente: uno de los ids de hoy, de un turno confirmado (o ya atendido, que conserva su evento), y no en el
  -- calendario de otra persona. Una conexión que ya no existe no es el calendario de nadie: decide el id.
  if v_estado not in ('confirmed', 'completed')
     or p_event_id <> all (public.calendar_ids_vigentes(v_booking, v_evento, v_traspaso))
     or exists (select 1 from public.tenant_integrations ti
                 where ti.tenant_id = p_tenant_id and ti.id = p_integration_id
                   and ti.id is distinct from v_conexion_actual) then
    -- El id a borrar es también el vigente de la persona nueva: pueden ser el mismo Google. El turno pasa a un id que
    -- el enviador va a crear, y este queda anotado además en su conexión, por si son calendarios distintos.
    if v_evento = p_event_id and v_estado = 'confirmed' and v_futuro then
      if v_conexion_actual is not null then
        perform pg_catalog.set_config('app.current_tenant_id', p_tenant_id::text, true);
        update public.bookings b
           set google_calendar_event_id = pg_catalog.replace(pg_catalog.gen_random_uuid()::text, '-', '')
         where b.tenant_id = p_tenant_id and b.id = v_booking
           -- si cambió desde que se leyó, ese otro evento no se pisa
           and b.google_calendar_event_id = p_event_id and b.professional_id = v_profesional;
        if found then
          perform public.audit_log_append(p_tenant_id, 'system', null, 'calendar_scrub_pending', 'bookings', v_booking,
            jsonb_build_object('event_id', p_event_id, 'integration_id', v_conexion_actual,
                               'professional_id', v_profesional, 'booking_id', v_booking, 'motivo', 'traspaso'));
          perform public.encolar_aviso_negocio('sincronizacion_calendar',
            jsonb_build_object('booking_id', v_booking), 0);
        end if;
        perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
      end if;
    end if;
    return 'borrar';
  end if;
  if v_anonimizada then
    return 'anonimizar';
  end if;
  return 'vigente';
end
$$;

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
  -- Un turno puede tener varios ids anotados (los que su evento puede tener): se cuenta una vez.
  with q as (
    delete from public.calendar_retiro_eventos e where e.retiro_id = p_id and e.tenant_id = v_ctx
    returning e.booking_id
  )
  select count(distinct q.booking_id)::integer into v_quedan from q;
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
