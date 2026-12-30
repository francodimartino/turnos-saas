-- Enlace privado por turno, confirmación de asistencia del cliente y código corto del turno.
--
-- Qué guarda:
--   * `enlaces_turno`: el enlace privado de un turno. Del token solo se guarda el hash (SHA-256 o HMAC-SHA-256 en
--     hexadecimal), único en toda la base; vence a más tardar cuando empieza el turno y se puede revocar.
--   * `confirmaciones_turno`: cuándo el cliente confirmó que va a asistir, una fila por turno como máximo. Va aparte de
--     `bookings.status` y de la propia tabla de turnos, cuyos permisos de escritura son más amplios.
--   * `bookings.codigo`: identificador corto y visible (4 caracteres, sin los que se confunden), no correlativo y sin
--     repetirse entre los turnos que no terminaron de un mismo negocio. Lo genera la base. No es una credencial: conocerlo
--     no da acceso a nada.
--
-- Cambios del turno, para todos los canales (disparador sobre `bookings`): mover el horario borra la confirmación y
-- ningún enlace queda venciendo después del nuevo inicio (el que vencía justo al inicio sigue al turno); cancelarlo o
-- pasarlo a otra ficha (unir fichas) revoca sus enlaces.
--
-- Datos personales: anonimizar una ficha borra los enlaces y las confirmaciones de sus turnos (disparador sobre
-- `end_customers`, que cubre el panel, la web, el bot, la purga de un negocio y la reaplicación de borrados tras
-- restaurar una copia); `podar_enlaces_turno_vencidos`, que llama el job de vencimiento, los borra 30 días después de la
-- fecha del turno.
--
-- Orden de bloqueo para todos: ficha, turno y recién después el enlace o la confirmación.
--
-- Migración no destructiva: tablas, funciones y disparadores nuevos y una columna en `bookings` que se completa para los
-- turnos existentes con un solo recorrido. No borra datos.
--
-- Volver atrás: drop table public.confirmaciones_turno, public.enlaces_turno; drop de los disparadores y funciones
-- nuevos; alter table public.bookings drop column codigo.

-- ---------------------------------------------------------------------------
-- bookings.codigo
-- ---------------------------------------------------------------------------
alter table public.bookings add column codigo text null;

comment on column public.bookings.codigo is
  'Código corto y visible del turno. Lo genera la base. No es una credencial: ningún endpoint lo acepta para dar acceso.';

-- Turnos existentes: un código al azar para cada uno y, mientras haya repetidos entre los que no terminaron, se vuelve
-- a sortear el de todos menos uno. La capacidad `purga` deja que el dueño recorra todos los negocios (docs/force-rls.md).
do $relleno$
declare
  v_previo text := current_setting('application_name', true);
  v_cambiados bigint;
begin
  perform set_config('application_name', 'cruza_negocios:purga', true);

  -- `where b.id is not null` ata la subconsulta a la fila: se evalúa una vez por turno
  update public.bookings b
     set codigo = (select string_agg(substr('ABCDEFGHJKMNPQRSTUVWXYZ23456789', 1 + floor(random() * 31)::int, 1), '')
                     from generate_series(1, 4)
                    where b.id is not null)
   where b.codigo is null;

  loop
    update public.bookings b
       set codigo = (select string_agg(substr('ABCDEFGHJKMNPQRSTUVWXYZ23456789', 1 + floor(random() * 31)::int, 1), '')
                       from generate_series(1, 4)
                      where b.id is not null)
     where b.id in (
       select r.id
         from (select x.id, row_number() over (partition by x.tenant_id, x.codigo order by x.created_at, x.id) as n
                 from public.bookings x
                where upper(x.time_range) > now()) r
        where r.n > 1);
    get diagnostics v_cambiados = row_count;
    exit when v_cambiados = 0;
  end loop;

  perform set_config('application_name', coalesce(v_previo, ''), true);
end
$relleno$;

alter table public.bookings
  alter column codigo set not null,
  add constraint bookings_codigo_formato check (codigo ~ '^[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{4}$');

