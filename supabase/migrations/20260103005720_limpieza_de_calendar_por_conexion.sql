-- La limpieza de eventos de Calendar distingue en qué calendario está cada evento (ARCHITECTURE.md §7.1).
--
-- Qué cambia:
--   * La cola agrupa por evento y conexión: el mismo id en dos calendarios son dos limpiezas.
--   * `calendar_scrub_debe_limpiarse` y `record_calendar_scrub_result` reciben la conexión (opcional: el job anterior
--     sigue funcionando). Si el id a borrar es además el vigente del turno en la persona nueva (puede ser el mismo
--     Google), el vigente pasa a uno nuevo que el enviador crea, y se anota su limpieza en esa conexión.
--   * Descartar una limpieza la descarta en todas las conexiones, como antes.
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
  v_dueno uuid;
  v_estado text;
  v_profesional uuid;
  v_evento text;
  v_futuro boolean;
  v_anonimizada boolean;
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

  select b.status::text, b.professional_id, b.google_calendar_event_id, lower(b.time_range) > now(),
         ec.deleted_at is not null
    into v_estado, v_profesional, v_evento, v_futuro, v_anonimizada
    from public.bookings b
    join public.end_customers ec on ec.tenant_id = b.tenant_id and ec.id = b.end_customer_id
   where b.tenant_id = p_tenant_id and b.id = v_booking;
  if not found then
    return 'anonimizar';
  end if;
  if v_registro ->> 'professional_id' ~ v_uuid then
    v_dueno := (v_registro ->> 'professional_id')::uuid;
  elsif v_registro ->> 'integration_id' ~ v_uuid then
    select ti.professional_id into v_dueno from public.tenant_integrations ti
     where ti.tenant_id = p_tenant_id and ti.id = (v_registro ->> 'integration_id')::uuid;
  end if;
  if v_estado = 'cancelled' then
    return 'borrar';
  end if;
  if v_dueno <> v_profesional or (v_registro ->> 'motivo' = 'traspaso' and v_evento is distinct from p_event_id) then
    -- El id a borrar es también el vigente de la persona nueva: pueden ser el mismo Google. El turno pasa a un id que
    -- el enviador va a crear, y este queda anotado además en su conexión, por si son calendarios distintos.
    if v_evento = p_event_id and v_estado = 'confirmed' and v_futuro then
      select ti.id into v_conexion_actual from public.tenant_integrations ti
       where ti.tenant_id = p_tenant_id and ti.integration_type = 'google_calendar'
         and ti.professional_id = v_profesional;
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
