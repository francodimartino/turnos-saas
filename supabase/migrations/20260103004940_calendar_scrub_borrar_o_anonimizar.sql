-- calendar_scrub_debe_limpiarse devuelve qué hacer con el evento, no solo si tocarlo.
--
-- Antes devolvía un booleano: el job de purga anonimizaba el evento de un turno cancelado igual que el de una ficha
-- anonimizada, y el turno cancelado dejaba un evento "Turno" ocupando el horario del profesional en su calendario. Ahora
-- devuelve un texto:
--   * 'vigente':    el turno sigue vigente y su ficha también. El evento no se toca (es de alguien que no pidió borrar
--                   nada) y la limpieza se da por resuelta.
--   * 'borrar':     el turno está cancelado. El evento se borra para liberar el horario; cancelado manda sobre la ficha:
--                   un turno cancelado de una ficha anonimizada también se borra.
--   * 'anonimizar': la ficha vigente del turno está anonimizada y el turno no está cancelado (confirmado o terminado), o
--                   el turno ya no existe, o el registro no trae turno (las limpiezas de la anonimización y de la purga,
--                   que ya partieron de un borrado de datos). Es el criterio de privacidad de siempre.
-- Un registro de otro negocio que nombre un turno ajeno no lo ve: el turno se busca con el negocio del registro, así que
-- se anonimiza (nunca se borra por el estado de un turno de otro negocio).
--
-- La regla de cuándo un evento puede tener un nombre que ya no debe estar sigue siendo una sola
-- (`calendar_turno_a_limpiar`: cancelado o ficha anonimizada); esta función solo separa el cancelado del resto.
-- Cambia el tipo de retorno, por eso se vuelve a crear. Misma firma, mismo EXECUTE solo para purge_job y la misma
-- capacidad `cruza_negocios:purga` que ya tenía (lista de funciones que cruzan negocios sin cambios; los privilegios no
-- cambian). No toca datos.

drop function public.calendar_scrub_debe_limpiarse(uuid, text);

create function public.calendar_scrub_debe_limpiarse(p_tenant_id uuid, p_event_id text)
returns text
language plpgsql
stable
security definer
set search_path = ''
set application_name = 'cruza_negocios:purga'
as $$
declare
  v_booking text;
  v_estado text;
  v_anonimizada boolean;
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
    return 'anonimizar';
  end if;

  select b.status::text, ec.deleted_at is not null
    into v_estado, v_anonimizada
    from public.bookings b
    join public.end_customers ec on ec.tenant_id = b.tenant_id and ec.id = b.end_customer_id
   where b.tenant_id = p_tenant_id and b.id = v_booking::uuid;
  if not found then
    return 'anonimizar';
  end if;
  if v_estado = 'cancelled' then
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
