-- La limpieza de eventos de Calendar distingue en qué calendario está cada evento (ARCHITECTURE.md §7.1).
--
-- Qué cambia:
--   * La cola agrupa por evento y conexión: el mismo id en dos calendarios son dos limpiezas.
--   * `calendar_scrub_debe_limpiarse` y `record_calendar_scrub_result` reciben la conexión (opcional: el job anterior
--     sigue funcionando). Si el id a borrar es además el vigente del turno en la persona nueva (puede ser el mismo
--     Google), el vigente pasa a uno nuevo que el enviador crea, y se anota su limpieza en esa conexión.
--   * Descartar una limpieza la descarta en todas las conexiones, como antes.
--   * Qué se borra se decide con el turno como está hoy, no con el motivo ni el orden de las anotaciones: solo queda el
--     evento que `calendar_ids_vigentes` da para el turno, en el calendario actual de quien lo tiene.
--   * Lo que toma un retiro se da por cerrado aunque el evento ya estuviera en él, y lo anotado mientras dura se
--     cierra cuando el retiro termina.
--   * Índice de limpiezas con las cinco acciones que filtra la cola.
-- No borra datos. Volver atrás: recrear las funciones como estaban, borrar el disparador nuevo y cambiar el índice
-- por el anterior (`audit_log_calendar_scrub4_idx`, en 20260103002700).

create index if not exists audit_log_calendar_scrub5_idx
  on public.audit_log (tenant_id, (metadata ->> 'event_id'))
  where action in ('calendar_scrub_pending', 'calendar_scrub_failed', 'calendar_scrub_retry_failed',
                   'calendar_scrub_resolved', 'calendar_scrub_discarded');
-- reemplaza al de cuatro acciones: queda un solo índice de limpiezas
drop index if exists public.audit_log_calendar_scrub4_idx;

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
                then (a.metadata ->> 'integration_id')::uuid end as integration_id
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
                    (select ti.id
                       from public.bookings b
                       join public.tenant_integrations ti
                         on ti.tenant_id = b.tenant_id and ti.integration_type = 'google_calendar'
                        and ti.professional_id = b.professional_id
                      where b.tenant_id = f.tenant_id and b.google_calendar_event_id = f.event_id
                      order by b.id
                      limit 1)) as integration_id
      from filas f
     where f.action in ('calendar_scrub_pending', 'calendar_scrub_failed', 'calendar_scrub_retry_failed')
       -- una resolución sin conexión cierra todas; con conexión, la suya y las que no la dicen
       and not exists (select 1 from filas ok
                        where ok.action in ('calendar_scrub_resolved', 'calendar_scrub_discarded')
                          and ok.tenant_id = f.tenant_id and ok.event_id = f.event_id and ok.chain_seq > f.chain_seq
                          and (ok.integration_id is null or f.integration_id is null
                               or ok.integration_id = f.integration_id))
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

drop function public.record_calendar_scrub_result(uuid, text, boolean, text);

create function public.record_calendar_scrub_result(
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
      jsonb_strip_nulls(jsonb_build_object('event_id', p_event_id, 'integration_id', v_fila.integration_id)));
  else
    perform public.audit_log_append(p_tenant_id, 'system', null, 'calendar_scrub_retry_failed', 'tenants',
      p_tenant_id,
      jsonb_strip_nulls(jsonb_build_object('event_id', p_event_id, 'integration_id', v_fila.integration_id,
                                           'motivo', v_motivo, 'attempt', v_fila.attempts + 1)));
  end if;
end
$$;

revoke all on function public.record_calendar_scrub_result(uuid, text, boolean, text, uuid)
  from public, anon, authenticated, service_role;
grant execute on function public.record_calendar_scrub_result(uuid, text, boolean, text, uuid) to purge_job;

create or replace function public.discard_calendar_scrub(p_tenant_id uuid, p_event_id text, p_motivo text)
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
begin
  if p_tenant_id is null or p_event_id is null or btrim(p_event_id) = '' or v_motivo is null then
    raise exception 'tenant_id, event_id y motivo son obligatorios' using errcode = 'invalid_parameter_value';
  end if;

  perform pg_advisory_xact_lock(hashtextextended('calendar_scrub:' || p_tenant_id::text || ':' || p_event_id, 0));

  select * into v_fila from public.calendar_scrubs_pending_core(p_tenant_id, p_event_id);
  if not found then
    raise exception 'limpieza inexistente o ya resuelta' using errcode = 'no_data_found';
  end if;

  perform public.audit_log_append(p_tenant_id, 'platform_admin', v_actor_id, 'calendar_scrub_discarded', 'tenants',
    p_tenant_id,
    jsonb_build_object('event_id', p_event_id, 'motivo', v_motivo));
end
$$;

-- Los ids que puede tener hoy el evento de un turno: el que guarda y el que lo reemplaza si ese se borró a mano en
-- Google (el mismo cálculo que `id_evento_de_turno`); sin ninguno guardado, el id con el que se crearía. La usan la
-- limpieza diaria y el retiro de un calendario. Interna: sin EXECUTE para ningún rol de aplicación.
create function public.calendar_ids_vigentes(p_booking_id uuid, p_guardado text, p_traspaso text)
returns text[]
language sql
immutable
set search_path = ''
as $$
  select case
    when p_guardado is null then array[coalesce(p_traspaso, pg_catalog.replace(p_booking_id::text, '-', ''))]
    else array[p_guardado, pg_catalog.substr(pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(
           pg_catalog.replace(p_booking_id::text, '-', '') || ':' || p_guardado, 'UTF8')), 'hex'), 1, 32)]
  end
