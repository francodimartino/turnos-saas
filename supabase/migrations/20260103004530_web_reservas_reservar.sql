-- Lo que la web de reservas necesita para reservar: liberar los pendientes vencidos que estorban y contar las
-- reservas por hora de una misma IP.
-- Migración aditiva: un EXECUTE, una tabla nueva con sus triggers de poda y de purga, y los privilegios de esa tabla.
--
-- 1) web_reservas ejecuta release_expired_pending_overlaps(profesional, rango): igual que el bot y el panel, al
--    reservar sobre un turno 'pending' ya vencido lo cancela para dejar el horario libre (el exclusion constraint lo
--    sigue contando como ocupado hasta que el job lo cancela). La función exige el contexto de tenant y que el
--    profesional sea de ese tenant: no cambia.
--
-- 2) reservas_web_ip: una fila por reserva creada desde la web, con el HMAC de la IP de quien la pidió (nunca la IP en
--    claro; el servicio calcula el HMAC con una clave que la base no ve). Sirve para el tope de reservas por hora de
--    una misma IP en un negocio. Se conserva una hora, igual que los códigos de acceso: cada fila nueva borra las de
--    su negocio con más de una hora, y al purgar un negocio se borran todas.
--     web_reservas  SELECT; INSERT (tenant_id, ip_hash)   -- id y created_at los pone la base; sin UPDATE ni DELETE

grant execute on function public.release_expired_pending_overlaps(uuid, tstzrange) to web_reservas;

create table public.reservas_web_ip (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants (id),
  ip_hash text not null check (ip_hash ~ '^[0-9a-f]{64}$'),
  created_at timestamptz not null default now()
);

create index reservas_web_ip_idx on public.reservas_web_ip (tenant_id, ip_hash, created_at desc);

alter table public.reservas_web_ip enable row level security;

create policy tenant_isolation on public.reservas_web_ip
  using (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid);

revoke all on public.reservas_web_ip from public, anon, authenticated, service_role;

grant select on public.reservas_web_ip to web_reservas;
grant insert (tenant_id, ip_hash) on public.reservas_web_ip to web_reservas;

-- Poda: SECURITY DEFINER porque quien inserta no tiene permiso de borrado.
create function public.podar_reservas_web_ip_del_tenant()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  delete from public.reservas_web_ip r
   where r.tenant_id = new.tenant_id and r.id <> new.id and r.created_at < now() - interval '1 hour';
  return null;
end
$$;

revoke all on function public.podar_reservas_web_ip_del_tenant() from public, anon, authenticated, service_role;

create trigger podar_reservas_web_ip_al_insertar
  after insert on public.reservas_web_ip
  for each row
  execute function public.podar_reservas_web_ip_del_tenant();

-- Al terminar la purga de un negocio no queda ningún rastro de las IP de sus visitantes.
create function public.borrar_reservas_web_ip_de_tenant_purgado()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  delete from public.reservas_web_ip r where r.tenant_id = new.id;
  return null;
end
$$;

revoke all on function public.borrar_reservas_web_ip_de_tenant_purgado()
  from public, anon, authenticated, service_role;

create trigger borrar_reservas_web_ip_al_purgar
  after update of status on public.tenants
  for each row
  when (new.status = 'purged' and old.status is distinct from 'purged')
  execute function public.borrar_reservas_web_ip_de_tenant_purgado();
