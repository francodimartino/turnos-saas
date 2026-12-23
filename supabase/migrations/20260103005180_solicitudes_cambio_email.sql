-- Solicitudes de cambio de email de los usuarios del panel (staff y owners).
--
-- El cambio se confirma en el email NUEVO (la persona abre el enlace que recibe ahí) y se avisa al viejo. Esta migración
-- es solo la base: la tabla donde vive la solicitud pendiente. Nada de lo que la usa (envío de los emails, confirmación,
-- cambio en Auth) vive en la base.
--
-- Tabla `solicitudes_cambio_email`:
--   * una fila por solicitud: usuario del panel (`tenant_user_id`), negocio, email nuevo, hash del token, vencimiento y
--     marca de uso. El token NO se guarda: solo su hash (SHA-256 o HMAC-SHA-256 en hexadecimal, 64 minúsculas), único en
--     toda la tabla.
--   * como máximo UNA solicitud sin usar por usuario (índice único parcial). Una solicitud sin usar pero ya vencida no
--     bloquea: el disparador de inserción borra las vencidas sin usar del mismo usuario antes de insertar la nueva. Una
--     solicitud vigente sí bloquea (23505): quien quiera reemplazarla la borra antes.
--   * una solicitud usada o vencida no se puede volver a usar: el disparador de actualización rechaza marcar como usada
--     una fila ya usada o vencida (`check_violation`, mensajes `solicitud_cambio_email_usada` y
--     `solicitud_cambio_email_vencida`) y cualquier cambio de otra columna. Marcar el uso con
--     `update ... set usada_at = now() where id = $1 and usada_at is null` es atómico: de dos confirmaciones concurrentes
--     solo una afecta una fila.
--   * vence a lo sumo 48 horas después de crearse; el email nuevo va en minúsculas, hasta 254 caracteres, con el mismo
--     formato mínimo que el de las fichas de clientes y sin espacios ni caracteres de control.
--   * RLS con aislamiento por negocio y FORCE. Sin contexto de negocio no se ve ni se escribe nada.
--   * se borra junto con el usuario (cascada) y cuando el negocio entra en purga o queda purgado (disparador sobre
--     `tenants.status`, que fija el contexto del negocio de la fila mientras borra y lo deja como estaba).
--
-- Privilegios: el rol del panel (`dashboard_service`) puede leer, insertar y borrar solicitudes y solo actualizar
-- `usada_at`. Ningún otro rol de la aplicación tiene acceso. El dueño de la tabla solo la ve sin contexto de negocio con
-- la capacidad de la purga (la poda global; docs/force-rls.md).
--
-- Retención: `podar_datos_web_vencidos` (el job programado) borra las solicitudes cuyo vencimiento pasó hace más de
-- 24 horas, usadas o no, de todos los negocios. Como mucho se conserva una solicitud 72 horas desde que se creó. Para eso
-- se reemplaza la función (mismo nombre, misma firma de argumentos, una columna más en el resultado: `cambios_email`).
--
-- No es destructiva: crea una tabla, tres funciones y dos disparadores y reemplaza la poda sin cambiar lo que ya hacía.
--
-- Volver atrás: drop trigger solicitudes_cambio_email_borrar_al_purgar on public.tenants; drop table
-- public.solicitudes_cambio_email; drop function public.borrar_solicitudes_cambio_email_de_tenant_purgado();
-- drop function public.solicitudes_cambio_email_limpiar_vencidas(); drop function
-- public.solicitudes_cambio_email_validar_uso(); y recrear podar_datos_web_vencidos como en 20260103004630.

create table public.solicitudes_cambio_email (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null,
  tenant_user_id uuid not null,
  email_nuevo text not null,
  token_hash text not null check (token_hash ~ '^[0-9a-f]{64}$'),
  created_at timestamptz not null default now(),
  expira_at timestamptz not null,
  usada_at timestamptz null,
  constraint solicitudes_cambio_email_email_formato check (
    email_nuevo = lower(email_nuevo)
    and length(email_nuevo) between 3 and 254
    and email_nuevo ~ '^[^@[:space:][:cntrl:]]+@[^@[:space:][:cntrl:]]+\.[^@[:space:][:cntrl:]]+$'
  ),
  constraint solicitudes_cambio_email_vigencia check (
    expira_at > created_at and expira_at <= created_at + interval '48 hours'
  ),
  constraint solicitudes_cambio_email_uso check (usada_at is null or usada_at >= created_at),
  constraint solicitudes_cambio_email_usuario_fkey
    foreign key (tenant_id, tenant_user_id)
    references public.tenant_users (tenant_id, id)
    on delete cascade
);

