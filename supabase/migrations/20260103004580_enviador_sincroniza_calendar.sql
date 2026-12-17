-- El servicio enviador sincroniza Google Calendar de los turnos que cambia la web de reservas (§2.12, §6.4).
-- Migración aditiva: tres funciones nuevas con EXECUTE solo para `enviador`. No cambia ninguna tabla ni función
-- existente y el enviador sigue sin ningún privilegio sobre tablas.
--
-- La web de reservas encola una fila `sincronizacion_calendar` (destino 'negocio', params {booking_id}) en la misma
-- transacción de la reserva, la cancelación o el movimiento. Al procesarla, el enviador necesita leer el estado ACTUAL
-- del turno (no el del momento de encolar), guardar el id del evento de Google y dejar el fallo visible. Como el rol no
-- lee tablas, lo hace con estas tres funciones. Las tres exigen contexto de tenant y solo actúan sobre una fila del
-- outbox de ese tenant que siga `pending`, de plantilla `sincronizacion_calendar`: no sirven para tocar un turno que
-- ninguna fila de sincronización nombre. Parámetros p_* en inglés por paralelismo con sus hermanas del outbox
-- (resolve_outbox_delivery, registrar_entrega_outbox).
--
-- 1) leer_turno_calendar(p_outbox_id)
--    Una fila con lo que hace falta para armar el evento: id, estado, profesional, id del evento ya guardado, horario
--    VIGENTE (time_range: un cambio de horario pendiente de aprobación no lo toca, así que el evento sigue en el
--    horario original hasta que se aprueba), nombre del servicio, nombre del cliente (nulo si la ficha está
--    anonimizada), si la ficha está anonimizada y si el negocio está activo. Nunca devuelve teléfono ni email.
--    Sin filas si la fila del outbox no existe, no es de este tenant o no es de sincronización, o si el turno no
--    existe.
--
-- 2) guardar_evento_calendar(p_outbox_id, p_evento_id, p_evento_previo)
--    Guarda en bookings.google_calendar_event_id el id del evento (o lo borra con NULL, cuando el evento se retiró),
--    pero solo si el turno sigue teniendo el id que el enviador leyó (p_evento_previo, NULL si no tenía): si el bot o
--    el dashboard guardaron otro mientras el enviador hablaba con Google, no lo pisa y devuelve false, y el enviador
--    retira el evento que creó de más y converge al guardado.
--    Solo cambia el turno que nombra la fila del outbox. Devuelve true si cambió algo; false si ya tenía ese valor, si
--    cambió desde la lectura o si la fila no es de este tenant, no es de sincronización o ya no está pending. Un id vacío o de más de 1024
--    caracteres (el tope de Google) es un parámetro inválido.
--
-- 3) registrar_fallo_calendar(p_outbox_id, p_motivo, p_evento_id)
--    Deja visible en audit_log, con el actor 'system', que la sincronización no se pudo hacer: `calendar_sync_failed`
--    sobre el turno (metadata {estado, motivo}, igual que cuando falla desde el dashboard) y, si se pasa
--    p_evento_id (un evento que se quiso borrar y quedó en Google con los datos de la persona), también
--    `calendar_scrub_failed` con {event_id, motivo} (y integration_id si el profesional tiene integración, así el
--    reintento del job de purga puede limpiar el evento aunque ningún turno lo tenga guardado), que es lo que el panel
--    de administración lista y ese job reintenta. p_motivo es un código corto (letras minúsculas, números y guion bajo, hasta 40): nunca texto
--    libre ni datos de la persona. Devuelve true si registró.

-- ---------------------------------------------------------------------------
-- 1) leer_turno_calendar
-- ---------------------------------------------------------------------------
create function public.leer_turno_calendar(p_outbox_id uuid)
returns table (booking_id uuid, estado text, profesional_id uuid, evento_id text, inicio timestamptz, fin timestamptz,
               servicio text, cliente text, cliente_anonimizado boolean, tenant_activo boolean)
