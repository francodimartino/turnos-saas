-- La limpieza de Calendar (borrado de mis datos, anonimización y purga) prueba también el id determinístico de los
-- turnos que no tienen id de evento guardado.
--
-- Problema: `calendar_scrub_targets` devolvía solo los turnos con `google_calendar_event_id`. Pero el evento de un turno
-- se crea con un id que sale del turno (el id del turno sin guiones, el mismo que calcula `id_evento_de_turno` en la
-- aplicación): si el proceso murió después de que Google lo creó y antes de guardar el id, el evento existe con el
-- nombre de la persona y la limpieza ni lo miraba.
--
-- Cambio: la función de lógica `calendar_scrub_targets_core` (misma firma, mismo control de actor y de negocio) devuelve
-- además, por cada turno sin id guardado que pudo llegar a Calendar (todo estado salvo `pending`, que nunca se envía),
-- su id determinístico, para que se pruebe en Google. Si Google responde 404 o 410 no hay nada que limpiar y el job de
-- reintentos lo da por resuelto.
--   * Si la conexión de Calendar del profesional ya no existe, `integration_id` sale nulo: el que llama lo registra como
--     `calendar_scrub_failed` con el id del evento, o sea evento sobrante pendiente de limpieza, y no se pierde.
--   * Sin duplicados: un mismo par (integración, id) sale una sola vez aunque dos turnos compartan el id guardado.
--
-- Solo se reemplaza la función de lógica (create or replace, misma firma): la pública `calendar_scrub_targets` no cambia,
-- conserva su capacidad `cruza_negocios:purga` y sus grants, y la de lógica sigue sin EXECUTE para ningún rol de la
-- aplicación. No se agregan funciones, así que no cambian privilegios ni la lista de funciones que cruzan negocios.
-- No toca datos.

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
  return query
    select distinct
           (select ti.id
              from public.tenant_integrations ti
             where ti.tenant_id = b.tenant_id
               and ti.integration_type = 'google_calendar'
               and ti.professional_id = b.professional_id),
           coalesce(b.google_calendar_event_id, replace(b.id::text, '-', ''))
      from public.bookings b
     where b.tenant_id = p_tenant_id
       and (b.google_calendar_event_id is not null or b.status <> 'pending')
       and (p_end_customer_id is null or b.end_customer_id = p_end_customer_id)
     order by 2, 1;
end
$$;
