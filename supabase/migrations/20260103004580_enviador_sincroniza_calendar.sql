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
--    anonimizada), si la ficha está anonimizada, si el negocio está activo y `a_limpiar`: la regla única de cuándo un
--    evento puede tener un nombre que ya no debe estar (turno cancelado O ficha anonimizada, en cualquier estado del
--    turno). Esa regla es de la base: el enviador la lee, no la recalcula. Una ficha absorbida por una unión de fichas
--    no cuenta: sus turnos pasan a la ficha principal y esta función lee la ficha vigente del turno. Nunca devuelve
--    teléfono ni email.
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
-- 3) registrar_fallo_calendar(p_outbox_id, p_motivo, p_evento_id, p_inferir_evento)
--    Cierra la fila `failed` Y deja visible en audit_log, en una sola transacción y con el actor 'system', que la
--    sincronización no se pudo hacer: una fila de Calendar no termina `failed` sin su registro. `calendar_sync_failed`
--    sobre el turno (metadata {estado, motivo}) y, si hay un evento que pudo quedar en Google con el nombre de la
--    persona, `calendar_scrub_failed` con {event_id, motivo, integration_id}, que es lo que el panel de administración
--    lista y el job de purga reintenta (un 404 o 410 de Google cuenta como resuelta). Ese evento es p_evento_id; con
--    p_inferir_evento (el enviador no sabe en qué estado quedó el turno) se infiere: el guardado o el determinístico
--    (el id del turno sin guiones, el mismo que usa el enviador) si el evento puede tener un nombre que ya no debe estar
--    (turno cancelado o ficha anonimizada, en cualquier estado del turno: la misma regla `a_limpiar` de
--    leer_turno_calendar), y el determinístico si está confirmado y no tiene evento guardado.
--    Un id que no es el guardado en el turno solo se registra si el profesional tiene integración de Google Calendar:
--    sin Calendar conectado no pudo crearse nada, y la limpieza no se podría resolver nunca. El id guardado en el turno
--    sí se registra siempre (un evento real de un calendario ya desconectado). Solo actúa sobre una fila `pending` de
--    sincronización del tenant; devuelve true si la cerró. p_motivo es un código corto (minúsculas, números y guion
--    bajo, hasta 40): nunca texto libre ni datos de la persona.
--
-- 5) calendar_scrub_debe_limpiarse(p_tenant_id, p_event_id)
--    Para el job de purga: antes de tocar el evento de una limpieza registrada por el enviador, vuelve a evaluar la regla
--    sobre el turno guardado en el registro (`booking_id`). Detalle en su definición. Solo EXECUTE para purge_job.
--
-- 4) claim_notification_outbox (mismo cuerpo que en 20260103004490, misma firma y mismos grants)
--    Las filas de sincronización de Calendar que agotan los reclamos (el proceso murió o se apagó en el último
--    intento, o falló la lectura de la base) dejan el mismo registro con calendar_registrar_fallo (función interna,
--    sin EXECUTE) antes de pasar a `failed`. Las demás filas se tratan exactamente igual que antes.

-- ---------------------------------------------------------------------------
-- calendar_turno_a_limpiar (interna, sin EXECUTE para ningún rol de aplicación): LA regla
-- ---------------------------------------------------------------------------
-- Un evento puede tener un nombre que ya no debe estar si el turno está cancelado O la ficha vigente del turno está
-- anonimizada, en cualquier estado del turno. Sin turno (ya no existe), se limpia: el criterio de privacidad. Es la
-- única copia de la regla: la usan leer_turno_calendar, calendar_registrar_fallo y calendar_scrub_debe_limpiarse.
create function public.calendar_turno_a_limpiar(p_tenant_id uuid, p_booking_id uuid)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select coalesce(
    (select b.status = 'cancelled' or ec.deleted_at is not null
       from public.bookings b
       join public.end_customers ec on ec.tenant_id = b.tenant_id and ec.id = b.end_customer_id
      where b.tenant_id = p_tenant_id and b.id = p_booking_id),
    true)
$$;

revoke all on function public.calendar_turno_a_limpiar(uuid, uuid) from public, anon, authenticated, service_role;

