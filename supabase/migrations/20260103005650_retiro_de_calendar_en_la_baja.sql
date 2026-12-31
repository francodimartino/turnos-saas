-- Dar de baja a quien atiende corta su Google Calendar (ARCHITECTURE.md §7.1).
--
-- En la misma transacción de la baja (de la cuenta: `tenant_users.is_active`; o del perfil: `professionals.is_active`) la
-- conexión sale de `tenant_integrations` y pasa a `calendar_retiros`, así ninguna sincronización (panel, bot, web,
-- enviador) la encuentra. El secret de Vault queda hasta que el enviador borra los eventos futuros, revoca el token y
-- cierra el retiro. Nada llama a Google acá. Reactivar no reconecta; una conexión nueva es otra fila y no se toca.
--
-- Reemplaza el disparador `professionals_baja_secret_calendar`, que borraba el secret en el acto.
--
-- No es destructiva: crea dos tablas, funciones y disparadores. Cómo volver atrás: borrar los disparadores, las
-- funciones y las tablas de acá, y volver a crear `professionals_baja_secret_calendar` (20260102000100) y
-- `cuenta_tiene_calendar_conectado` (20260103005470).

create table public.calendar_retiros (
  id                  uuid        primary key default gen_random_uuid(),
  tenant_id           uuid        not null references public.tenants (id) on delete cascade,
  professional_id     uuid        not null,  -- sin FK: el retiro sobrevive al borrado del perfil
  cuenta              uuid,                  -- cuenta de Auth vinculada al perfil, para decidir si se revoca
  secret_id           uuid,
  estado              text        not null default 'pendiente' check (estado in ('pendiente', 'completo', 'vencido')),
  intentos            integer     not null default 0,
  proximo_intento_at  timestamptz not null,
  vence_at            timestamptz not null,
  eventos_sin_borrar  integer     not null default 0,
  creado_at           timestamptz not null default now(),
  cerrado_at          timestamptz
);
create index calendar_retiros_profesional_idx on public.calendar_retiros (tenant_id, professional_id, creado_at desc);
create index calendar_retiros_pendientes_idx on public.calendar_retiros (proximo_intento_at) where estado = 'pendiente';
create index calendar_retiros_cuenta_idx on public.calendar_retiros (cuenta) where estado = 'pendiente';

create table public.calendar_retiro_eventos (
  retiro_id  uuid not null references public.calendar_retiros (id) on delete cascade,
  tenant_id  uuid not null,
  booking_id uuid not null,
  event_id   text not null,
  primary key (retiro_id, event_id)
);

alter table public.calendar_retiros enable row level security;
alter table public.calendar_retiros force row level security;
alter table public.calendar_retiro_eventos enable row level security;
alter table public.calendar_retiro_eventos force row level security;

create policy tenant_isolation on public.calendar_retiros
  using (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid);
create policy tenant_isolation on public.calendar_retiro_eventos
  using (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid);

-- Solo el dueño, y solo mientras corre una función con esa capacidad (docs/force-rls.md): el reclamo del enviador, la
-- comprobación del permiso de Google de una cuenta y la purga.
create policy dueno_cruza_negocios on public.calendar_retiros
  using (
    pg_has_role(current_user, (select c.relowner from pg_class c where c.oid = 'public.calendar_retiros'::regclass), 'USAGE')
    and current_setting('application_name', true) = any ('{cruza_negocios:outbox,cruza_negocios:resolucion,cruza_negocios:purga}'::text[])
  )
  with check (
    pg_has_role(current_user, (select c.relowner from pg_class c where c.oid = 'public.calendar_retiros'::regclass), 'USAGE')
    and current_setting('application_name', true) = any ('{cruza_negocios:outbox,cruza_negocios:resolucion,cruza_negocios:purga}'::text[])
  );

revoke all on public.calendar_retiros from public, anon, authenticated, service_role;
revoke all on public.calendar_retiro_eventos from public, anon, authenticated, service_role;
-- El panel muestra cómo terminó: sin el secret ni la cuenta.
grant select (tenant_id, professional_id, estado, eventos_sin_borrar, creado_at, cerrado_at)
  on public.calendar_retiros to dashboard_service;