language plpgsql
stable
security definer
set search_path = ''
as $$
#variable_conflict use_column
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;

  return query
  select b.id,
         b.status::text,
         b.professional_id,
         b.google_calendar_event_id,
         lower(b.time_range),
         upper(b.time_range),
         s.name::text,
         case when ec.deleted_at is null then ec.name::text end,
         (ec.deleted_at is not null),
         (t.status = 'active')
    from public.notification_outbox o
    join public.tenants t on t.id = o.tenant_id
    join public.bookings b
      on b.tenant_id = o.tenant_id
     and b.id = case when o.params ->> 'booking_id' ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
                     then (o.params ->> 'booking_id')::uuid end
    join public.services s on s.tenant_id = b.tenant_id and s.id = b.service_id
    join public.end_customers ec on ec.tenant_id = b.tenant_id and ec.id = b.end_customer_id
   where o.id = p_outbox_id
     and o.tenant_id = v_ctx
     and o.status = 'pending'
     and o.destino = 'negocio'
     and o.template = 'sincronizacion_calendar';
end
$$;

revoke all on function public.leer_turno_calendar(uuid) from public, anon, authenticated, service_role;
grant execute on function public.leer_turno_calendar(uuid) to enviador;

-- ---------------------------------------------------------------------------
-- 2) guardar_evento_calendar
-- ---------------------------------------------------------------------------
create function public.guardar_evento_calendar(p_outbox_id uuid, p_evento_id text, p_evento_previo text)
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_filas integer;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;
  if p_evento_id is not null and length(p_evento_id) not between 1 and 1024 then
    raise exception 'id de evento invalido' using errcode = 'invalid_parameter_value';
  end if;

  update public.bookings b
     set google_calendar_event_id = p_evento_id
    from public.notification_outbox o
   where o.id = p_outbox_id
     and o.tenant_id = v_ctx
     and o.status = 'pending'
     and o.destino = 'negocio'
     and o.template = 'sincronizacion_calendar'
     and b.tenant_id = o.tenant_id
     and b.id = case when o.params ->> 'booking_id' ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
                     then (o.params ->> 'booking_id')::uuid end
     and b.google_calendar_event_id is not distinct from p_evento_previo
     and b.google_calendar_event_id is distinct from p_evento_id;
  get diagnostics v_filas = row_count;
  return v_filas = 1;
end
$$;

revoke all on function public.guardar_evento_calendar(uuid, text, text) from public, anon, authenticated, service_role;
grant execute on function public.guardar_evento_calendar(uuid, text, text) to enviador;

-- ---------------------------------------------------------------------------
-- 3) registrar_fallo_calendar
-- ---------------------------------------------------------------------------
create function public.registrar_fallo_calendar(p_outbox_id uuid, p_motivo text, p_evento_id text default null)
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_booking_id uuid;
  v_estado text;
  v_profesional uuid;
  v_integracion uuid;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;
  if p_motivo is null or p_motivo !~ '^[a-z0-9_]{1,40}$' then
    raise exception 'motivo invalido' using errcode = 'invalid_parameter_value';
  end if;
  if p_evento_id is not null and length(p_evento_id) not between 1 and 1024 then
    raise exception 'id de evento invalido' using errcode = 'invalid_parameter_value';
  end if;

  select b.id, b.status::text, b.professional_id
    into v_booking_id, v_estado, v_profesional
    from public.notification_outbox o
    join public.bookings b
      on b.tenant_id = o.tenant_id
     and b.id = case when o.params ->> 'booking_id' ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
                     then (o.params ->> 'booking_id')::uuid end
   where o.id = p_outbox_id
     and o.tenant_id = v_ctx
     and o.status = 'pending'
     and o.destino = 'negocio'
     and o.template = 'sincronizacion_calendar';
  if v_booking_id is null then
    return false;
  end if;

  perform public.audit_log_append(
    v_ctx, 'system', null, 'calendar_sync_failed', 'bookings', v_booking_id,
    jsonb_build_object('estado', v_estado, 'motivo', p_motivo));
  if p_evento_id is not null then
    select ti.id into v_integracion
      from public.tenant_integrations ti
     where ti.tenant_id = v_ctx and ti.integration_type = 'google_calendar' and ti.professional_id = v_profesional;
    perform public.audit_log_append(
      v_ctx, 'system', null, 'calendar_scrub_failed', null, null,
      jsonb_build_object('event_id', p_evento_id, 'motivo', p_motivo)
        || case when v_integracion is null then '{}'::jsonb else jsonb_build_object('integration_id', v_integracion) end);
  end if;
  return true;
end
$$;

revoke all on function public.registrar_fallo_calendar(uuid, text, text) from public, anon, authenticated, service_role;
grant execute on function public.registrar_fallo_calendar(uuid, text, text) to enviador;