-- ---------------------------------------------------------------------------
-- 1) leer_turno_calendar
-- ---------------------------------------------------------------------------
create function public.leer_turno_calendar(p_outbox_id uuid)
returns table (booking_id uuid, estado text, profesional_id uuid, evento_id text, inicio timestamptz, fin timestamptz,
               servicio text, cliente text, cliente_anonimizado boolean, tenant_activo boolean, a_limpiar boolean)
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
         (t.status = 'active'),
         public.calendar_turno_a_limpiar(b.tenant_id, b.id)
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
-- calendar_registrar_fallo (interna, sin EXECUTE para ningún rol de aplicación)
-- ---------------------------------------------------------------------------
create function public.calendar_registrar_fallo(
  p_outbox_id uuid, p_motivo text, p_evento_id text, p_inferir_evento boolean
)
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_tenant uuid;
  v_booking_id uuid;
  v_estado text;
  v_profesional uuid;
  v_guardado text;
  v_limpiar boolean;
  v_integracion uuid;
  v_evento text := p_evento_id;
begin
  select o.tenant_id, b.id, b.status::text, b.professional_id, b.google_calendar_event_id,
         public.calendar_turno_a_limpiar(b.tenant_id, b.id)
    into v_tenant, v_booking_id, v_estado, v_profesional, v_guardado, v_limpiar
    from public.notification_outbox o
    join public.bookings b
      on b.tenant_id = o.tenant_id
     and b.id = case when o.params ->> 'booking_id' ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
                     then (o.params ->> 'booking_id')::uuid end
   where o.id = p_outbox_id
     and o.destino = 'negocio'
     and o.template = 'sincronizacion_calendar';
  if v_booking_id is null then
    return false;
  end if;

  if p_inferir_evento then
    v_evento := case
      when v_limpiar then coalesce(v_guardado, replace(v_booking_id::text, '-', ''))
      when v_estado = 'confirmed' and v_guardado is null then replace(v_booking_id::text, '-', '')
    end;
  end if;
  select ti.id into v_integracion
    from public.tenant_integrations ti
   where ti.tenant_id = v_tenant and ti.integration_type = 'google_calendar' and ti.professional_id = v_profesional;
  if v_evento is not null and v_integracion is null and v_evento is distinct from v_guardado then
    v_evento := null;
  end if;

  perform public.audit_log_append(
    v_tenant, 'system', null, 'calendar_sync_failed', 'bookings', v_booking_id,
    jsonb_build_object('estado', v_estado, 'motivo', p_motivo));
  if v_evento is not null then
    perform public.audit_log_append(
      v_tenant, 'system', null, 'calendar_scrub_failed', null, null,
      jsonb_build_object('event_id', v_evento, 'motivo', p_motivo, 'booking_id', v_booking_id)
        || case when v_integracion is null then '{}'::jsonb else jsonb_build_object('integration_id', v_integracion) end);
  end if;
  return true;
end
$$;

revoke all on function public.calendar_registrar_fallo(uuid, text, text, boolean)
  from public, anon, authenticated, service_role;

-- ---------------------------------------------------------------------------
-- 3) registrar_fallo_calendar
-- ---------------------------------------------------------------------------
create function public.registrar_fallo_calendar(
  p_outbox_id uuid, p_motivo text, p_evento_id text default null, p_inferir_evento boolean default false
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

revoke all on function public.registrar_fallo_calendar(uuid, text, text, boolean)
  from public, anon, authenticated, service_role;
grant execute on function public.registrar_fallo_calendar(uuid, text, text, boolean) to enviador;

-- ---------------------------------------------------------------------------
-- 4) claim_notification_outbox: las filas de Calendar que agotan los reclamos dejan su registro
-- ---------------------------------------------------------------------------
create or replace function public.claim_notification_outbox(
  p_limit integer default 20,
  p_lease_seconds integer default 300,
  p_max_attempts integer default 5
)
returns table (
  id uuid,
  tenant_id uuid,
  end_customer_id uuid,
  channel text,
  template text,
  params jsonb,
  attempts integer
)
language plpgsql
volatile
security definer
set search_path = ''
as $$
#variable_conflict use_column
declare
  v_fila record;
  v_registradas uuid[] := '{}';