-- el código va primero: el índice sirve para buscar repetidos y no compite con los de las consultas por negocio
create index bookings_codigo_idx on public.bookings (codigo, tenant_id);

-- Pone el código al crear el turno y lo cambia solo si un turno terminado vuelve al futuro y el suyo ya está tomado.
-- El bloqueo evita que dos transacciones simultáneas tomen el mismo código sin verse entre sí; no espera (si está
-- tomado se sortea otro) y agrupa los códigos en 256 por negocio para que una carga grande no agote la tabla de
-- bloqueos. Corre como quien escribe: la RLS ya limita la búsqueda a su negocio.
create function public.bookings_poner_codigo()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  c_alfabeto constant text := 'ABCDEFGHJKMNPQRSTUVWXYZ23456789';
  c_intentos constant integer := 100;
  v_codigo text;
begin
  if tg_op = 'UPDATE' then
    if new.codigo is distinct from old.codigo then
      raise exception 'el código del turno no se cambia' using errcode = 'check_violation';
    end if;
    -- un turno que no terminó ya tiene un código libre, y uno terminado no lo necesita
    if upper(old.time_range) > now() or upper(new.time_range) <= now() then
      return new;
    end if;
    v_codigo := old.codigo;
  end if;

  for v_intento in 1 .. c_intentos loop
    if v_codigo is null then
      v_codigo := '';
      for v_posicion in 1 .. 4 loop
        v_codigo := v_codigo || substr(c_alfabeto, 1 + floor(random() * length(c_alfabeto))::int, 1);
      end loop;
    end if;
    -- el bloqueo y la búsqueda van en sentencias distintas: la búsqueda ve lo que confirmó quien lo tenía antes
    if pg_try_advisory_xact_lock(hashtext('turnos_codigo:' || new.tenant_id::text), hashtext(v_codigo) & 255) then
      if not exists (
        select 1 from public.bookings b
         where b.codigo = v_codigo and b.tenant_id = new.tenant_id and b.id <> new.id
           and upper(b.time_range) > now())
      then
        new.codigo := v_codigo;
        return new;
      end if;
    end if;
    v_codigo := null;
  end loop;

  raise exception 'no se pudo generar un código libre para el turno' using errcode = 'unique_violation';
end
$$;

-- ordena después de bookings_forzar_tenant_id (orden alfabético): usa new.tenant_id
create trigger bookings_poner_codigo
  before insert or update of codigo, time_range on public.bookings
  for each row execute function public.bookings_poner_codigo();

-- ---------------------------------------------------------------------------
-- enlaces_turno y confirmaciones_turno
-- ---------------------------------------------------------------------------
create table public.enlaces_turno (
  id uuid primary key default gen_random_uuid(),
  -- forzado por trigger desde el turno
  tenant_id uuid not null,
  booking_id uuid not null,
  token_hash text not null check (token_hash ~ '^[0-9a-f]{64}$'),
  created_at timestamptz not null default now(),
  -- a más tardar el inicio del turno (lo exige el trigger)
  vence_at timestamptz not null,
  revocado_at timestamptz null,
  unique (tenant_id, id),
  constraint enlaces_turno_tenant_booking_fkey
    foreign key (tenant_id, booking_id)
    references public.bookings (tenant_id, id)
    on delete cascade
);

create unique index enlaces_turno_token_hash_uidx on public.enlaces_turno (token_hash);
create index enlaces_turno_booking_idx on public.enlaces_turno (tenant_id, booking_id);

create table public.confirmaciones_turno (
  booking_id uuid primary key,
  -- forzado por trigger desde el turno
  tenant_id uuid not null,
  -- lo pone la base
  confirmado_at timestamptz not null default now(),
  constraint confirmaciones_turno_tenant_booking_fkey
    foreign key (tenant_id, booking_id)
    references public.bookings (tenant_id, id)
    on delete cascade
);

create index confirmaciones_turno_tenant_idx on public.confirmaciones_turno (tenant_id, booking_id);

