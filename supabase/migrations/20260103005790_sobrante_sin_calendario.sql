-- La fila de un traspaso superado anota una limpieza de su destino solo si esa persona pudo crear el evento: tiene
-- Google Calendar conectado, o lo tuvo desde que se encoló la fila.
--
-- No borra datos ni cambia permisos. Volver atrás: recrear `registrar_sobrante_calendar` como en 20260103005690.

create or replace function public.registrar_sobrante_calendar(
  p_outbox_id uuid, p_evento_id text, p_motivo text, p_profesional_id uuid default null
)
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_booking_id uuid;
  v_integracion uuid;
  v_profesional uuid;
  v_encolada timestamptz;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;
  if p_motivo is null or p_motivo !~ '^[a-z0-9_]{1,40}$' then
    raise exception 'motivo invalido' using errcode = 'invalid_parameter_value';
  end if;
  if p_evento_id is null or length(p_evento_id) not between 1 and 1024 then
    raise exception 'id de evento invalido' using errcode = 'invalid_parameter_value';
  end if;
  if not exists (
    select 1 from public.notification_outbox o
     where o.id = p_outbox_id and o.tenant_id = v_ctx
       and o.destino = 'negocio' and o.template = 'sincronizacion_calendar'
  ) then
    return false;
  end if;
  -- Registra el id tal cual, sin pasar por `calendar_registrar_fallo`: esa función anula el id cuando el profesional no
  -- tiene integración y el turno no guarda ese id, justo el caso de un evento recién creado cuando Calendar se
  -- desconectó. La limpieza diaria decide con la regla vigente si hay algo que tocar; sin integración queda a la vista.
  select b.id, ti.id, coalesce(p_profesional_id, b.professional_id), o.created_at
    into v_booking_id, v_integracion, v_profesional, v_encolada
    from public.notification_outbox o
    left join public.bookings b
      on b.tenant_id = o.tenant_id
     and b.id = case when o.params ->> 'booking_id' ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
                     then (o.params ->> 'booking_id')::uuid end
    left join public.tenant_integrations ti
      on ti.tenant_id = o.tenant_id and ti.integration_type = 'google_calendar' and ti.professional_id = coalesce(p_profesional_id, b.professional_id)
   where o.id = p_outbox_id;
  -- Un traspaso superado pregunta por quien era su destino. Sin conexión ahora ni desde que se encoló la fila, no pudo
  -- crear el evento: anotarlo dejaría una limpieza sin calendario donde borrar, que alerta hasta que alguien la descarta.
  if p_motivo = 'traspaso' and v_integracion is null and not exists (
    select 1 from public.calendar_conexiones c
     where c.tenant_id = v_ctx and c.professional_id = v_profesional
       and (c.desconectada_at is null or c.desconectada_at >= v_encolada)
  ) then
    return true;
  end if;
  perform public.audit_log_append(
    v_ctx, 'system', null, 'calendar_scrub_failed', null, null,
    jsonb_build_object('event_id', p_evento_id, 'motivo', p_motivo)
      || case when v_booking_id is null then '{}'::jsonb else jsonb_build_object('booking_id', v_booking_id) end
      || case when v_profesional is null then '{}'::jsonb else jsonb_build_object('professional_id', v_profesional) end
      || case when v_integracion is null then '{}'::jsonb else jsonb_build_object('integration_id', v_integracion) end);
  return true;
end
$$;
