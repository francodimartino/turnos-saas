-- Un cambio de horario pendiente que vence ya no devuelve el turno a un horario pasado: lo cancela y avisa.
--
-- Hasta ahora revert_expired_booking_changes(p_tenant_id) (versión vigente:
-- 20260103004810_vencimiento_por_negocio_y_auditado.sql) siempre dejaba el turno en su horario original. Si ese
-- horario ya había pasado (el cambio venció después de la hora del turno), el turno quedaba confirmado en el pasado.
-- Ahora, al vencer el cambio:
--   * si el horario original ya pasó (lower(time_range) <= now(): el que empieza exactamente ahora ya pasó), el turno
--     pasa a 'cancelled';
--   * si el original no pasó, vuelve a su horario original como hasta ahora.
-- En los dos casos el cambio pendiente se limpia (starts_at_propuesto, ends_at_propuesto y cambio_pendiente_expira_at
-- quedan en null) en la misma sentencia que el resto.
--
-- Avisos que se encolan en notification_outbox, en la misma sentencia que el cambio (si el proceso muere después del
-- commit, las filas ya están). Solo para negocios activos:
--   turno revertido (el original no pasó):
--     cliente  'cambio_horario_vencido'                 params {booking_id, inicio, inicio_propuesto}   (como antes)
--   turno cancelado (el original ya pasó):
--     cliente  'cambio_horario_vencido_cancelado'       params {booking_id, inicio, inicio_propuesto}
--              una sola fila, con el mejor canal verificado de la ficha como canal de origen; el enviador la entrega por
--              todos los canales verificados. Sin fila si la ficha está anonimizada o no tiene canal verificado.
--     negocio  'aviso_negocio_cambio_vencido_cancelado' params {booking_id, inicio}   (end_customer_id y channel nulos;
--              el enviador resuelve el personal que recibe avisos)
--     negocio  'sincronizacion_calendar'                params {booking_id}   (el evento de Calendar de un turno
--              cancelado ya no corresponde; como el resto de las cancelaciones, el enviador lee el estado al procesar)
--   `inicio` es siempre el horario original del turno (el que ya pasó o el que conserva). Los textos y la entrega de las
--   dos plantillas nuevas son de turnos_negocio y del enviador; esta migración solo las deja encoladas.
-- La fila que devuelve la función en outbox_id es la de la persona (null si no había a quién avisar).
--
-- Auditoría: la misma fila 'booking_change_expired' (actor system, entidad bookings, metadata solo con el motivo):
--   motivo 'cambio_horario_expirado'                  el turno volvió a su horario original
--   motivo 'cambio_horario_expirado_original_pasado'  el turno se canceló
--
-- Idempotencia y concurrencia: las filas se toman con `for update` en orden de id y se vuelve a comprobar que el cambio
-- siga vencido y el turno confirmado (la segunda corrida, o una corrida simultánea que espera el candado, ya no ve el
-- turno: el cambio está limpio o el turno cancelado), así que cada turno se procesa y avisa una sola vez aunque la
-- función corra dos veces o dos veces a la vez. Un cambio resuelto a mano mientras tanto tampoco se toca.
--
-- Plantillas: el CHECK de notification_outbox suma las dos plantillas nuevas y conserva las anteriores.
--
-- Mismo tipo de retorno y mismos privilegios que antes: EXECUTE solo para scheduler_job. Migración no destructiva: no
-- borra tablas, columnas ni filas; reemplaza una función y amplía un CHECK (todas las filas existentes lo cumplen).

alter table public.notification_outbox drop constraint notification_outbox_plantilla_check;
alter table public.notification_outbox
  add constraint notification_outbox_plantilla_check check (
    (destino = 'cliente' and template in (
      'turno_vencido', 'turno_confirmado', 'turno_rechazado', 'turno_cancelado', 'turno_movido',
      'reserva_confirmada', 'reserva_pendiente',
      'cambio_horario_aprobado', 'cambio_horario_rechazado', 'cambio_horario_vencido',
      'cambio_horario_vencido_cancelado'))
    or (destino = 'negocio' and template in (
      'aviso_negocio_reserva', 'aviso_negocio_cancelacion', 'aviso_negocio_movimiento',
      'aviso_negocio_aprobacion', 'aviso_negocio_cambio_vencido_cancelado', 'sincronizacion_calendar'))
  );

