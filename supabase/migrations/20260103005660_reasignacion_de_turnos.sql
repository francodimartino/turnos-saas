-- Pasar turnos a otra persona: el aviso al cliente y la clave de idempotencia del pedido.
--
-- Qué cambia: `notification_outbox` admite la plantilla de cliente 'turno_reasignado',
-- `claves_idempotencia_panel.operacion` admite 'reasignacion' y hay una función nueva,
-- `reasignacion_de_outbox`, solo para el enviador. Migración no destructiva.
-- Volver atrás: borrar las filas con esa plantilla u operación, recrear los dos CHECK sin esos valores y
-- `drop function public.reasignacion_de_outbox(uuid, text)`.

alter table public.notification_outbox drop constraint notification_outbox_plantilla_check;
alter table public.notification_outbox
  add constraint notification_outbox_plantilla_check check (
    (destino = 'cliente' and template in (
      'turno_vencido', 'turno_confirmado', 'turno_rechazado', 'turno_cancelado', 'turno_movido',
      'turno_reasignado', 'reserva_confirmada', 'reserva_pendiente',
      'cambio_horario_aprobado', 'cambio_horario_rechazado', 'cambio_horario_vencido',
      'cambio_horario_vencido_cancelado'))
    or (destino = 'negocio' and template in (
      'aviso_negocio_reserva', 'aviso_negocio_cancelacion', 'aviso_negocio_movimiento',
      'aviso_negocio_aprobacion', 'aviso_negocio_cambio_vencido_cancelado', 'sincronizacion_calendar'))
  );

alter table public.claves_idempotencia_panel
  drop constraint claves_idempotencia_panel_operacion_check;
alter table public.claves_idempotencia_panel
  add constraint claves_idempotencia_panel_operacion_check
  check (operacion in ('pack', 'turno', 'servicio', 'profesional', 'cliente', 'invitacion', 'envio',
                       'reasignacion'));

-- Lo que el enviador necesita para mandar el aviso de cambio de persona, leído al momento de enviar (él no lee tablas):
--   vigente         falso si el turno se canceló o ya empezó, la ficha se anonimizó, hay un aviso posterior del mismo
--                   turno o el turno volvió con la persona que el cliente ya conocía: no hay nada que mandar.
--   anterior        nombre de quien lo atendía según el último aviso que le llegó al cliente (si hubo varios pasos sin
--                   enviar, el primero), y si hoy sigue atendiendo.
--   slug            la dirección de la página de reservas del negocio.
-- Con `p_token_hash` y el aviso vigente deja creado el enlace privado del turno (vence al empezar): el token lo
-- genera quien envía y no queda guardado en ningún lado. Sin filas si la fila no es un aviso pendiente de este tipo
-- del negocio del contexto.
create function public.reasignacion_de_outbox(p_outbox_id uuid, p_token_hash text)
returns table (vigente boolean, anterior text, anterior_activo boolean, slug text)
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_fila public.notification_outbox%rowtype;
  v_booking_id uuid;
  v_turno public.bookings%rowtype;
  v_anterior uuid;
  v_vigente boolean;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;
  select * into v_fila from public.notification_outbox o
   where o.id = p_outbox_id and o.tenant_id = v_ctx and o.status = 'pending'
     and o.destino = 'cliente' and o.template = 'turno_reasignado';
  if not found then
    return;
  end if;
  v_booking_id := (v_fila.params ->> 'booking_id')::uuid;
  select * into v_turno from public.bookings b where b.tenant_id = v_ctx and b.id = v_booking_id for share;
  if not found then
    return;
  end if;

  select (o.params ->> 'profesional_anterior')::uuid into v_anterior
    from public.notification_outbox o
   where o.tenant_id = v_ctx and o.destino = 'cliente' and o.template = 'turno_reasignado'
     and o.params ->> 'booking_id' = v_booking_id::text
     and o.created_at <= v_fila.created_at
     and o.created_at > coalesce(
           (select max(s.created_at) from public.notification_outbox s
             where s.tenant_id = v_ctx and s.destino = 'cliente' and s.template = 'turno_reasignado'
               and s.params ->> 'booking_id' = v_booking_id::text and s.status = 'sent'
               and s.created_at < v_fila.created_at),
           '-infinity'::timestamptz)
   order by o.created_at, o.id
   limit 1;

  v_vigente := v_turno.status in ('pending', 'confirmed')
    and lower(v_turno.time_range) > now()
    and v_turno.professional_id is distinct from v_anterior
    and not exists (select 1 from public.end_customers ec
                     where ec.tenant_id = v_ctx and ec.id = v_turno.end_customer_id and ec.deleted_at is not null)
    and not exists (select 1 from public.notification_outbox n
                     where n.tenant_id = v_ctx and n.destino = 'cliente' and n.template = 'turno_reasignado'
                       and n.params ->> 'booking_id' = v_booking_id::text
                       and (n.created_at, n.id) > (v_fila.created_at, v_fila.id));

  if v_vigente and p_token_hash is not null then
    insert into public.enlaces_turno (tenant_id, booking_id, token_hash, vence_at)
    values (v_ctx, v_booking_id, p_token_hash, lower(v_turno.time_range));
  end if;

  return query
    select v_vigente, p.name::text, p.is_active, t.slug::text
      from public.tenants t
      left join public.professionals p on p.tenant_id = t.id and p.id = v_anterior
     where t.id = v_ctx;
end
$$;

revoke all on function public.reasignacion_de_outbox(uuid, text) from public, anon, authenticated, service_role;
grant execute on function public.reasignacion_de_outbox(uuid, text) to enviador;
