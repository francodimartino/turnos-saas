-- Quién atendía antes un turno que cambió de persona, y los datos que faltaban en el aviso al cliente.
--
-- Qué cambia:
--   * `bookings.professional_anterior_id`: la persona que el cliente conocía antes del último traspaso. La escribe el
--     traspaso y vuelve a nulo si el turno regresa con ella. La leen Mis turnos y el enlace privado del turno. No se
--     completa hacia atrás: los turnos pasados antes de esta migración quedan sin ese dato.
--   * `reasignacion_de_outbox` devuelve además el nombre del cliente (para el saludo) y el plazo del negocio para
--     cambiar online. Sigue siendo solo del enviador.
-- Migración no destructiva. Volver atrás: recrear `reasignacion_de_outbox` como en 20260103005660, y borrar la
-- columna (con ella se van la clave foránea y el índice).

alter table public.bookings add column professional_anterior_id uuid null;
alter table public.bookings
  add constraint bookings_tenant_professional_anterior_fkey
  foreign key (tenant_id, professional_anterior_id) references public.professionals (tenant_id, id);
create index bookings_professional_anterior_idx on public.bookings (professional_anterior_id)
  where professional_anterior_id is not null;

-- El cuerpo es el de 20260103005660 más `cliente` y `plazo`; cambiar las columnas devueltas obliga a recrearla.
--   cliente  el nombre de la ficha del turno.
--   plazo    `cancelacion_plazo_horas` tal como está guardado (lo interpreta quien envía).
drop function public.reasignacion_de_outbox(uuid, text);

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
returns table (vigente boolean, anterior text, anterior_activo boolean, slug text, cliente text, plazo text)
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
    select v_vigente, p.name::text, p.is_active, t.slug::text, ec.name::text,
           t.settings ->> 'cancelacion_plazo_horas'
      from public.tenants t
      left join public.professionals p on p.tenant_id = t.id and p.id = v_anterior
      left join public.end_customers ec on ec.tenant_id = t.id and ec.id = v_turno.end_customer_id
     where t.id = v_ctx;
end
$$;

revoke all on function public.reasignacion_de_outbox(uuid, text) from public, anon, authenticated, service_role;
grant execute on function public.reasignacion_de_outbox(uuid, text) to enviador;