create or replace function public.revert_expired_booking_changes(p_tenant_id uuid)
returns table (tenant_id uuid, booking_id uuid, outbox_id uuid)
language sql
volatile
security definer
set search_path = ''
as $$
  with vencidos as (
    update public.bookings b
       set status = case when v.cancelar then 'cancelled' else b.status end,
           starts_at_propuesto = null,
           ends_at_propuesto = null,
           cambio_pendiente_expira_at = null
      from (
        select x.id, x.starts_at_propuesto as propuesto, lower(x.time_range) <= now() as cancelar
          from public.bookings x
         where x.tenant_id = p_tenant_id
           and x.status = 'confirmed'
           and x.cambio_pendiente_expira_at <= now()
         order by x.id
           for update
      ) v
     where b.id = v.id
       and b.tenant_id = p_tenant_id
    returning b.tenant_id, b.id, b.end_customer_id, lower(b.time_range) as inicio, v.propuesto, v.cancelar
  ),
  destinos as (
    select v.tenant_id as tenant_id,
           v.id as booking_id,
           v.end_customer_id as end_customer_id,
           v.inicio as inicio,
           v.propuesto as propuesto,
           v.cancelar as cancelar,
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
    select v.tenant_id, 'system', 'booking_change_expired', 'bookings', v.id,
           jsonb_build_object('motivo', case when v.cancelar then 'cambio_horario_expirado_original_pasado'
                                             else 'cambio_horario_expirado' end)
      from vencidos v
  ),
  encolados as (
    insert into public.notification_outbox
      (tenant_id, end_customer_id, channel, template, params, next_attempt_at)
    select d.tenant_id, d.end_customer_id, d.canal_origen,
           case when d.cancelar then 'cambio_horario_vencido_cancelado' else 'cambio_horario_vencido' end,
           jsonb_build_object('booking_id', d.booking_id, 'inicio', d.inicio, 'inicio_propuesto', d.propuesto),
           now()
      from destinos d
      join public.tenants t on t.id = d.tenant_id and t.status = 'active'
      join public.end_customers ec
        on ec.tenant_id = d.tenant_id and ec.id = d.end_customer_id and ec.deleted_at is null
     where d.canal_origen is not null
    returning public.notification_outbox.id as outbox_id,
              (public.notification_outbox.params ->> 'booking_id')::uuid as booking_id
  ),
  avisos_negocio as (
    insert into public.notification_outbox (tenant_id, destino, template, params, next_attempt_at)
    select d.tenant_id, 'negocio', 'aviso_negocio_cambio_vencido_cancelado',
           jsonb_build_object('booking_id', d.booking_id, 'inicio', d.inicio),
           now()
      from destinos d
      join public.tenants t on t.id = d.tenant_id and t.status = 'active'
     where d.cancelar
  ),
  sincronizaciones as (
    insert into public.notification_outbox (tenant_id, destino, template, params, next_attempt_at)
    select d.tenant_id, 'negocio', 'sincronizacion_calendar',
           jsonb_build_object('booking_id', d.booking_id),
           now()
      from destinos d
      join public.tenants t on t.id = d.tenant_id and t.status = 'active'
     where d.cancelar
  )
  select d.tenant_id, d.booking_id, e.outbox_id
    from destinos d
    left join encolados e on e.booking_id = d.booking_id
$$;

revoke all on function public.revert_expired_booking_changes(uuid) from public, anon, authenticated, service_role;
grant execute on function public.revert_expired_booking_changes(uuid) to scheduler_job;