-- El secret muere con el retiro, también si la fila se va por cascada.
create function public.calendar_retiros_borrar_secret()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  delete from vault.secrets s where s.id = old.secret_id;
  return null;
end
$$;
create trigger calendar_retiros_borrar_secret
  after delete on public.calendar_retiros
  for each row when (old.secret_id is not null)
  execute function public.calendar_retiros_borrar_secret();

-- Interna: retira la conexión de un perfil. La llaman los disparadores de baja.
create function public.iniciar_retiro_calendar(p_tenant_id uuid, p_professional_id uuid)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
  v_actor uuid := nullif(current_setting('app.current_actor_id', true), '')::uuid;
  v_integracion uuid;
  v_secret uuid;
  v_cuenta uuid;
  v_retiro uuid;
begin
  perform pg_catalog.set_config('app.current_tenant_id', p_tenant_id::text, true);
  -- el mismo lock que toman las desconexiones del panel
  perform pg_catalog.pg_advisory_xact_lock(
    pg_catalog.hashtextextended('google_calendar:' || p_professional_id::text, 0));

  delete from public.tenant_integrations ti
   where ti.tenant_id = p_tenant_id
     and ti.professional_id = p_professional_id
     and ti.integration_type = 'google_calendar'
  returning ti.id, ti.secret_id into v_integracion, v_secret;

  if v_integracion is not null and v_secret is not null then
    select u.auth_user_id into v_cuenta
      from public.professionals p
      join public.tenant_users u on u.id = p.tenant_user_id and u.tenant_id = p.tenant_id
     where p.tenant_id = p_tenant_id and p.id = p_professional_id;

    -- La espera cubre las escrituras a Google que ya estaban en vuelo (ninguna dura más de 40 s).
    insert into public.calendar_retiros (tenant_id, professional_id, cuenta, secret_id, proximo_intento_at, vence_at)
    values (p_tenant_id, p_professional_id, v_cuenta, v_secret, now() + interval '2 minutes', now() + interval '24 hours')
    returning id into v_retiro;

    -- Los turnos futuros que tienen o pueden tener evento: sin id guardado, el determinístico (el id del turno sin
    -- guiones, `id_evento_de_turno`).
    insert into public.calendar_retiro_eventos (retiro_id, tenant_id, booking_id, event_id)
    select v_retiro, b.tenant_id, b.id, coalesce(b.google_calendar_event_id, pg_catalog.replace(b.id::text, '-', ''))
      from public.bookings b
     where b.tenant_id = p_tenant_id
       and b.professional_id = p_professional_id
       and pg_catalog.lower(b.time_range) > now()
       and (b.google_calendar_event_id is not null or b.status = 'confirmed');

    -- Sin conexión, el turno ya no tiene evento que sincronizar: el id queda en el retiro.
    update public.bookings b
       set google_calendar_event_id = null
     where b.tenant_id = p_tenant_id
       and b.professional_id = p_professional_id
       and pg_catalog.lower(b.time_range) > now()
       and b.google_calendar_event_id is not null;

    perform public.audit_log_append(
      p_tenant_id, case when v_actor is null then 'system' else 'staff' end, v_actor,
      'calendar_retiro_iniciado', 'professionals', p_professional_id, '{}'::jsonb);
  end if;

  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
end
$$;

drop trigger professionals_baja_secret_calendar on public.professionals;
drop function public.professionals_baja_secret_calendar();

create function public.professionals_baja_retira_calendar()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  perform public.iniciar_retiro_calendar(new.tenant_id, new.id);
  return null;
end
$$;
create trigger professionals_baja_retira_calendar
  after update of is_active on public.professionals
  for each row when (old.is_active and not new.is_active)
  execute function public.professionals_baja_retira_calendar();

create function public.tenant_users_baja_retira_calendar()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
  v_profesional uuid;
begin
  perform pg_catalog.set_config('app.current_tenant_id', new.tenant_id::text, true);
  for v_profesional in
    select p.id from public.professionals p where p.tenant_id = new.tenant_id and p.tenant_user_id = new.id order by p.id
  loop
    perform public.iniciar_retiro_calendar(new.tenant_id, v_profesional);
  end loop;
  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  return null;