-- El negocio sale del turno. El bloqueo FOR SHARE ordena el alta contra un movimiento, una cancelación o una
-- anonimización simultáneos; la ficha se mira en otra sentencia, ya con el turno tomado.
create function public.enlaces_turno_validar()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  v_tenant_id uuid;
  v_end_customer_id uuid;
  v_status text;
  v_inicio timestamptz;
begin
  select b.tenant_id, b.end_customer_id, b.status, lower(b.time_range)
    into v_tenant_id, v_end_customer_id, v_status, v_inicio
    from public.bookings b
   where b.id = new.booking_id
     for share;

  if v_tenant_id is null then
    raise exception 'turno inexistente' using errcode = 'foreign_key_violation';
  end if;
  new.tenant_id := v_tenant_id;

  if tg_op = 'INSERT' then
    if v_status not in ('pending', 'confirmed') then
      raise exception 'el turno no está vigente' using errcode = 'check_violation';
    end if;
    if exists (select 1 from public.end_customers ec
                where ec.tenant_id = v_tenant_id and ec.id = v_end_customer_id and ec.deleted_at is not null) then
      raise exception 'la ficha está anonimizada' using errcode = 'check_violation';
    end if;
    if new.vence_at <= now() or new.vence_at > v_inicio then
      raise exception 'el enlace vence en el futuro y a más tardar al empezar el turno' using errcode = 'check_violation';
    end if;
  elsif new.vence_at > v_inicio then
    raise exception 'el enlace vence a más tardar al empezar el turno' using errcode = 'check_violation';
  end if;
  return new;
end
$$;

create trigger enlaces_turno_validar
  before insert or update of tenant_id, booking_id, vence_at on public.enlaces_turno
  for each row execute function public.enlaces_turno_validar();

create function public.enlaces_turno_revocacion_unica()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if old.revocado_at is not null and new.revocado_at is distinct from old.revocado_at then
    raise exception 'la revocación de un enlace no se cambia' using errcode = 'check_violation';
  end if;
  return new;
end
$$;

create trigger enlaces_turno_revocacion_unica
  before update of revocado_at on public.enlaces_turno
  for each row execute function public.enlaces_turno_revocacion_unica();

-- Solo se confirma un turno vigente que todavía no empezó y cuya ficha no está anonimizada. Como en los enlaces, la
-- ficha se mira en otra sentencia, ya con el turno tomado.
create function public.confirmaciones_turno_validar()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  v_tenant_id uuid;
  v_end_customer_id uuid;
  v_status text;
  v_inicio timestamptz;
begin
  select b.tenant_id, b.end_customer_id, b.status, lower(b.time_range)
    into v_tenant_id, v_end_customer_id, v_status, v_inicio
    from public.bookings b
   where b.id = new.booking_id
     for share;

  if v_tenant_id is null then
    raise exception 'turno inexistente' using errcode = 'foreign_key_violation';
  end if;
  if v_status not in ('pending', 'confirmed') or v_inicio <= now() then
    raise exception 'el turno ya no se puede confirmar' using errcode = 'check_violation';
  end if;
  if exists (select 1 from public.end_customers ec
              where ec.tenant_id = v_tenant_id and ec.id = v_end_customer_id and ec.deleted_at is not null) then
    raise exception 'la ficha está anonimizada' using errcode = 'check_violation';
  end if;
  new.tenant_id := v_tenant_id;
  new.confirmado_at := now();
  return new;
end
$$;

create trigger confirmaciones_turno_validar
  before insert or update on public.confirmaciones_turno
  for each row execute function public.confirmaciones_turno_validar();

