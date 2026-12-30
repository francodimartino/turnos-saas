-- end_customers.telefono_confiable: origen del teléfono de la ficha (ARCHITECTURE.md §2.8).
--
-- El bot une a quien comparte su contacto con una ficha existente del mismo teléfono. En la web de reservas el número se
-- escribe a mano y nadie comprueba que sea de esa persona: unir por él mostraba la ficha y los turnos de otro. Ahora
-- solo se une por un número que cargó el negocio desde el panel (o que verificó el canal de chat).
--
-- La marca la pone la base según el rol que escribe el teléfono, no cada ruta:
--   dashboard_service  el número nuevo o corregido es confiable; reescribir el mismo no cambia la marca (el panel
--                      escribe la columna en toda edición, aunque el número no se haya tocado)
--   bot_service        confiable: el contacto compartido es el del propio remitente, verificado por el canal
--   web_reservas       un número distinto nunca es confiable; reescribir el mismo no cambia la marca
--   cualquier otro     un número distinto no es confiable salvo que la sentencia lo marque explícitamente
-- Sin teléfono no hay marca. Ningún rol de aplicación tiene permiso de escritura sobre la columna.
--
-- Fichas que ya existen: quedan como no confiables, salvo las que la auditoría muestra que el teléfono lo escribió el
-- negocio y que la web nunca escribió el suyo.
--
-- No destructiva: agrega una columna con valor por defecto, funciones y triggers.
--
-- Volver atrás: drop trigger marcar_origen_del_telefono, recordar_telefono_confiable_al_borrar (end_customers) y
-- heredar_telefono_confiable_al_unir (audit_log), sus funciones y la columna. El bot tiene que volver antes a la
-- versión que no la consulta.

alter table public.end_customers add column telefono_confiable boolean not null default false;

comment on column public.end_customers.telefono_confiable is
  'El teléfono lo cargó el negocio o lo verificó el canal de chat: el bot solo une fichas por un número así.';

update public.end_customers ec
   set telefono_confiable = true
 where ec.phone is not null
   and ec.deleted_at is null
   and exists (select 1 from public.audit_log a
                where a.tenant_id = ec.tenant_id and a.entity = 'end_customers' and a.entity_id = ec.id
                  and a.actor_type = 'staff' and a.action in ('customer_created', 'customer_updated')
                  and a.metadata -> 'campos' ? 'phone')
   and not exists (select 1 from public.audit_log w
                    where w.tenant_id = ec.tenant_id and w.entity = 'end_customers' and w.entity_id = ec.id
                      and w.actor_type = 'web'
                      and w.metadata -> 'campos' ?| array['telefono', 'phone']);

-- SECURITY INVOKER a propósito: current_user es el rol que escribe (dentro de una función SECURITY DEFINER, su dueño).
create function public.marcar_origen_del_telefono()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if new.phone is null then
    new.telefono_confiable := false;
  elsif current_user = 'bot_service' then
    new.telefono_confiable := true;
  elsif tg_op = 'INSERT' then
    if current_user = 'dashboard_service' then
      new.telefono_confiable := true;
    elsif current_user = 'web_reservas' then
      new.telefono_confiable := false;
    end if;
  elsif new.phone is distinct from old.phone then
    if current_user = 'dashboard_service' then
      new.telefono_confiable := true;
    elsif new.telefono_confiable is not distinct from old.telefono_confiable then
      new.telefono_confiable := false;
    end if;
  end if;
  return new;
end
$$;

revoke all on function public.marcar_origen_del_telefono() from public, anon, authenticated, service_role;

create trigger marcar_origen_del_telefono
  before insert or update of phone, telefono_confiable on public.end_customers
  for each row execute function public.marcar_origen_del_telefono();

-- Unir fichas: si el número con el que queda la principal era confiable en la absorbida, sigue siéndolo. La unión copia
-- el número y después anonimiza la absorbida (que pierde teléfono y marca) antes de dejar su constancia, así que se
-- recuerda al anonimizar y se aplica al escribirse la constancia, sin depender del cuerpo de la función de unir. Solo
-- cuenta la constancia de una unión hecha desde el panel (actor 'staff', que la base deduce del rol de conexión).
create function public.recordar_telefono_confiable_al_borrar()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  perform set_config('app.telefono_confiable_borrado', old.id::text || ' ' || old.phone, true);
  return null;
end
$$;

revoke all on function public.recordar_telefono_confiable_al_borrar() from public, anon, authenticated, service_role;

create trigger recordar_telefono_confiable_al_borrar
  after update of deleted_at on public.end_customers
  for each row
  when (old.deleted_at is null and new.deleted_at is not null and old.telefono_confiable and old.phone is not null)
  execute function public.recordar_telefono_confiable_al_borrar();

create function public.heredar_telefono_confiable_al_unir()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  update public.end_customers ec
     set telefono_confiable = true
   where ec.tenant_id = new.tenant_id
     and ec.id = new.entity_id
     and not ec.telefono_confiable
     and current_setting('app.telefono_confiable_borrado', true) = (new.metadata ->> 'absorbida_id') || ' ' || ec.phone;
  return null;
end
$$;

revoke all on function public.heredar_telefono_confiable_al_unir() from public, anon, authenticated, service_role;

create trigger heredar_telefono_confiable_al_unir
  after insert on public.audit_log
  for each row
  when (new.action = 'customers_merged' and new.actor_type = 'staff')
  execute function public.heredar_telefono_confiable_al_unir();