end
$$;
create trigger tenant_users_baja_retira_calendar
  after update of is_active on public.tenant_users
  for each row when (old.is_active and not new.is_active)
  execute function public.tenant_users_baja_retira_calendar();

-- Una sincronización que ya estaba en vuelo guarda su id después de la baja: ese evento se suma al retiro. Si el perfil
-- ya tiene una conexión nueva, el evento es de ella y sale del retiro.
create function public.bookings_evento_tras_retiro()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  if exists (select 1 from public.tenant_integrations ti
              where ti.tenant_id = new.tenant_id and ti.professional_id = new.professional_id
                and ti.integration_type = 'google_calendar') then
    delete from public.calendar_retiro_eventos e
     using public.calendar_retiros r
     where r.id = e.retiro_id and r.tenant_id = new.tenant_id and r.professional_id = new.professional_id
       and e.tenant_id = new.tenant_id and e.event_id = new.google_calendar_event_id;
  elsif pg_catalog.lower(new.time_range) > now() then
    insert into public.calendar_retiro_eventos (retiro_id, tenant_id, booking_id, event_id)
    select r.id, r.tenant_id, new.id, new.google_calendar_event_id
      from public.calendar_retiros r
     where r.tenant_id = new.tenant_id and r.professional_id = new.professional_id and r.estado = 'pendiente'
     order by r.creado_at desc
     limit 1
    on conflict do nothing;
  end if;
  return null;
end
$$;
create trigger bookings_evento_tras_retiro
  after update of google_calendar_event_id on public.bookings
  for each row when (new.google_calendar_event_id is not null
                     and new.google_calendar_event_id is distinct from old.google_calendar_event_id)
  execute function public.bookings_evento_tras_retiro();

-- Un retiro por llamada, con arriendo: el reclamo cuenta un intento y `intentos` identifica a quien lo tiene.
create function public.reclamar_retiro_calendar(p_arriendo_seg integer)
returns table (id uuid, tenant_id uuid, cuenta uuid, intentos integer, agotado boolean, secreto text)
language plpgsql
volatile
security definer
set search_path = ''
set application_name = 'cruza_negocios:outbox'
as $$
#variable_conflict use_column
declare
  v_fila public.calendar_retiros;
begin
  if p_arriendo_seg is null or p_arriendo_seg not between 30 and 3600 then
    raise exception 'arriendo invalido' using errcode = 'invalid_parameter_value';
  end if;
  select r.* into v_fila
    from public.calendar_retiros r
   where r.estado = 'pendiente' and r.proximo_intento_at <= now()
   order by r.proximo_intento_at
   limit 1
   for update skip locked;
  if not found then
    return;
  end if;
  update public.calendar_retiros r
     set intentos = r.intentos + 1, proximo_intento_at = now() + pg_catalog.make_interval(secs => p_arriendo_seg)
   where r.id = v_fila.id;
  return query
    select v_fila.id, v_fila.tenant_id, v_fila.cuenta, v_fila.intentos + 1,
           v_fila.intentos + 1 >= 10 or now() >= v_fila.vence_at,
           (select s.decrypted_secret from vault.decrypted_secrets s where s.id = v_fila.secret_id);
end
$$;

create function public.eventos_retiro_calendar(p_id uuid, p_intentos integer)
returns setof text
language sql
stable
security definer
set search_path = ''
as $$
  select e.event_id
    from public.calendar_retiro_eventos e
    join public.calendar_retiros r on r.id = e.retiro_id and r.tenant_id = e.tenant_id
   where r.id = p_id and r.intentos = p_intentos and r.estado = 'pendiente'
     and r.tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid
   order by e.event_id
   limit 500
$$;

create function public.marcar_evento_retirado(p_id uuid, p_intentos integer, p_evento_id text)
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
as $$
begin
  delete from public.calendar_retiro_eventos e
   using public.calendar_retiros r
   where r.id = e.retiro_id and r.id = p_id and r.intentos = p_intentos and r.estado = 'pendiente'
     and r.tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid
     and e.tenant_id = r.tenant_id and e.event_id = p_evento_id;
  return found;
end
$$;