-- el token se busca por su hash: único en toda la tabla
create unique index solicitudes_cambio_email_token_hash_uidx on public.solicitudes_cambio_email (token_hash);
-- como máximo una solicitud sin usar por usuario
create unique index solicitudes_cambio_email_una_vigente_uidx
  on public.solicitudes_cambio_email (tenant_user_id) where usada_at is null;
create index solicitudes_cambio_email_usuario_idx
  on public.solicitudes_cambio_email (tenant_id, tenant_user_id, created_at desc);
create index solicitudes_cambio_email_expira_idx on public.solicitudes_cambio_email (expira_at);

alter table public.solicitudes_cambio_email enable row level security;
alter table public.solicitudes_cambio_email force row level security;

create policy tenant_isolation on public.solicitudes_cambio_email
  using (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid)
  with check (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid);

-- Solo el dueño de la tabla, y solo mientras corre una función con la capacidad de la purga (docs/force-rls.md).
create policy dueno_cruza_negocios on public.solicitudes_cambio_email
  using (
    pg_has_role(current_user, (select c.relowner from pg_class c where c.oid = 'public.solicitudes_cambio_email'::regclass), 'USAGE')
    and current_setting('application_name', true) = any ('{cruza_negocios:purga}'::text[])
  )
  with check (
    pg_has_role(current_user, (select c.relowner from pg_class c where c.oid = 'public.solicitudes_cambio_email'::regclass), 'USAGE')
    and current_setting('application_name', true) = any ('{cruza_negocios:purga}'::text[])
  );

revoke all on public.solicitudes_cambio_email from public, anon, authenticated, service_role;
grant select, insert, delete on public.solicitudes_cambio_email to dashboard_service;
grant update (usada_at) on public.solicitudes_cambio_email to dashboard_service;

-- ---------------------------------------------------------------------------
-- Antes de insertar: las vencidas sin usar del mismo usuario no bloquean la solicitud nueva.
-- Corre con los privilegios y la RLS de quien inserta (no es SECURITY DEFINER): solo toca filas de su negocio.
-- ---------------------------------------------------------------------------
create function public.solicitudes_cambio_email_limpiar_vencidas()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  delete from public.solicitudes_cambio_email s
   where s.tenant_id = new.tenant_id
     and s.tenant_user_id = new.tenant_user_id
     and s.usada_at is null
     and s.expira_at <= now();
  return new;
end
$$;

revoke all on function public.solicitudes_cambio_email_limpiar_vencidas() from public, anon, authenticated, service_role;

create trigger solicitudes_cambio_email_limpiar
  before insert on public.solicitudes_cambio_email
  for each row execute function public.solicitudes_cambio_email_limpiar_vencidas();

-- ---------------------------------------------------------------------------
-- Antes de actualizar: una solicitud usada o vencida no se reutiliza, y lo único que cambia es la marca de uso.
-- ---------------------------------------------------------------------------
create function public.solicitudes_cambio_email_validar_uso()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if new.id is distinct from old.id
     or new.tenant_id is distinct from old.tenant_id
     or new.tenant_user_id is distinct from old.tenant_user_id
     or new.email_nuevo is distinct from old.email_nuevo
     or new.token_hash is distinct from old.token_hash
     or new.created_at is distinct from old.created_at
     or new.expira_at is distinct from old.expira_at then
    raise exception 'solicitud_cambio_email_inmutable' using errcode = 'check_violation';
  end if;
  if old.usada_at is not null then
    raise exception 'solicitud_cambio_email_usada' using errcode = 'check_violation';
  end if;
  if old.expira_at <= now() then
    raise exception 'solicitud_cambio_email_vencida' using errcode = 'check_violation';
  end if;
  return new;
end
$$;

revoke all on function public.solicitudes_cambio_email_validar_uso() from public, anon, authenticated, service_role;

create trigger solicitudes_cambio_email_validar
  before update on public.solicitudes_cambio_email
  for each row execute function public.solicitudes_cambio_email_validar_uso();

-- ---------------------------------------------------------------------------
-- Purga del negocio: no sobrevive ninguna solicitud (guarda un email, dato personal).
-- SECURITY DEFINER: quien purga no tiene grants acá. Fija el contexto del negocio de la fila mientras borra y lo deja
-- como estaba; no cruza negocios.
-- ---------------------------------------------------------------------------
create function public.borrar_solicitudes_cambio_email_de_tenant_purgado()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
begin
  perform set_config('app.current_tenant_id', new.id::text, true);
  delete from public.solicitudes_cambio_email s where s.tenant_id = new.id;
  perform set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  return null;
