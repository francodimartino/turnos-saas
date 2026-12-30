-- Cómo terminó un turno que no llegó a confirmarse, y el motivo que dio el negocio al rechazarlo.
--
-- `bookings.cierre` distingue, entre los turnos cancelados, el que el negocio rechazó ('rechazado') del que venció sin
-- respuesta ('vencido'). En null es una cancelación común, y así quedan los turnos anteriores a esta migración: el
-- dato no se reconstruye. Los estados de `bookings` no cambian.
--
--   * 'rechazado' lo escribe el panel al rechazar el turno.
--   * 'vencido' lo pone un disparador en toda cancelación de un 'pending' con el plazo cumplido que no diga otra cosa:
--     así cubre el job de vencimiento, la liberación de un horario pedido de nuevo y cualquier otro camino, sin
--     redefinir sus funciones.
--
-- El motivo es texto libre y puede llevar datos personales, así que vive en una tabla propia con los privilegios justos:
-- el panel lo inserta, la web de reservas lo lee y el enviador (que no lee tablas) lo obtiene de la función
-- `motivo_rechazo_outbox` solo para el aviso de rechazo que está por enviar. Nadie más accede. Al anonimizar la ficha (panel, web,
-- bot, baja del negocio y reaplicación de un borrado tras restaurar una copia) un disparador sobre `end_customers` lo
-- borra. No va a `audit_log`, al outbox ni a los logs.
--
-- Migración no destructiva: una columna nullable, una tabla, funciones y disparadores nuevos.
-- Volver atrás: drop trigger rechazos_turno_borrar_al_anonimizar on public.end_customers;
-- drop function public.borrar_rechazos_de_ficha_anonimizada(); drop trigger bookings_marcar_vencido on public.bookings;
-- drop function public.bookings_marcar_vencido(); drop function public.motivo_rechazo_outbox(uuid);
-- drop table public.rechazos_turno;
-- alter table public.bookings drop column cierre;

alter table public.bookings
  add column cierre text null
    constraint bookings_cierre_valido check (cierre in ('rechazado', 'vencido')),
  add constraint bookings_cierre_solo_cancelado check (cierre is null or status = 'cancelled');

create function public.bookings_marcar_vencido()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.cierre := 'vencido';
  return new;
end
$$;

revoke all on function public.bookings_marcar_vencido() from public, anon, authenticated, service_role;

create trigger bookings_marcar_vencido
  before update of status on public.bookings
  for each row
  when (old.status = 'pending' and new.status = 'cancelled' and new.cierre is null
        and old.pending_expires_at <= now())
  execute function public.bookings_marcar_vencido();

create table public.rechazos_turno (
  booking_id uuid primary key,
  tenant_id uuid not null,
  motivo text not null constraint rechazos_turno_motivo_largo check (char_length(motivo) between 1 and 200),
  constraint rechazos_turno_tenant_booking_fkey
    foreign key (tenant_id, booking_id) references public.bookings (tenant_id, id) on delete cascade
);

create index rechazos_turno_tenant_id_idx on public.rechazos_turno (tenant_id);

alter table public.rechazos_turno enable row level security;
alter table public.rechazos_turno force row level security;

create policy tenant_isolation on public.rechazos_turno
  using (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid);

revoke all on public.rechazos_turno from public, anon, authenticated, service_role;
grant insert (booking_id, tenant_id, motivo) on public.rechazos_turno to dashboard_service;
grant select on public.rechazos_turno to web_reservas;

-- El motivo para el aviso `turno_rechazado` pendiente que el enviador está por mandar. Null si la fila no es un aviso
-- de rechazo pendiente del negocio del contexto, o si el turno no tiene motivo.
create function public.motivo_rechazo_outbox(p_outbox_id uuid)
returns text
language plpgsql
stable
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
    select r.motivo
      from public.notification_outbox o
      join public.rechazos_turno r on r.tenant_id = o.tenant_id and r.booking_id::text = o.params ->> 'booking_id'
     where o.id = p_outbox_id
       and o.tenant_id = v_ctx
       and o.status = 'pending'
       and o.template = 'turno_rechazado'
  );
end
$$;

revoke all on function public.motivo_rechazo_outbox(uuid) from public, anon, authenticated, service_role;
grant execute on function public.motivo_rechazo_outbox(uuid) to enviador;

create function public.borrar_rechazos_de_ficha_anonimizada()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
begin
  perform set_config('app.current_tenant_id', new.tenant_id::text, true);
  delete from public.rechazos_turno r
   using public.bookings b
   where r.tenant_id = new.tenant_id
     and b.tenant_id = new.tenant_id
     and b.id = r.booking_id
     and b.end_customer_id = new.id;
  perform set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  return null;
end
$$;

revoke all on function public.borrar_rechazos_de_ficha_anonimizada() from public, anon, authenticated, service_role;

create trigger rechazos_turno_borrar_al_anonimizar
  after update of deleted_at on public.end_customers
  for each row
  when (new.deleted_at is not null)
  execute function public.borrar_rechazos_de_ficha_anonimizada();