-- ¿Revocar rompería otra conexión? Google anula el permiso de la cuenta entera: un calendario conectado de la cuenta en
-- cualquier negocio, otra conexión del mismo perfil u otro retiro pendiente de la cuenta lo impiden.
create function public.retiro_calendar_permiso_en_uso(p_id uuid, p_intentos integer)
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
set application_name = 'cruza_negocios:resolucion'
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_retiro public.calendar_retiros;
  v_ficha record;
  v_usa boolean;
begin
  select r.* into v_retiro from public.calendar_retiros r
   where r.id = p_id and r.intentos = p_intentos and r.tenant_id = v_ctx;
  if not found then
    return true;  -- sin reclamo no se revoca
  end if;
  v_usa := exists (select 1 from public.tenant_integrations ti
                    where ti.tenant_id = v_ctx and ti.professional_id = v_retiro.professional_id
                      and ti.integration_type = 'google_calendar');
  -- Otro retiro de la cuenta impide revocar solo mientras le queden eventos por borrar: así, con dos a la vez, el
  -- último en terminar de borrar revoca.
  if not v_usa then
    for v_ficha in
      select r.id, r.tenant_id from public.calendar_retiros r
       where r.cuenta = v_retiro.cuenta and r.id <> p_id and r.estado = 'pendiente'
    loop
      perform pg_catalog.set_config('app.current_tenant_id', v_ficha.tenant_id::text, true);
      v_usa := exists (select 1 from public.calendar_retiro_eventos e
                        where e.retiro_id = v_ficha.id and e.tenant_id = v_ficha.tenant_id);
      exit when v_usa;
    end loop;
    perform pg_catalog.set_config('app.current_tenant_id', v_ctx::text, true);
  end if;
  if not v_usa and v_retiro.cuenta is not null then
    for v_ficha in
      select tu.id, tu.tenant_id from public.tenant_users tu where tu.auth_user_id = v_retiro.cuenta order by tu.tenant_id
    loop
      perform pg_catalog.set_config('app.current_tenant_id', v_ficha.tenant_id::text, true);
      v_usa := exists (select 1 from public.professionals p
                         join public.tenant_integrations i on i.tenant_id = p.tenant_id and i.professional_id = p.id
                        where p.tenant_id = v_ficha.tenant_id and p.tenant_user_id = v_ficha.id
                          and i.integration_type = 'google_calendar');
      exit when v_usa;
    end loop;
    perform pg_catalog.set_config('app.current_tenant_id', v_ctx::text, true);
  end if;
  return v_usa;
end
$$;

create function public.reprogramar_retiro_calendar(p_id uuid, p_intentos integer)
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
as $$
begin
  update public.calendar_retiros r
     set proximo_intento_at = now() + pg_catalog.make_interval(secs => least(60 * 2 ^ least(r.intentos - 1, 8), 14400))
   where r.id = p_id and r.intentos = p_intentos and r.estado = 'pendiente'
     and r.tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  return found;
end
$$;

-- Borra el secret y los ids pendientes, y deja cuántos eventos pudieron quedar en Google.
create function public.cerrar_retiro_calendar(p_id uuid, p_intentos integer)
returns integer
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_retiro public.calendar_retiros;
  v_quedan integer;
begin
  select r.* into v_retiro from public.calendar_retiros r
   where r.id = p_id and r.intentos = p_intentos and r.estado = 'pendiente' and r.tenant_id = v_ctx
     for update;
  if not found then
    return null;
  end if;
  delete from public.calendar_retiro_eventos e where e.retiro_id = p_id and e.tenant_id = v_ctx;
  get diagnostics v_quedan = row_count;
  delete from vault.secrets s where s.id = v_retiro.secret_id;
  update public.calendar_retiros r
     set estado = case when v_quedan = 0 then 'completo' else 'vencido' end,
         eventos_sin_borrar = v_quedan, secret_id = null, cerrado_at = now()
   where r.id = p_id;
  perform public.audit_log_append(
    v_ctx, 'system', null, 'calendar_retiro_cerrado', 'professionals', v_retiro.professional_id,
    jsonb_build_object('eventos_sin_borrar', v_quedan));
  return v_quedan;
end
$$;