-- SECURITY DEFINER: quien mueve o cancela un turno (web, panel, bot, jobs) no necesita permisos sobre los enlaces.
-- Fija el negocio del turno mientras escribe (FORCE RLS aplica al dueño) y deja el contexto como estaba.
create function public.bookings_cuidar_enlaces()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
begin
  perform set_config('app.current_tenant_id', new.tenant_id::text, true);
  if lower(new.time_range) is distinct from lower(old.time_range) then
    delete from public.confirmaciones_turno c
     where c.tenant_id = new.tenant_id and c.booking_id = new.id;
    -- el enlace que vencía al empezar el turno sigue al turno; los demás solo se acortan
    update public.enlaces_turno e
       set vence_at = case when e.vence_at = lower(old.time_range) then lower(new.time_range)
                           else least(e.vence_at, lower(new.time_range)) end
     where e.tenant_id = new.tenant_id and e.booking_id = new.id;
  end if;
  if (new.status = 'cancelled' and old.status <> 'cancelled')
     or new.end_customer_id is distinct from old.end_customer_id then
    update public.enlaces_turno e set revocado_at = now()
     where e.tenant_id = new.tenant_id and e.booking_id = new.id and e.revocado_at is null;
  end if;
  perform set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  return null;
end
$$;

create trigger bookings_cuidar_enlaces
  after update of time_range, status, end_customer_id on public.bookings
  for each row
  when (lower(old.time_range) is distinct from lower(new.time_range)
        or old.status is distinct from new.status
        or old.end_customer_id is distinct from new.end_customer_id)
  execute function public.bookings_cuidar_enlaces();

-- Anonimizar: mismo mecanismo que la lista de espera. Los turnos que no empezaron se bloquean antes de borrar (ficha,
-- turno, enlace), así un alta simultánea espera y encuentra la ficha anonimizada.
create function public.borrar_enlaces_de_ficha_anonimizada()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
begin
  perform set_config('app.current_tenant_id', new.tenant_id::text, true);
  perform 1 from public.bookings b
    where b.tenant_id = new.tenant_id and b.end_customer_id = new.id and lower(b.time_range) > now()
    order by b.id
      for no key update;
  delete from public.enlaces_turno e
   using public.bookings b
   where b.tenant_id = new.tenant_id and b.end_customer_id = new.id
     and e.tenant_id = new.tenant_id and e.booking_id = b.id;
  delete from public.confirmaciones_turno c
   using public.bookings b
   where b.tenant_id = new.tenant_id and b.end_customer_id = new.id
     and c.tenant_id = new.tenant_id and c.booking_id = b.id;
  perform set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  return null;
end
$$;

create trigger enlaces_turno_borrar_al_anonimizar
  after update of deleted_at on public.end_customers
  for each row
  when (new.deleted_at is not null)
  execute function public.borrar_enlaces_de_ficha_anonimizada();

revoke all on function public.bookings_poner_codigo() from public, anon, authenticated, service_role;
revoke all on function public.enlaces_turno_validar() from public, anon, authenticated, service_role;
revoke all on function public.enlaces_turno_revocacion_unica() from public, anon, authenticated, service_role;
revoke all on function public.confirmaciones_turno_validar() from public, anon, authenticated, service_role;
revoke all on function public.bookings_cuidar_enlaces() from public, anon, authenticated, service_role;
revoke all on function public.borrar_enlaces_de_ficha_anonimizada() from public, anon, authenticated, service_role;

-- ---------------------------------------------------------------------------
-- RLS: aislamiento por negocio, y la puerta del dueño para la poda global (docs/force-rls.md)
-- ---------------------------------------------------------------------------
alter table public.enlaces_turno enable row level security;
alter table public.enlaces_turno force row level security;
alter table public.confirmaciones_turno enable row level security;
alter table public.confirmaciones_turno force row level security;

create policy tenant_isolation on public.enlaces_turno
  using (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid);
create policy tenant_isolation on public.confirmaciones_turno
  using (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid);

create policy dueno_cruza_negocios on public.enlaces_turno
  using (
    pg_has_role(current_user, (select c.relowner from pg_class c where c.oid = 'public.enlaces_turno'::regclass), 'USAGE')
    and current_setting('application_name', true) = any ('{cruza_negocios:purga}'::text[])
  )
  with check (
    pg_has_role(current_user, (select c.relowner from pg_class c where c.oid = 'public.enlaces_turno'::regclass), 'USAGE')
    and current_setting('application_name', true) = any ('{cruza_negocios:purga}'::text[])
  );

