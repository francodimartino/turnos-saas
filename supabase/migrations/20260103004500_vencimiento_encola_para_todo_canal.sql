-- El job de vencimiento solo vence y encola; el envío es del servicio enviador (§5.4.1, §6.4).
--
-- Qué cambia en las dos funciones que llama el job (expire_pending_bookings y revert_expired_booking_changes):
--
-- 1) A quién se le encola el aviso. Antes solo a la ficha con el canal heredado de end_customers (telegram o whatsapp).
--    Ahora, con la misma regla que `turnos_dominio.avisos.encolar_aviso_segun_canales` aplica en el bot y el
--    dashboard: toda ficha NO anonimizada con al menos un canal verificado en canales_cliente (también la que solo
--    tiene email o WhatsApp), de un tenant activo. Una ficha anonimizada, sin canal verificado o inexistente no recibe
--    fila. El canal de origen de la fila es el mejor canal verificado (telegram, si no whatsapp, si no email); los
--    destinatarios reales se resuelven al enviar (resolve_outbox_delivery).
--
-- 2) Cuándo. La fila nace `pending` con el primer intento inmediato (0 segundos): el job ya no envía al instante, así
--    que no hay ventana de 5 minutos que respetar. La toma el enviador, que reclama toda fila vencida y envía por
--    todos los canales verificados.
--
-- 3) Qué devuelven. Solo (tenant_id, booking_id, outbox_id): el job no necesita el canal, el identificador del chat,
--    el cliente, el inicio ni el servicio porque no envía nada. `outbox_id` es la fila encolada, null si no había a
--    quién avisar. Sin datos personales: el job ya no recibe ni maneja ninguno. Cambiar el tipo de retorno obliga a
--    drop + create; los permisos se re-otorgan igual (solo scheduler_job, EXECUTE).
--
-- La fila se encola en la misma sentencia que el cambio, así el aviso no se pierde si el job muere después.
-- revert_expired_booking_changes (cambio de horario vencido: el cliente conserva su horario original) encola la
-- plantilla 'cambio_horario_vencido' con params {booking_id, inicio, inicio_propuesto}; el texto lo arma
-- turnos_negocio. Hasta ahora ningún job la llamaba.
--
-- Migración no destructiva: no borra tablas, columnas ni datos; reemplaza dos funciones. Las funciones
-- reclamar_avisos_telegram y resolve_outbox_delivery, y los grants de scheduler_job sobre ellas, quedan como están
-- (el job ya no las llama; retirarlos sería otra migración).

drop function public.expire_pending_bookings();

create function public.expire_pending_bookings()
returns table (tenant_id uuid, booking_id uuid, outbox_id uuid)
language sql
volatile
security definer
set search_path = ''
as $$
  with vencidos as (
    update public.bookings b
       set status = 'cancelled'
     where b.status = 'pending'
       and b.pending_expires_at <= now()
    returning b.tenant_id, b.id, b.end_customer_id, lower(b.time_range) as inicio
  ),
  destinos as (
    select v.tenant_id as tenant_id,
           v.id as booking_id,
           v.end_customer_id as end_customer_id,
           v.inicio as inicio,
           f.canal_origen as canal_origen
      from vencidos v
      left join lateral (
        select (array_agg(cc.canal order by case cc.canal when 'telegram' then 0 when 'whatsapp' then 1 else 2 end))[1]
                 as canal_origen
          from public.canales_cliente cc
         where cc.tenant_id = v.tenant_id
           and cc.end_customer_id = v.end_customer_id
           and cc.verificado_at is not null
      ) f on true
  ),
  encolados as (
    insert into public.notification_outbox
      (tenant_id, end_customer_id, channel, template, params, next_attempt_at)
    select d.tenant_id, d.end_customer_id, d.canal_origen, 'turno_vencido',
           jsonb_build_object('booking_id', d.booking_id, 'inicio', d.inicio),
           now()
      from destinos d
      join public.tenants t on t.id = d.tenant_id and t.status = 'active'
      join public.end_customers ec
        on ec.tenant_id = d.tenant_id and ec.id = d.end_customer_id and ec.deleted_at is null
     where d.canal_origen is not null
    returning public.notification_outbox.id as outbox_id,
              (public.notification_outbox.params ->> 'booking_id')::uuid as booking_id
  )
  select d.tenant_id, d.booking_id, e.outbox_id
    from destinos d
    left join encolados e on e.booking_id = d.booking_id
$$;

revoke all on function public.expire_pending_bookings() from public, anon, authenticated, service_role;
grant execute on function public.expire_pending_bookings() to scheduler_job;

drop function public.revert_expired_booking_changes();

create function public.revert_expired_booking_changes()
returns table (tenant_id uuid, booking_id uuid, outbox_id uuid)
language sql
volatile
security definer
set search_path = ''
as $$
  with vencidos as (
    update public.bookings b
       set starts_at_propuesto = null,
           ends_at_propuesto = null,
           cambio_pendiente_expira_at = null
      from (
        select x.id, x.starts_at_propuesto as propuesto
          from public.bookings x
         where x.status = 'confirmed'
           and x.cambio_pendiente_expira_at <= now()
           for update
      ) v
     where b.id = v.id
    returning b.tenant_id, b.id, b.end_customer_id, lower(b.time_range) as inicio, v.propuesto
  ),
  destinos as (
    select v.tenant_id as tenant_id,
           v.id as booking_id,
           v.end_customer_id as end_customer_id,
           v.inicio as inicio,
           v.propuesto as propuesto,
           f.canal_origen as canal_origen
      from vencidos v
      left join lateral (
        select (array_agg(cc.canal order by case cc.canal when 'telegram' then 0 when 'whatsapp' then 1 else 2 end))[1]
                 as canal_origen
          from public.canales_cliente cc
         where cc.tenant_id = v.tenant_id
           and cc.end_customer_id = v.end_customer_id
           and cc.verificado_at is not null
      ) f on true
  ),
  encolados as (
    insert into public.notification_outbox
      (tenant_id, end_customer_id, channel, template, params, next_attempt_at)
    select d.tenant_id, d.end_customer_id, d.canal_origen, 'cambio_horario_vencido',
           jsonb_build_object('booking_id', d.booking_id, 'inicio', d.inicio, 'inicio_propuesto', d.propuesto),
           now()
      from destinos d
      join public.tenants t on t.id = d.tenant_id and t.status = 'active'
      join public.end_customers ec
        on ec.tenant_id = d.tenant_id and ec.id = d.end_customer_id and ec.deleted_at is null
     where d.canal_origen is not null
    returning public.notification_outbox.id as outbox_id,
              (public.notification_outbox.params ->> 'booking_id')::uuid as booking_id
  )
  select d.tenant_id, d.booking_id, e.outbox_id
    from destinos d
    left join encolados e on e.booking_id = d.booking_id
$$;

revoke all on function public.revert_expired_booking_changes() from public, anon, authenticated, service_role;
grant execute on function public.revert_expired_booking_changes() to scheduler_job;