$$;
revoke all on function public.calendar_ids_vigentes(uuid, text, text) from public, anon, authenticated, service_role;

drop function public.calendar_scrub_debe_limpiarse(uuid, text);

create function public.calendar_scrub_debe_limpiarse(p_tenant_id uuid, p_event_id text, p_integration_id uuid default null)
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
  -- necesita el contexto del negocio, como cualquier escritura.
  perform pg_catalog.set_config('app.current_tenant_id', p_tenant_id::text, true);
  select b.status::text, b.professional_id, b.google_calendar_event_id, b.calendar_id_traspaso,
         lower(b.time_range) > now(), ec.deleted_at is not null
    into v_estado, v_profesional, v_evento, v_traspaso, v_futuro, v_anonimizada
    from public.bookings b
    join public.end_customers ec on ec.tenant_id = b.tenant_id and ec.id = b.end_customer_id
   where b.tenant_id = p_tenant_id and b.id = v_booking
     for update of b;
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
revoke all on function public.calendar_scrub_debe_limpiarse(uuid, text, uuid)
  from public, anon, authenticated, service_role;
grant execute on function public.calendar_scrub_debe_limpiarse(uuid, text, uuid) to purge_job;

-- Al crearse un retiro, lo anotado de ese perfil que ya está en él se da por cerrado (lo haya sumado este disparador o
-- la baja). Al terminar el retiro, se cierra lo que se anotó mientras duraba y ya no tiene conexión con qué limpiarse,
-- haya borrado todo o no: lo que quedó sin borrar lo informa el retiro.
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
    -- un turno traspasado crea su evento con el id guardado en el turno: puede estar creándose ahora
    insert into public.calendar_retiro_eventos (retiro_id, tenant_id, booking_id, event_id)
    select new.id, b.tenant_id, b.id, ids.id
      from public.bookings b
     cross join lateral pg_catalog.unnest(
             public.calendar_ids_vigentes(b.id, b.google_calendar_event_id, b.calendar_id_traspaso)
             || b.calendar_id_traspaso) as ids (id)
     where b.tenant_id = new.tenant_id and b.professional_id = new.professional_id
       and b.calendar_id_traspaso is not null and b.status = 'confirmed' and pg_catalog.lower(b.time_range) > now()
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
create trigger calendar_retiros_cierra_limpiezas
  after update of estado on public.calendar_retiros
  for each row when (old.estado = 'pendiente' and new.estado <> 'pendiente')
  execute function public.calendar_retiro_toma_limpiezas();

-- Como estaba (20260103005650) más la reposición: dos perfiles pueden compartir el mismo Google, y borrar el evento de
-- quien se da de baja borra el vigente de otra persona. Si el turno guarda ese id, se encola su sincronización.
create or replace function public.marcar_evento_retirado(p_id uuid, p_intentos integer, p_evento_id text)
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_tenant uuid;
  v_booking uuid;
begin
  delete from public.calendar_retiro_eventos e
   using public.calendar_retiros r
   where r.id = e.retiro_id and r.id = p_id and r.intentos = p_intentos and r.estado = 'pendiente'
     and r.tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid
     and e.tenant_id = r.tenant_id and e.event_id = p_evento_id
  returning e.tenant_id, e.booking_id into v_tenant, v_booking;
  if not found then
    return false;
  end if;
  if exists (select 1 from public.bookings b
              where b.tenant_id = v_tenant and b.id = v_booking and b.google_calendar_event_id = p_evento_id) then
    perform public.encolar_aviso_negocio('sincronizacion_calendar',
      pg_catalog.jsonb_build_object('booking_id', v_booking), 0);
  end if;
  return true;
end
$$;
revoke all on function public.marcar_evento_retirado(uuid, integer, text)
  from public, anon, authenticated, service_role;
grant execute on function public.marcar_evento_retirado(uuid, integer, text) to enviador;

-- El id con el que se crea el evento de un turno que cambió de persona. Lo escribe el traspaso, en su transacción y
-- antes de que nadie llame a Google: así todo id que pudo usarse se sabe sin adivinarlo. Nulo: el del propio turno.
-- Es uno nuevo en cada traspaso porque Google no deja volver a crear un id borrado.
alter table public.bookings add column calendar_id_traspaso text;

-- Las tres funciones que siguen quedan como estaban (20260103004580, 005300 y 004920) sumando esa columna.
drop function public.leer_turno_calendar(uuid);

create function public.leer_turno_calendar(p_outbox_id uuid)
returns table (booking_id uuid, estado text, profesional_id uuid, evento_id text, inicio timestamptz, fin timestamptz,
               servicio text, cliente text, cliente_anonimizado boolean, tenant_activo boolean, a_limpiar boolean, id_traspaso text)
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
         public.calendar_turno_a_limpiar(b.tenant_id, b.id),
         b.calendar_id_traspaso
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

drop function public.calendar_reclamo_vigente(uuid, integer);

create function public.calendar_reclamo_vigente(p_outbox_id uuid, p_reclamo integer)
returns table (vigente boolean, booking_id uuid, estado text, profesional_id uuid, evento_id text, inicio timestamptz,
               fin timestamptz, servicio text, cliente text, cliente_anonimizado boolean, a_limpiar boolean,
               id_traspaso text)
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
         public.calendar_turno_a_limpiar(o.tenant_id, v.booking_id),
         b.calendar_id_traspaso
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
      ) x
     where x.integ is not null
        or x.guardado is not null
        or exists (select 1
                     from public.calendar_conexiones c
                    where c.tenant_id = p_tenant_id and c.professional_id = x.profesional)
     order by 2, 1;
end
$$;