begin
  if p_limit is null or p_limit not between 1 and 500
     or p_lease_seconds is null or p_lease_seconds not between 30 and 86400
     or p_max_attempts is null or p_max_attempts not between 2 and 20 then
    raise exception 'parametros invalidos' using errcode = 'invalid_parameter_value';
  end if;

  -- vencidas que agotaron los reclamos pero ya entregaron por algún canal: cumplidas, no fallidas
  update public.notification_outbox o
     set status = 'sent',
         last_error = 'intentos agotados con entrega parcial',
         processed_at = now()
   where o.status = 'pending'
     and o.next_attempt_at <= now()
     and o.attempts >= p_max_attempts
     and exists (select 1 from jsonb_each(o.entregas) e where e.value ->> 'estado' = 'sent');

  -- una sincronización de Calendar que agotó los reclamos sin que nadie la cerrara (el proceso murió en el último
  -- intento, lo apagaron o la base falló) no puede pasar a `failed` sin dejar su registro. Cada fila se bloquea y se
  -- registra aparte: si registrar una falla, esa fila no se cierra (la retoma el reclamo siguiente) y las demás, y los
  -- avisos de todos los negocios, siguen su camino.
  for v_fila in
    select o.id
      from public.notification_outbox o
     where o.status = 'pending'
       and o.next_attempt_at <= now()
       and o.attempts >= p_max_attempts
       and o.destino = 'negocio'
       and o.template = 'sincronizacion_calendar'
       for update skip locked
  loop
    begin
      perform public.calendar_registrar_fallo(v_fila.id, 'reclamos_agotados', null, true);
      v_registradas := v_registradas || v_fila.id;
    exception when others then
      raise warning 'calendar_registrar_fallo fallo (sqlstate %)', sqlstate;
    end;
  end loop;

  -- vencidas que ya agotaron los reclamos y no entregaron nada: dead-letter, no se reprocesan
  update public.notification_outbox o
     set status = 'failed',
         last_error = 'intentos agotados sin confirmacion de envio',
         processed_at = now()
   where o.status = 'pending'
     and o.next_attempt_at <= now()
     and o.attempts >= p_max_attempts
     and (o.template <> 'sincronizacion_calendar' or o.destino <> 'negocio' or o.id = any (v_registradas));

  return query
  with elegidas as (
    select q.id
      from public.notification_outbox q
     where q.status = 'pending' and q.next_attempt_at <= now()
     order by q.next_attempt_at, q.id
     limit p_limit
       for update skip locked
  )
  update public.notification_outbox o
     set attempts = o.attempts + 1,
         next_attempt_at = now() + make_interval(secs => p_lease_seconds)
    from elegidas e
   where o.id = e.id
  returning o.id, o.tenant_id, o.end_customer_id, o.channel, o.template, o.params, o.attempts;
end
$$;

-- ---------------------------------------------------------------------------
-- 5) calendar_scrub_debe_limpiarse(p_tenant_id, p_event_id): lo consulta el job de purga antes de tocar un evento
-- ---------------------------------------------------------------------------
-- Una limpieza registrada por el enviador puede ser de un evento que pudo quedar con un nombre (un turno vigente cuya
-- creación falló: el evento puede existir, sano y de alguien que no pidió borrar nada). El registro guarda el turno
-- (`booking_id`) y el job vuelve a preguntar, justo antes de tocar el evento, si sigue valiendo la regla: solo se le
-- quita el nombre si en ese momento el turno está cancelado o la ficha anonimizada. Si no, no se toca y la limpieza
-- se da por resuelta. Sin turno (ya no existe) o sin `booking_id` en el registro (las limpiezas de la anonimización y
-- de la purga, que ya partieron de un borrado de datos) se limpia. Solo EXECUTE para purge_job.
create function public.calendar_scrub_debe_limpiarse(p_tenant_id uuid, p_event_id text)
returns boolean
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_booking text;
begin
  select a.metadata ->> 'booking_id'
    into v_booking
    from public.audit_log a
   where a.tenant_id = p_tenant_id
     and a.action in ('calendar_scrub_failed', 'calendar_scrub_retry_failed')
     and a.metadata ->> 'event_id' = p_event_id
     and a.metadata ->> 'booking_id' ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
   order by a.chain_seq desc
   limit 1;
  if v_booking is null then
    return true;
  end if;
  return public.calendar_turno_a_limpiar(p_tenant_id, v_booking::uuid);
end
$$;

revoke all on function public.calendar_scrub_debe_limpiarse(uuid, text) from public, anon, authenticated, service_role;
grant execute on function public.calendar_scrub_debe_limpiarse(uuid, text) to purge_job;
