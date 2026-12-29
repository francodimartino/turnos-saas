-- El enviador guarda el evento de Calendar y cierra una sincronización fallida solo si todavía tiene el reclamo
-- de la fila (§6.4).
--
-- Antes: `guardar_evento_calendar` y `registrar_fallo_calendar` filtraban solo por `status = 'pending'`. Una instancia
-- que se trababa más allá de su arriendo (pausa del recolector, VM congelada, base lenta) y despertaba después de que
-- otra reclamara la fila podía guardar el id de un evento en el turno, o cerrar la fila `failed` y dejar su registro en
-- `audit_log`, pisando a la nueva dueña de la fila.
--
-- Ahora: cada reclamo de `claim_notification_outbox` suma uno a `attempts` y lo devuelve; ese número es el token del
-- reclamo (crece con cada reclamo de la fila, así que el de una instancia que perdió el arriendo ya no coincide). Las
-- dos funciones reciben el `attempts` de la fila que reclamó el enviador (segundo parámetro) y solo escriben si la
-- fila sigue `pending` Y su `attempts` es ese número. Con el reclamo perdido devuelven `false` y no cambian nada (ni
-- el turno, ni la fila, ni el `audit_log`).
--
-- 1) guardar_evento_calendar(p_outbox_id, p_reclamo, p_evento_id, p_evento_previo)
-- 2) registrar_fallo_calendar(p_outbox_id, p_reclamo, p_motivo, p_evento_id, p_inferir_evento)
-- 3) calendar_reclamo_vigente(p_outbox_id, p_reclamo): `vigente` es `true` si la fila sigue `pending` con ese `attempts`,
--    y trae el turno como `leer_turno_calendar` aunque la fila ya esté cerrada. Es la señal explícita con la que el
--    enviador distingue "perdí el reclamo" de "el turno cambió de id" cuando `guardar_evento_calendar` devuelve `false`
--    (no lo infiere del estado del turno) y le da el turno vigente para dejar el evento como corresponde.
-- 4) registrar_sobrante_calendar(p_outbox_id, p_evento_id, p_motivo): deja el `calendar_scrub_failed` de un evento que
--    quien perdió el reclamo no pudo retirar, con el id tal cual aunque no haya integración ni el turno lo guarde.
--
-- Orden de despliegue: las firmas viejas de las dos funciones se borran en esta misma migración y no se conservan. El
-- enviador anterior falla al guardar o registrar entre la migración y su redeploy; se acepta porque es un único
-- proceso y esas fallas no pierden nada: el guardado fallido deja la fila `pending` con el id determinístico del
-- evento y el registro de fallo fallido la deja `pending` hasta el reclamo siguiente. Se aplica la migración y se
-- redespliega el enviador seguido.
--
-- Solo las ejecuta el enviador, así que no hay otro llamador que adaptar. Los cuerpos son los de la migración
-- 20260103004580 con el token en el `where`; las firmas cambian, por eso se borran y se recrean. EXECUTE solo para
-- `enviador`. `leer_turno_calendar` (solo lectura) y `calendar_registrar_fallo` (interna: la usa también la baja de
-- `claim_notification_outbox`, que ya tiene el reclamo por ser quien lo suma) no cambian.

drop function public.guardar_evento_calendar(uuid, text, text);

create function public.guardar_evento_calendar(
  p_outbox_id uuid, p_reclamo integer, p_evento_id text, p_evento_previo text
)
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
  if p_reclamo is null or p_reclamo < 0 then
    raise exception 'reclamo invalido' using errcode = 'invalid_parameter_value';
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
     and o.attempts = p_reclamo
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

revoke all on function public.guardar_evento_calendar(uuid, integer, text, text)
  from public, anon, authenticated, service_role;
grant execute on function public.guardar_evento_calendar(uuid, integer, text, text) to enviador;

drop function public.registrar_fallo_calendar(uuid, text, text, boolean);

create function public.registrar_fallo_calendar(
  p_outbox_id uuid, p_reclamo integer, p_motivo text, p_evento_id text default null, p_inferir_evento boolean default false
)
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_id uuid;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;
  if p_reclamo is null or p_reclamo < 0 then
    raise exception 'reclamo invalido' using errcode = 'invalid_parameter_value';
  end if;
  if p_motivo is null or p_motivo !~ '^[a-z0-9_]{1,40}$' then
    raise exception 'motivo invalido' using errcode = 'invalid_parameter_value';
  end if;
  if p_evento_id is not null and length(p_evento_id) not between 1 and 1024 then
    raise exception 'id de evento invalido' using errcode = 'invalid_parameter_value';
  end if;

  select o.id into v_id
    from public.notification_outbox o
   where o.id = p_outbox_id
     and o.tenant_id = v_ctx
     and o.status = 'pending'
     and o.attempts = p_reclamo
     and o.destino = 'negocio'
     and o.template = 'sincronizacion_calendar'
     for update;
  if v_id is null then
    return false;
  end if;

  perform public.calendar_registrar_fallo(v_id, p_motivo, p_evento_id, coalesce(p_inferir_evento, false));
  update public.notification_outbox o
     set status = 'failed', last_error = left(p_motivo, 500), processed_at = now()
   where o.id = v_id;
  return true;