end
$$;

revoke all on function public.borrar_solicitudes_cambio_email_de_tenant_purgado()
  from public, anon, authenticated, service_role;

create trigger solicitudes_cambio_email_borrar_al_purgar
  after update of status on public.tenants
  for each row
  when (new.status in ('purging', 'purged') and old.status is distinct from new.status)
  execute function public.borrar_solicitudes_cambio_email_de_tenant_purgado();

-- ---------------------------------------------------------------------------
-- Retención: la poda global suma las solicitudes vencidas hace más de 24 horas.
-- Mismo cuerpo que 20260103004630 (lotes de 1000 con FOR UPDATE SKIP LOCKED, hasta 100 lotes por tabla y corrida) con
-- una tabla más. Al recrear la función se vuelven a fijar la capacidad de la purga y los privilegios.
-- ---------------------------------------------------------------------------
drop function public.podar_datos_web_vencidos();

create function public.podar_datos_web_vencidos()
returns table (codigos integer, reservas_ip integer, fallos integer, claves integer, cambios_email integer)
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_lote constant integer := 1000;
  v_max_lotes constant integer := 100;
  v_borradas integer;
  v_lotes integer;
  v_codigos integer := 0;
  v_reservas_ip integer := 0;
  v_fallos integer := 0;
  v_claves integer := 0;
  v_cambios_email integer := 0;
begin
  v_lotes := 0;
  loop
    delete from public.codigos_web c
     using (select x.id from public.codigos_web x
             where x.created_at < now() - interval '1 hour'
             limit v_lote
               for update skip locked) l
     where c.id = l.id;
    get diagnostics v_borradas = row_count;
    v_codigos := v_codigos + v_borradas;
    v_lotes := v_lotes + 1;
    exit when v_borradas < v_lote or v_lotes >= v_max_lotes;
  end loop;

  v_lotes := 0;
  loop
    delete from public.reservas_web_ip r
     using (select x.id from public.reservas_web_ip x
             where x.created_at < now() - interval '1 hour'
             limit v_lote
               for update skip locked) l
     where r.id = l.id;
    get diagnostics v_borradas = row_count;
    v_reservas_ip := v_reservas_ip + v_borradas;
    v_lotes := v_lotes + 1;
    exit when v_borradas < v_lote or v_lotes >= v_max_lotes;
  end loop;

  v_lotes := 0;
  loop
    delete from public.fallos_codigo_web f
     using (select x.id from public.fallos_codigo_web x
             where x.created_at < now() - interval '1 hour'
             limit v_lote
               for update skip locked) l
     where f.id = l.id;
    get diagnostics v_borradas = row_count;
    v_fallos := v_fallos + v_borradas;
    v_lotes := v_lotes + 1;
    exit when v_borradas < v_lote or v_lotes >= v_max_lotes;
  end loop;

  v_lotes := 0;
  loop
    delete from public.claves_reserva_web k
     using (select x.tenant_id, x.end_customer_id, x.clave from public.claves_reserva_web x
             where x.created_at < now() - interval '24 hours'
             limit v_lote
               for update skip locked) l
     where k.tenant_id = l.tenant_id and k.end_customer_id = l.end_customer_id and k.clave = l.clave;
    get diagnostics v_borradas = row_count;
    v_claves := v_claves + v_borradas;
    v_lotes := v_lotes + 1;
    exit when v_borradas < v_lote or v_lotes >= v_max_lotes;
  end loop;

  v_lotes := 0;
  loop
    delete from public.solicitudes_cambio_email s
     using (select x.id from public.solicitudes_cambio_email x
             where x.expira_at < now() - interval '24 hours'
             limit v_lote
               for update skip locked) l
     where s.id = l.id;
    get diagnostics v_borradas = row_count;
    v_cambios_email := v_cambios_email + v_borradas;
    v_lotes := v_lotes + 1;
    exit when v_borradas < v_lote or v_lotes >= v_max_lotes;
  end loop;

  return query select v_codigos, v_reservas_ip, v_fallos, v_claves, v_cambios_email;
end
$$;

alter function public.podar_datos_web_vencidos() set application_name = 'cruza_negocios:purga';

revoke all on function public.podar_datos_web_vencidos() from public, anon, authenticated, service_role;
grant execute on function public.podar_datos_web_vencidos() to scheduler_job;
