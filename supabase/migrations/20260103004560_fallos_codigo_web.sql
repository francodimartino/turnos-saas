-- Intentos fallidos al canjear un código de acceso de la web, para limitarlos por IP.
-- Migración aditiva: una tabla nueva con sus triggers de poda y de purga y los privilegios de esa tabla.
--
-- Cada código admite 5 intentos en total; sin otro tope, quien conoce el email de una persona puede gastarlos desde su
-- propia conexión y dejarla sin entrar. `fallos_codigo_web` tiene una fila por canje rechazado (con o sin código
-- pedido: la respuesta no puede revelarlo), con el HMAC del email y de la IP de quien lo intentó (nunca en claro; el
-- servicio calcula los HMAC con una clave que la base no ve). Con ella el servicio limita los fallos de una misma IP
-- sobre el código vigente de un email y por hora y negocio. Se conserva una hora: cada fila nueva borra las de su
-- negocio con más de una hora, y al purgar un negocio se borran todas. No hay forma de ligarla a una ficha (el email es
-- un HMAC), así que expira sola en vez de borrarse con la anonimización de la ficha.
--     web_reservas  SELECT; INSERT (tenant_id, email_hash, ip_hash)   -- id y created_at los pone la base; sin UPDATE ni DELETE

create table public.fallos_codigo_web (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants (id),
  email_hash text not null check (email_hash ~ '^[0-9a-f]{64}$'),
  ip_hash text not null check (ip_hash ~ '^[0-9a-f]{64}$'),
  created_at timestamptz not null default now()
);

create index fallos_codigo_web_email_idx on public.fallos_codigo_web (tenant_id, ip_hash, email_hash, created_at desc);
create index fallos_codigo_web_ip_idx on public.fallos_codigo_web (tenant_id, ip_hash, created_at desc);

alter table public.fallos_codigo_web enable row level security;

create policy tenant_isolation on public.fallos_codigo_web
  using (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid);

revoke all on public.fallos_codigo_web from public, anon, authenticated, service_role;

grant select on public.fallos_codigo_web to web_reservas;
grant insert (tenant_id, email_hash, ip_hash) on public.fallos_codigo_web to web_reservas;

-- Poda: SECURITY DEFINER porque quien inserta no tiene permiso de borrado.
create function public.podar_fallos_codigo_web_del_tenant()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  delete from public.fallos_codigo_web f
   where f.tenant_id = new.tenant_id and f.id <> new.id and f.created_at < now() - interval '1 hour';
  return null;
end
$$;

revoke all on function public.podar_fallos_codigo_web_del_tenant() from public, anon, authenticated, service_role;

create trigger podar_fallos_codigo_web_al_insertar
  after insert on public.fallos_codigo_web
  for each row
  execute function public.podar_fallos_codigo_web_del_tenant();

-- Al terminar la purga de un negocio no queda ningún rastro de los intentos de sus visitantes.
create function public.borrar_fallos_codigo_web_de_tenant_purgado()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  delete from public.fallos_codigo_web f where f.tenant_id = new.id;
  return null;
end
$$;

revoke all on function public.borrar_fallos_codigo_web_de_tenant_purgado()
  from public, anon, authenticated, service_role;

create trigger borrar_fallos_codigo_web_al_purgar
  after update of status on public.tenants
  for each row
  when (new.status = 'purged' and old.status is distinct from 'purged')
  execute function public.borrar_fallos_codigo_web_de_tenant_purgado();