end
$$;

revoke all on function public.registrar_fallo_calendar(uuid, integer, text, text, boolean)
  from public, anon, authenticated, service_role;
grant execute on function public.registrar_fallo_calendar(uuid, integer, text, text, boolean) to enviador;

create function public.calendar_reclamo_vigente(p_outbox_id uuid, p_reclamo integer)
returns table (vigente boolean, booking_id uuid, estado text, profesional_id uuid, evento_id text, inicio timestamptz,
               fin timestamptz, servicio text, cliente text, cliente_anonimizado boolean, a_limpiar boolean)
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
  if p_reclamo is null or p_reclamo < 0 then
    raise exception 'reclamo invalido' using errcode = 'invalid_parameter_value';
  end if;
  -- `vigente`: la fila sigue `pending` con ese `attempts`. El resto es el turno de la fila como lo leería
  -- `leer_turno_calendar`, pero aunque la fila ya esté cerrada: quien perdió el reclamo lo necesita para dejar el evento
  -- como dice el turno ahora. Sin turno, `booking_id` es nulo y `a_limpiar` verdadero (el criterio de privacidad).
  return query
  select (o.status = 'pending' and o.attempts = p_reclamo),
         b.id,
         b.status::text,
         b.professional_id,
         b.google_calendar_event_id,
         lower(b.time_range),
         upper(b.time_range),
         s.name::text,
         case when ec.deleted_at is null then ec.name::text end,
         coalesce(ec.deleted_at is not null, false),
         public.calendar_turno_a_limpiar(o.tenant_id, v.booking_id)
    from public.notification_outbox o
   cross join lateral (
     select case when o.params ->> 'booking_id' ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
                 then (o.params ->> 'booking_id')::uuid end as booking_id
   ) v
    left join public.bookings b on b.tenant_id = o.tenant_id and b.id = v.booking_id
    left join public.services s on s.tenant_id = b.tenant_id and s.id = b.service_id
    left join public.end_customers ec on ec.tenant_id = b.tenant_id and ec.id = b.end_customer_id
   where o.id = p_outbox_id
     and o.tenant_id = v_ctx
     and o.destino = 'negocio'
     and o.template = 'sincronizacion_calendar';
end
$$;

revoke all on function public.calendar_reclamo_vigente(uuid, integer) from public, anon, authenticated, service_role;
grant execute on function public.calendar_reclamo_vigente(uuid, integer) to enviador;

-- registrar_sobrante_calendar: deja en `audit_log` un evento que quedó en Google con el nombre de la persona y que
-- quien perdió el reclamo no pudo retirar (`calendar_scrub_failed`, que la limpieza diaria retoma). No exige el reclamo
-- vigente: la fila ya es de otra instancia, pero el evento es de esta pasada. Solo escribe si la fila es una
-- sincronización de Calendar del negocio del contexto.
create function public.registrar_sobrante_calendar(p_outbox_id uuid, p_evento_id text, p_motivo text)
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
  select b.id, ti.id
    into v_booking_id, v_integracion
    from public.notification_outbox o
    left join public.bookings b
      on b.tenant_id = o.tenant_id
     and b.id = case when o.params ->> 'booking_id' ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
                     then (o.params ->> 'booking_id')::uuid end
    left join public.tenant_integrations ti
      on ti.tenant_id = o.tenant_id and ti.integration_type = 'google_calendar' and ti.professional_id = b.professional_id
   where o.id = p_outbox_id;
  perform public.audit_log_append(
    v_ctx, 'system', null, 'calendar_scrub_failed', null, null,
    jsonb_build_object('event_id', p_evento_id, 'motivo', p_motivo)
      || case when v_booking_id is null then '{}'::jsonb else jsonb_build_object('booking_id', v_booking_id) end
      || case when v_integracion is null then '{}'::jsonb else jsonb_build_object('integration_id', v_integracion) end);
  return true;
end
$$;

revoke all on function public.registrar_sobrante_calendar(uuid, text, text) from public, anon, authenticated, service_role;
grant execute on function public.registrar_sobrante_calendar(uuid, text, text) to enviador;
