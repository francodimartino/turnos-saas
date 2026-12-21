-- El vencimiento trabaja con un solo negocio a la vez y deja su constancia en audit_log.
--
-- Hasta ahora expire_pending_bookings() y revert_expired_booking_changes() (versión vigente:
-- 20260103004500_vencimiento_encola_para_todo_canal.sql) vencían los turnos de TODOS los negocios en una sola sentencia:
-- una fila problemática de un negocio (un trigger que falla, un dato inesperado) hacía fallar el vencimiento de todos.
-- Ahora:
--   * tenants_con_vencimientos() lista los negocios con algún turno pending vencido o cambio de horario pendiente
--     vencido (solo ids; el job recorre la lista).
--   * expire_pending_bookings(p_tenant_id) y revert_expired_booking_changes(p_tenant_id) procesan solo los turnos de
--     ese negocio. Cada llamada es su propia transacción: si falla un negocio, los demás vencen igual.
--   * Las versiones sin parámetro se eliminan: ningún rol conserva una función que venza a todos los negocios juntos.
-- Cada turno vencido o cambio revertido inserta, en la misma sentencia, una fila en audit_log con el tenant_id de su
-- propio turno:
--   booking_expired         turno pending cancelado por vencer su plazo de aprobación
--   booking_change_expired  cambio de horario pendiente revertido por vencer su plazo
-- con actor 'system', entidad 'bookings', entity_id = el turno y metadata solo con el motivo (nunca datos de la
-- persona). La inserción la hace la propia función (SECURITY DEFINER: scheduler_job sigue sin ningún privilegio sobre
-- audit_log). Se audita también cuando el negocio no está activo o la ficha no tiene a quién avisar.
--
-- Mismo tipo de retorno que antes (tenant_id, booking_id, outbox_id) y mismos privilegios: EXECUTE solo para
-- scheduler_job, también en la función nueva. Migración no destructiva para los datos: reemplaza funciones; no borra
-- tablas, columnas ni filas.

drop function public.expire_pending_bookings();
drop function public.revert_expired_booking_changes();

create function public.tenants_con_vencimientos()
returns table (tenant_id uuid)
language sql
stable
security definer
set search_path = ''
as $$
  select b.tenant_id
    from public.bookings b
   where (b.status = 'pending' and b.pending_expires_at <= now())
      or (b.status = 'confirmed' and b.cambio_pendiente_expira_at <= now())
   group by b.tenant_id
   order by b.tenant_id
$$;

revoke all on function public.tenants_con_vencimientos() from public, anon, authenticated, service_role;
grant execute on function public.tenants_con_vencimientos() to scheduler_job;

create function public.expire_pending_bookings(p_tenant_id uuid)
returns table (tenant_id uuid, booking_id uuid, outbox_id uuid)
language sql
volatile
security definer
set search_path = ''
as $$
  with vencidos as (
    update public.bookings b
       set status = 'cancelled'
     where b.tenant_id = p_tenant_id
       and b.status = 'pending'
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
  auditados as (
    insert into public.audit_log (tenant_id, actor_type, action, entity, entity_id, metadata)
    select v.tenant_id, 'system', 'booking_expired', 'bookings', v.id, jsonb_build_object('motivo', 'pending_expirado')
      from vencidos v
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

revoke all on function public.expire_pending_bookings(uuid) from public, anon, authenticated, service_role;
grant execute on function public.expire_pending_bookings(uuid) to scheduler_job;

create function public.revert_expired_booking_changes(p_tenant_id uuid)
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
         where x.tenant_id = p_tenant_id
           and x.status = 'confirmed'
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
  auditados as (
    insert into public.audit_log (tenant_id, actor_type, action, entity, entity_id, metadata)
    select v.tenant_id, 'system', 'booking_change_expired', 'bookings', v.id, jsonb_build_object('motivo', 'cambio_horario_expirado')
      from vencidos v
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

revoke all on function public.revert_expired_booking_changes(uuid) from public, anon, authenticated, service_role;
grant execute on function public.revert_expired_booking_changes(uuid) to scheduler_job;