-- No se conecta un calendario en el perfil de una cuenta dada de baja: la baja ya retiró el que hubiera. El `for share`
-- serializa con una baja en curso. Corre con los permisos de quien inserta (la función definer de la conexión).
create function public.tenant_integrations_exige_cuenta_activa()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  v_activa boolean;
begin
  select u.is_active into v_activa
    from public.professionals p
    join public.tenant_users u on u.id = p.tenant_user_id and u.tenant_id = p.tenant_id
   where p.id = new.professional_id and p.tenant_id = new.tenant_id
     for share of u;
  if v_activa is false then
    raise exception 'la cuenta del profesional esta dada de baja' using errcode = 'insufficient_privilege';
  end if;
  return new;
end
$$;
create trigger tenant_integrations_exige_cuenta_activa
  before insert on public.tenant_integrations
  for each row when (new.integration_type = 'google_calendar' and new.professional_id is not null)
  execute function public.tenant_integrations_exige_cuenta_activa();
revoke all on function public.tenant_integrations_exige_cuenta_activa() from public, anon, authenticated, service_role;

-- La purga del negocio no espera a Google: borra sus retiros (y con ellos los secrets).
create function public.borrar_retiros_calendar_de_tenant_purgado()
returns trigger
language plpgsql
security definer
set search_path = ''
set application_name = 'cruza_negocios:purga'
as $$
begin
  delete from public.calendar_retiros r where r.tenant_id = new.id;
  return null;
end
$$;
create trigger borrar_retiros_calendar_al_purgar
  after update of status on public.tenants
  for each row when (new.status = 'purged' and old.status is distinct from 'purged')
  execute function public.borrar_retiros_calendar_de_tenant_purgado();

revoke all on function
  public.calendar_retiros_borrar_secret(), public.iniciar_retiro_calendar(uuid, uuid),
  public.professionals_baja_retira_calendar(), public.tenant_users_baja_retira_calendar(),
  public.bookings_evento_tras_retiro(), public.reclamar_retiro_calendar(integer),
  public.eventos_retiro_calendar(uuid, integer), public.marcar_evento_retirado(uuid, integer, text),
  public.retiro_calendar_permiso_en_uso(uuid, integer), public.reprogramar_retiro_calendar(uuid, integer),
  public.cerrar_retiro_calendar(uuid, integer), public.borrar_retiros_calendar_de_tenant_purgado()
  from public, anon, authenticated, service_role;
grant execute on function
  public.reclamar_retiro_calendar(integer), public.eventos_retiro_calendar(uuid, integer),
  public.marcar_evento_retirado(uuid, integer, text), public.retiro_calendar_permiso_en_uso(uuid, integer),
  public.reprogramar_retiro_calendar(uuid, integer), public.cerrar_retiro_calendar(uuid, integer)
  to enviador;

-- Revocar desde una desconexión del panel no puede dejar sin credencial a un retiro pendiente de la misma cuenta.
create or replace function public.cuenta_tiene_calendar_conectado()
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
set application_name = 'cruza_negocios:resolucion'
as $$
declare
  v_actor uuid := nullif(current_setting('app.current_actor_id', true), '')::uuid;
  v_previo text := current_setting('app.current_tenant_id', true);
  v_ficha record;
  v_conectado boolean := false;
begin
  if v_actor is null then
    raise exception 'falta la cuenta en el contexto' using errcode = 'insufficient_privilege';
  end if;

  for v_ficha in
    select tu.id, tu.tenant_id from public.tenant_users tu where tu.auth_user_id = v_actor order by tu.tenant_id
  loop
    perform pg_catalog.set_config('app.current_tenant_id', v_ficha.tenant_id::text, true);
    select exists (
      select 1
        from public.professionals p
        join public.tenant_integrations i on i.tenant_id = p.tenant_id and i.professional_id = p.id
       where p.tenant_id = v_ficha.tenant_id
         and p.tenant_user_id = v_ficha.id
         and i.integration_type = 'google_calendar'
    ) into v_conectado;
    exit when v_conectado;
  end loop;

  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  -- Un retiro pendiente todavía necesita el permiso para borrar sus eventos.
  return v_conectado
      or exists (select 1 from public.calendar_retiros r where r.cuenta = v_actor and r.estado = 'pendiente');
end
$$;
