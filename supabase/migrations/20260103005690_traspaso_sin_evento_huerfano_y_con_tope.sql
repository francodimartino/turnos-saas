-- El evento de Calendar de un turno que cambió de persona no queda en el calendario anterior, y un mismo turno no se
-- puede pasar sin tope (ARCHITECTURE.md §7.1).
--
-- Qué cambia:
--   * `calendar_scrub_pending`: limpieza anotada en la misma transacción del traspaso. La cola de limpiezas la toma
--     igual que un fallo.
--   * `calendar_scrub_debe_limpiarse`: un turno vigente a nombre de otra persona no da la limpieza por resuelta.
--   * `guardar_evento_calendar` guarda solo si el turno sigue siendo de la persona en cuyo calendario se creó, y
--     `registrar_sobrante_calendar` puede decir de quién era el calendario. El parámetro nuevo de las dos es opcional:
--     el enviador anterior sigue funcionando hasta que se redespliega.
--   * Si la persona anterior pierde su conexión (baja), lo anotado pasa al retiro de su calendario.
--   * `traspasos_de_hoy`: cuántas veces se pasó un turno hoy, para el tope.
-- No es destructiva. Volver atrás: recrear las cuatro funciones como estaban y borrar el disparador, su función y
-- `traspasos_de_hoy`.

-- Núcleo de la cola de limpiezas: el de 20260103002700 más `calendar_scrub_pending`.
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
  ), ultimo_ok as (
    select f.tenant_id, f.event_id, max(f.chain_seq) as seq
      from filas f where f.action in ('calendar_scrub_resolved', 'calendar_scrub_discarded')
     group by f.tenant_id, f.event_id
  ), pendientes as (
    select f.*
      from filas f
      left join ultimo_ok u on u.tenant_id = f.tenant_id and u.event_id = f.event_id
     where f.action in ('calendar_scrub_pending', 'calendar_scrub_failed', 'calendar_scrub_retry_failed')
       and f.chain_seq > coalesce(u.seq, 0)
  ), agrupadas as (
    select p.tenant_id, p.event_id,
           count(*)::integer as attempts,
           min(p.created_at) as first_failed_at,
           max(p.created_at) as last_failed_at,
           (array_agg(p.motivo order by p.chain_seq desc))[1] as last_motivo,
           (array_agg(p.integration_id order by p.chain_seq desc) filter (where p.integration_id is not null))[1]
             as integration_id
      from pendientes p
     group by p.tenant_id, p.event_id
  )
  select g.tenant_id,
         coalesce(g.integration_id,
                  (select ti.id
                     from public.bookings b
                     join public.tenant_integrations ti
                       on ti.tenant_id = b.tenant_id and ti.integration_type = 'google_calendar'
                      and ti.professional_id = b.professional_id
                    where b.tenant_id = g.tenant_id and b.google_calendar_event_id = g.event_id
                    order by b.id
                    limit 1)),
         g.event_id, g.attempts, g.first_failed_at, g.last_failed_at, left(g.last_motivo, 200)
    from agrupadas g
   order by g.first_failed_at, g.tenant_id, g.event_id
$$;

-- Los cuerpos de estas dos son los de 20260103005300 más la persona del calendario.
drop function public.guardar_evento_calendar(uuid, integer, text, text);

