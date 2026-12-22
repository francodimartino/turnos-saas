-- resolve_outbox_delivery devuelve también el nombre del negocio (negocio_nombre).
--
-- El aviso de un cambio de horario vencido con el turno cancelado (cambio_horario_vencido_cancelado) nombra al negocio:
-- la persona tiene que saber de qué negocio es el turno que se canceló. El enviador no lee tablas (solo ejecuta
-- funciones), así que el nombre sale de esta misma función, del negocio de la fila del outbox (el contexto de tenant
-- sigue siendo obligatorio y la fila tiene que ser del tenant del contexto: no se puede leer el nombre de otro negocio).
--
-- Es la definición de 20260103004000_outbox_multicanal.sql con una columna más al final; el tipo de retorno cambia,
-- por eso se borra y se vuelve a crear. Los privilegios quedan como estaban: EXECUTE solo para el rol `enviador`
-- (scheduler_job ya no la ejecuta desde 20260103004520). No toca datos ni tablas.

drop function public.resolve_outbox_delivery(uuid);

create function public.resolve_outbox_delivery(p_outbox_id uuid)
returns table (channel text, channel_user_id text, tenant_active boolean, booking_status text,
               service_name text, professional_name text, starts_at timestamptz, pending_expires_at timestamptz,
               destino text, clave text, entregado boolean, anonimizada boolean, negocio_nombre text)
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
  select d.canal,
         d.identificador,
         tr.activo,
         tr.estado_turno,
         tr.nombre_servicio,
         tr.nombre_profesional,
         tr.inicio,
         tr.vence,
         tr.destino,
         d.clave,
         coalesce((tr.entregas -> d.clave) ->> 'estado' = 'sent', false),
         tr.anonimizada,
         tr.nombre_negocio
    from (
      select o.id as outbox_id,
             o.tenant_id as tenant_id,
             o.destino as destino,
             o.entregas as entregas,
             coalesce(ec.deleted_at is not null, false) as anonimizada,
             (t.status = 'active') as activo,
             t.name as nombre_negocio,
             b.status::text as estado_turno,
             s.name as nombre_servicio,
             p.name as nombre_profesional,
             lower(b.time_range) as inicio,
             b.pending_expires_at as vence
        from public.notification_outbox o
        join public.tenants t on t.id = o.tenant_id
        left join public.end_customers ec on ec.tenant_id = o.tenant_id and ec.id = o.end_customer_id
        join public.bookings b
          on b.tenant_id = o.tenant_id
         and b.id = case when o.params ->> 'booking_id' ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
                         then (o.params ->> 'booking_id')::uuid end
        join public.services s on s.tenant_id = b.tenant_id and s.id = b.service_id
        left join public.professionals p on p.tenant_id = b.tenant_id and p.id = b.professional_id
       where o.id = p_outbox_id
         and o.tenant_id = v_ctx
         and o.status = 'pending'
    ) tr
    left join lateral public.outbox_destinatarios(tr.tenant_id, tr.outbox_id) d on true
   order by (d.canal = 'telegram') desc nulls last, d.canal, d.clave;
end
$$;

revoke all on function public.resolve_outbox_delivery(uuid) from public, anon, authenticated, service_role;
grant execute on function public.resolve_outbox_delivery(uuid) to enviador;