create policy dueno_cruza_negocios on public.confirmaciones_turno
  using (
    pg_has_role(current_user,
                (select c.relowner from pg_class c where c.oid = 'public.confirmaciones_turno'::regclass), 'USAGE')
    and current_setting('application_name', true) = any ('{cruza_negocios:purga}'::text[])
  )
  with check (
    pg_has_role(current_user,
                (select c.relowner from pg_class c where c.oid = 'public.confirmaciones_turno'::regclass), 'USAGE')
    and current_setting('application_name', true) = any ('{cruza_negocios:purga}'::text[])
  );

-- ---------------------------------------------------------------------------
-- Grants. bot_service, enviador, scheduler_job, purge_job y los roles de plataforma no tienen ninguno.
-- ---------------------------------------------------------------------------
revoke all on public.enlaces_turno, public.confirmaciones_turno from public, anon, authenticated, service_role;

-- web de reservas: leer un enlace y registrar la confirmación
grant select on public.enlaces_turno to web_reservas;
grant select on public.confirmaciones_turno to web_reservas;
grant insert (tenant_id, booking_id) on public.confirmaciones_turno to web_reservas;

-- panel: crear y revocar enlaces (sin leer el hash del token) y ver las confirmaciones
grant select (id, tenant_id, booking_id, created_at, vence_at, revocado_at) on public.enlaces_turno to dashboard_service;
grant insert (tenant_id, booking_id, token_hash, vence_at) on public.enlaces_turno to dashboard_service;
grant update (revocado_at) on public.enlaces_turno to dashboard_service;
grant select on public.confirmaciones_turno to dashboard_service;

-- ---------------------------------------------------------------------------
-- Poda: 30 días después de la fecha del turno (la llama el job de vencimiento)
-- ---------------------------------------------------------------------------
-- Lotes de 1000 con FOR UPDATE SKIP LOCKED y hasta 100 lotes por tabla y corrida, como la poda de la lista de espera.
-- El día se cuenta en la zona horaria de los negocios.
create function public.podar_enlaces_turno_vencidos()
returns table (enlaces integer, confirmaciones integer)
language plpgsql
security definer
set search_path = ''
set application_name = 'cruza_negocios:purga'
as $$
declare
  c_zona constant text := 'America/Argentina/Buenos_Aires';
  v_lote constant integer := 1000;
  v_max_lotes constant integer := 100;
  -- se borra lo de turnos anteriores a este instante
  v_corte timestamptz := ((now() at time zone c_zona)::date - 30)::timestamp at time zone c_zona;
  v_borradas integer;
  v_lotes integer;
  v_enlaces integer := 0;
  v_confirmaciones integer := 0;
begin
  v_lotes := 0;
  loop
    delete from public.enlaces_turno e
     using (select x.id from public.enlaces_turno x
              join public.bookings b on b.tenant_id = x.tenant_id and b.id = x.booking_id
             where lower(b.time_range) < v_corte
             limit v_lote
               for update of x skip locked) l
     where e.id = l.id;
    get diagnostics v_borradas = row_count;
    v_enlaces := v_enlaces + v_borradas;
    v_lotes := v_lotes + 1;
    exit when v_borradas < v_lote or v_lotes >= v_max_lotes;
  end loop;

  v_lotes := 0;
  loop
    delete from public.confirmaciones_turno c
     using (select x.booking_id from public.confirmaciones_turno x
              join public.bookings b on b.tenant_id = x.tenant_id and b.id = x.booking_id
             where lower(b.time_range) < v_corte
             limit v_lote
               for update of x skip locked) l
     where c.booking_id = l.booking_id;
    get diagnostics v_borradas = row_count;
    v_confirmaciones := v_confirmaciones + v_borradas;
    v_lotes := v_lotes + 1;
    exit when v_borradas < v_lote or v_lotes >= v_max_lotes;
  end loop;

  return query select v_enlaces, v_confirmaciones;
end
$$;

revoke all on function public.podar_enlaces_turno_vencidos() from public, anon, authenticated, service_role;
grant execute on function public.podar_enlaces_turno_vencidos() to scheduler_job;