create function public.guardar_evento_calendar(
  p_outbox_id uuid, p_reclamo integer, p_evento_id text, p_evento_previo text,
  p_profesional_id uuid default null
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
     and (p_profesional_id is null or b.professional_id = p_profesional_id)
     and b.google_calendar_event_id is distinct from p_evento_id;
  get diagnostics v_filas = row_count;
  return v_filas = 1;
end
$$;

revoke all on function public.guardar_evento_calendar(uuid, integer, text, text, uuid)
  from public, anon, authenticated, service_role;
grant execute on function public.guardar_evento_calendar(uuid, integer, text, text, uuid) to enviador;

drop function public.registrar_sobrante_calendar(uuid, text, text);

create function public.registrar_sobrante_calendar(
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
  select b.id, ti.id, coalesce(p_profesional_id, b.professional_id)
    into v_booking_id, v_integracion, v_profesional
    from public.notification_outbox o
    left join public.bookings b
      on b.tenant_id = o.tenant_id
     and b.id = case when o.params ->> 'booking_id' ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
                     then (o.params ->> 'booking_id')::uuid end
    left join public.tenant_integrations ti
      on ti.tenant_id = o.tenant_id and ti.integration_type = 'google_calendar' and ti.professional_id = coalesce(p_profesional_id, b.professional_id)
   where o.id = p_outbox_id;
  perform public.audit_log_append(
    v_ctx, 'system', null, 'calendar_scrub_failed', null, null,
    jsonb_build_object('event_id', p_evento_id, 'motivo', p_motivo)
      || case when v_booking_id is null then '{}'::jsonb else jsonb_build_object('booking_id', v_booking_id) end
      || case when v_profesional is null then '{}'::jsonb else jsonb_build_object('professional_id', v_profesional) end
      || case when v_integracion is null then '{}'::jsonb else jsonb_build_object('integration_id', v_integracion) end);
  return true;
end
$$;

revoke all on function public.registrar_sobrante_calendar(uuid, text, text, uuid)
  from public, anon, authenticated, service_role;
grant execute on function public.registrar_sobrante_calendar(uuid, text, text, uuid) to enviador;

-- La de 20260103004940, que además mira de quién es el calendario donde quedó el evento: lo que dice el registro
-- (`professional_id` o la conexión). Si el turno ya no es de esa persona, el evento se borra. Lo anotado por un
-- traspaso se borra también si el turno volvió con ella pero con otro evento.
create or replace function public.calendar_scrub_debe_limpiarse(p_tenant_id uuid, p_event_id text)
returns text
language plpgsql
stable
security definer
set search_path = ''
set application_name = 'cruza_negocios:purga'
as $$
declare
  v_registro jsonb;
  v_dueno uuid;
  v_estado text;
  v_profesional uuid;
  v_evento text;
  v_anonimizada boolean;
  v_uuid constant text := '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$';
begin
  select a.metadata
    into v_registro
    from public.audit_log a
   where a.tenant_id = p_tenant_id
     and a.action in ('calendar_scrub_pending', 'calendar_scrub_failed', 'calendar_scrub_retry_failed')
     and a.metadata ->> 'event_id' = p_event_id
     and a.metadata ->> 'booking_id' ~ v_uuid
   order by a.chain_seq desc
   limit 1;
  if v_registro is null then
    return 'anonimizar';
  end if;

  select b.status::text, b.professional_id, b.google_calendar_event_id, ec.deleted_at is not null
    into v_estado, v_profesional, v_evento, v_anonimizada
    from public.bookings b
    join public.end_customers ec on ec.tenant_id = b.tenant_id and ec.id = b.end_customer_id
   where b.tenant_id = p_tenant_id and b.id = (v_registro ->> 'booking_id')::uuid;
  if not found then
    return 'anonimizar';
  end if;
  if v_registro ->> 'professional_id' ~ v_uuid then
    v_dueno := (v_registro ->> 'professional_id')::uuid;
  elsif v_registro ->> 'integration_id' ~ v_uuid then
    select ti.professional_id into v_dueno from public.tenant_integrations ti
     where ti.tenant_id = p_tenant_id and ti.id = (v_registro ->> 'integration_id')::uuid;
  end if;
  if v_estado = 'cancelled' or v_dueno <> v_profesional
     or (v_registro ->> 'motivo' = 'traspaso' and v_evento is distinct from p_event_id) then
    return 'borrar';
  end if;
  if v_anonimizada then
    return 'anonimizar';
  end if;
  return 'vigente';
end
$$;
revoke all on function public.calendar_scrub_debe_limpiarse(uuid, text) from public, anon, authenticated, service_role;
grant execute on function public.calendar_scrub_debe_limpiarse(uuid, text) to purge_job;

-- Al retirarse la conexión de un perfil, los eventos anotados por un traspaso pasan a ese retiro: la limpieza diaria
-- ya no tendría con qué borrarlos. Diferido: corre al confirmar, cuando también ve un traspaso recién confirmado.
create function public.calendar_retiro_toma_limpiezas()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
  v_evento text;
begin
  perform pg_catalog.set_config('app.current_tenant_id', new.tenant_id::text, true);
  for v_evento in
    insert into public.calendar_retiro_eventos (retiro_id, tenant_id, booking_id, event_id)
    select distinct on (c.event_id) new.id, new.tenant_id, (a.metadata ->> 'booking_id')::uuid, c.event_id
      from public.calendar_scrubs_pending_core(new.tenant_id) c
      join public.audit_log a
        on a.tenant_id = new.tenant_id
       and a.action in ('calendar_scrub_pending', 'calendar_scrub_failed')
       and a.metadata ->> 'event_id' = c.event_id
       and a.metadata ->> 'professional_id' = new.professional_id::text
       and a.metadata ->> 'booking_id' is not null
    on conflict do nothing
    returning event_id
  loop
    perform public.audit_log_append(new.tenant_id, 'system', null, 'calendar_scrub_resolved', 'tenants', new.tenant_id,
      jsonb_build_object('event_id', v_evento));
  end loop;
  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  return null;
end
$$;
create constraint trigger calendar_retiros_toma_limpiezas
  after insert on public.calendar_retiros
  deferrable initially deferred
  for each row execute function public.calendar_retiro_toma_limpiezas();
revoke all on function public.calendar_retiro_toma_limpiezas() from public, anon, authenticated, service_role;

-- Cuántas veces se pasó hoy (día de Argentina) un turno del negocio del contexto. Quien llama ya tiene el turno
-- bloqueado, así que dos pedidos a la vez cuentan uno detrás del otro.
create function public.traspasos_de_hoy(p_booking_id uuid)
returns integer
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;
  return (
    select count(*)::integer from public.audit_log a
     where a.tenant_id = v_ctx and a.entity_id = p_booking_id and a.action = 'booking_reassigned'
       and a.created_at >= date_trunc('day', now() at time zone 'America/Argentina/Buenos_Aires')
                           at time zone 'America/Argentina/Buenos_Aires');
end
$$;
revoke all on function public.traspasos_de_hoy(uuid) from public, anon, authenticated, service_role;
grant execute on function public.traspasos_de_hoy(uuid) to dashboard_service;
