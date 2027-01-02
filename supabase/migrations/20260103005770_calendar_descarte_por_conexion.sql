-- Descartar una limpieza de evento de Google Calendar es por conexión (ARCHITECTURE.md §7.1): el mismo id puede estar
-- pendiente en dos calendarios, y descartar uno no da por hecho el otro. La administración lista las pendientes con la
-- misma regla (`list_calendar_scrubs_pending`). Sin indicar la conexión, se descartan todas, como antes.
--
-- No borra datos. Volver atrás: volver antes el código; quitarle a
-- `platform_admin` la de listar y recrear `calendar_scrubs_pending_core` y `discard_calendar_scrub` como en
-- 20260103005720.

-- Como en 20260103005720 salvo el descarte por conexión.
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
       -- Una resolución, o un descarte de todas, sin conexión cierra todas; con conexión, la suya y las que no la dicen.
       -- Un descarte por conexión cierra la suya y, si las que no la dicen son de esa, también esas.
       and not exists (select 1 from filas ok
                        where ok.action in ('calendar_scrub_resolved', 'calendar_scrub_discarded')
                          and ok.tenant_id = f.tenant_id and ok.event_id = f.event_id and ok.chain_seq > f.chain_seq
                          and case when ok.por_conexion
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

-- Firma nueva (conexión opcional: el backend anterior sigue descartando todas durante el deploy).
drop function public.discard_calendar_scrub(uuid, text, text);
create function public.discard_calendar_scrub(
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
begin
  if p_tenant_id is null or p_event_id is null or btrim(p_event_id) = '' or v_motivo is null then
    raise exception 'tenant_id, event_id y motivo son obligatorios' using errcode = 'invalid_parameter_value';
  end if;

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
    v_incluye_sin_conexion := p_integration_id is not null and p_integration_id = (
      select ti.id
        from public.bookings b
        join public.tenant_integrations ti
          on ti.tenant_id = b.tenant_id and ti.integration_type = 'google_calendar'
         and ti.professional_id = b.professional_id
       where b.tenant_id = p_tenant_id and b.google_calendar_event_id = p_event_id
       order by b.id
       limit 1);
    v_registro := v_registro || jsonb_strip_nulls(jsonb_build_object('integration_id', p_integration_id))
      || jsonb_build_object('por_conexion', true, 'incluye_sin_conexion', coalesce(v_incluye_sin_conexion, false));
  end if;

  perform public.audit_log_append(p_tenant_id, 'platform_admin', v_actor_id, 'calendar_scrub_discarded', 'tenants',
    p_tenant_id, v_registro);
end
$$;

revoke all on function public.discard_calendar_scrub(uuid, text, text, uuid, boolean)
  from public, anon, authenticated, service_role;
grant execute on function public.discard_calendar_scrub(uuid, text, text, uuid, boolean) to platform_admin;

-- La administración muestra las pendientes con la misma regla con la que se descartan; ya lee `audit_log` entero.
grant execute on function public.list_calendar_scrubs_pending(integer) to platform_admin;
