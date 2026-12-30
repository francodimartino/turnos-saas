-- Lista de espera y aviso de hueco con enlace.
--
-- Qué guarda:
--   * `lista_espera`: el pedido de una persona para un día (ficha, servicio, profesional o cualquiera, día y franja).
--   * `avisos_hueco`: el ofrecimiento de un hueco a un pedido (profesional, rango, vencimiento, revocación y uso). Del
--     token del enlace solo se guarda el hash (SHA-256 o HMAC-SHA-256 en hexadecimal) y es único en toda la base: el
--     enlace se busca por él antes de saber de qué negocio es.
-- Cada fila es de un negocio: `tenant_id` lo fija la base desde el padre, las FKs son compuestas y la RLS va con FORCE.
--
-- Franja: la persona elige `manana`, `tarde` o `cualquiera`. La base guarda además las horas locales
-- [hora_desde, hora_hasta) y las calcula `lista_espera_fijar_franja`, el único lugar donde está el corte entre la
-- mañana y la tarde (las 12:00, el mismo de la pantalla de horarios). Quien busca pedidos compatibles usa las horas.
--
-- Datos personales: anonimizar una ficha borra sus pedidos y, con ellos, los avisos y sus enlaces (disparador sobre
-- `end_customers`, que cubre el panel, la web, el bot, la purga de un negocio y la reaplicación de borrados tras
-- restaurar una copia); unir fichas pasa los pedidos a la que queda; `podar_lista_espera_vencida`, que llama el job de
-- vencimiento, borra los pedidos y avisos 30 días después de la fecha pedida u ofrecida.
--
-- Migración no destructiva: tablas, funciones y disparadores nuevos, y `unir_end_customers_core` redefinida con un
-- bloque más. No borra ni cambia datos.
--
-- Volver atrás: drop table public.avisos_hueco, public.lista_espera; drop de las funciones nuevas; recrear
-- `unir_end_customers_core` con el cuerpo de 20260103004640.

-- ---------------------------------------------------------------------------
-- lista_espera
-- ---------------------------------------------------------------------------
create table public.lista_espera (
  id uuid primary key default gen_random_uuid(),
  -- forzado por trigger desde la ficha
  tenant_id uuid not null,
  end_customer_id uuid not null,
  service_id uuid not null,
  -- null = cualquiera
  professional_id uuid null,
  -- día pedido, en la zona horaria del negocio
  dia date not null,
  franja text not null check (franja in ('manana', 'tarde', 'cualquiera')),
  -- las calcula el trigger desde `franja`; nunca las manda quien pide
  hora_desde time not null,
  hora_hasta time not null,
  estado text not null default 'activo' check (estado in ('activo', 'cumplido', 'cancelado')),
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  check (hora_hasta > hora_desde),
  constraint lista_espera_tenant_end_customer_fkey
    foreign key (tenant_id, end_customer_id)
    references public.end_customers (tenant_id, id)
    on delete cascade,
  -- borrar un servicio o un profesional se lleva sus pedidos: sin ellos no hay qué ofrecer
  constraint lista_espera_tenant_service_fkey
    foreign key (tenant_id, service_id)
    references public.services (tenant_id, id)
    on delete cascade,
  constraint lista_espera_tenant_professional_fkey
    foreign key (tenant_id, professional_id)
    references public.professionals (tenant_id, id)
    on delete cascade
);

-- un pedido repetido no se duplica (mientras esté activo)
create unique index lista_espera_activo_uidx
  on public.lista_espera (tenant_id, end_customer_id, service_id, professional_id, dia, franja)
  nulls not distinct
  where estado = 'activo';
create index lista_espera_end_customer_idx on public.lista_espera (tenant_id, end_customer_id);
create index lista_espera_dia_activo_idx on public.lista_espera (tenant_id, dia) where estado = 'activo';
create index lista_espera_service_idx on public.lista_espera (tenant_id, service_id);
create index lista_espera_professional_idx on public.lista_espera (tenant_id, professional_id);
-- la poda recorre por fecha, en todos los negocios
create index lista_espera_dia_idx on public.lista_espera (dia);

-- ---------------------------------------------------------------------------
-- avisos_hueco
-- ---------------------------------------------------------------------------
create table public.avisos_hueco (
  id uuid primary key default gen_random_uuid(),
  -- forzado por trigger desde el pedido
  tenant_id uuid not null,
  lista_espera_id uuid not null,
  professional_id uuid not null,
  -- el hueco ofrecido
  time_range tstzrange not null,
  token_hash text not null check (token_hash ~ '^[0-9a-f]{64}$'),
  created_at timestamptz not null default now(),
  vence_at timestamptz not null,
  revocado_at timestamptz null,
  usado_at timestamptz null,
  unique (tenant_id, id),
  check (not isempty(time_range) and not lower_inf(time_range) and not upper_inf(time_range)),
  -- el enlace no sobrevive al inicio del hueco
  check (vence_at > created_at and vence_at <= lower(time_range)),
  constraint avisos_hueco_tenant_lista_espera_fkey
    foreign key (tenant_id, lista_espera_id)
    references public.lista_espera (tenant_id, id)
    on delete cascade,
  constraint avisos_hueco_tenant_professional_fkey
    foreign key (tenant_id, professional_id)
    references public.professionals (tenant_id, id)
    on delete cascade
);

create unique index avisos_hueco_token_hash_uidx on public.avisos_hueco (token_hash);
create index avisos_hueco_lista_espera_idx on public.avisos_hueco (tenant_id, lista_espera_id);
create index avisos_hueco_professional_idx on public.avisos_hueco (tenant_id, professional_id);
create index avisos_hueco_inicio_idx on public.avisos_hueco ((lower(time_range)));

-- ---------------------------------------------------------------------------
-- Disparadores
-- ---------------------------------------------------------------------------
-- El negocio sale de la ficha. El bloqueo FOR SHARE ordena el alta contra una anonimización simultánea: o la
-- anonimización espera y borra el pedido, o el alta espera y lo rechaza.
create function public.lista_espera_forzar_tenant_id()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  v_tenant_id uuid;
  v_deleted_at timestamptz;
begin
  select ec.tenant_id, ec.deleted_at into v_tenant_id, v_deleted_at
    from public.end_customers ec
   where ec.id = new.end_customer_id
     for share;

  if v_tenant_id is null then
    raise exception 'ficha inexistente' using errcode = 'foreign_key_violation';
  end if;
  if v_deleted_at is not null then
    raise exception 'la ficha está anonimizada' using errcode = 'check_violation';
  end if;
  new.tenant_id := v_tenant_id;
  return new;
end
$$;

create trigger lista_espera_forzar_tenant_id
  before insert or update of tenant_id, end_customer_id on public.lista_espera
  for each row execute function public.lista_espera_forzar_tenant_id();

-- El único lugar donde está el corte entre la mañana y la tarde.
create function public.lista_espera_fijar_franja()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  c_corte constant time := '12:00';
  c_fin constant time := '23:59:59';
begin
  new.hora_desde := case when new.franja = 'tarde' then c_corte else time '00:00' end;
  new.hora_hasta := case when new.franja = 'manana' then c_corte else c_fin end;
  return new;
end
$$;

create trigger lista_espera_fijar_franja
  before insert or update of franja, hora_desde, hora_hasta on public.lista_espera
  for each row execute function public.lista_espera_fijar_franja();

-- Un pedido cumplido o cancelado no vuelve a otro estado, y solo pasa a cumplido si uno de sus avisos ya se usó.
create function public.lista_espera_estado_final()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if old.estado <> 'activo' and new.estado is distinct from old.estado then
    raise exception 'el pedido ya está cerrado' using errcode = 'check_violation';
  end if;
  if old.estado = 'activo' and new.estado = 'cumplido' and not exists (
    select 1 from public.avisos_hueco a
     where a.tenant_id = old.tenant_id and a.lista_espera_id = old.id and a.usado_at is not null
  ) then
    raise exception 'el pedido no tiene un aviso usado' using errcode = 'check_violation';
  end if;
  return new;
end
$$;

create trigger lista_espera_estado_final
  before update of estado on public.lista_espera
  for each row execute function public.lista_espera_estado_final();

-- El negocio sale del pedido; solo se avisa a un pedido activo.
create function public.avisos_hueco_forzar_tenant_id()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  v_tenant_id uuid;
  v_estado text;
begin
  select l.tenant_id, l.estado into v_tenant_id, v_estado
    from public.lista_espera l
   where l.id = new.lista_espera_id
     for share;

  if v_tenant_id is null then
    raise exception 'pedido inexistente' using errcode = 'foreign_key_violation';
  end if;
  if tg_op = 'INSERT' and v_estado <> 'activo' then
    raise exception 'el pedido no está activo' using errcode = 'check_violation';
  end if;
  new.tenant_id := v_tenant_id;
  return new;
end
$$;

create trigger avisos_hueco_forzar_tenant_id
  before insert or update of tenant_id, lista_espera_id on public.avisos_hueco
  for each row execute function public.avisos_hueco_forzar_tenant_id();

-- Revocar y usar se escriben una sola vez. Un aviso se usa solo si está vigente y su pedido sigue activo: quien
-- confirma marca primero el aviso y después el pedido como cumplido, en la misma transacción (el bloqueo del pedido
-- hace que dos avisos del mismo pedido no se usen a la vez).
-- Orden de bloqueo: primero los avisos y después el pedido. Anonimizar y unir lo respetan.
create function public.avisos_hueco_validar_cambio()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  v_estado text;
begin
  if (old.usado_at is not null and new.usado_at is distinct from old.usado_at)
     or (old.revocado_at is not null and new.revocado_at is distinct from old.revocado_at) then
    raise exception 'el uso y la revocación de un aviso no se cambian' using errcode = 'check_violation';
  end if;
  if old.usado_at is null and new.usado_at is not null then
    select l.estado into v_estado
      from public.lista_espera l
     where l.tenant_id = old.tenant_id and l.id = old.lista_espera_id
       for update;
    if new.revocado_at is not null or old.vence_at <= now() or v_estado is distinct from 'activo' then
      raise exception 'el aviso ya no está vigente' using errcode = 'check_violation';
    end if;
  end if;
  return new;
end
$$;

create trigger avisos_hueco_validar_cambio
  before update of usado_at, revocado_at on public.avisos_hueco
  for each row execute function public.avisos_hueco_validar_cambio();

revoke all on function public.lista_espera_forzar_tenant_id() from public, anon, authenticated, service_role;
revoke all on function public.lista_espera_fijar_franja() from public, anon, authenticated, service_role;
revoke all on function public.lista_espera_estado_final() from public, anon, authenticated, service_role;
revoke all on function public.avisos_hueco_forzar_tenant_id() from public, anon, authenticated, service_role;
revoke all on function public.avisos_hueco_validar_cambio() from public, anon, authenticated, service_role;

-- ---------------------------------------------------------------------------
-- RLS: aislamiento por negocio, y la puerta del dueño para la poda global (docs/force-rls.md)
-- ---------------------------------------------------------------------------
alter table public.lista_espera enable row level security;
alter table public.lista_espera force row level security;
alter table public.avisos_hueco enable row level security;
alter table public.avisos_hueco force row level security;

create policy tenant_isolation on public.lista_espera
  using (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid);
create policy tenant_isolation on public.avisos_hueco
  using (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid);

create policy dueno_cruza_negocios on public.lista_espera
  using (
    pg_has_role(current_user, (select c.relowner from pg_class c where c.oid = 'public.lista_espera'::regclass), 'USAGE')
    and current_setting('application_name', true) = any ('{cruza_negocios:purga}'::text[])
  )
  with check (
    pg_has_role(current_user, (select c.relowner from pg_class c where c.oid = 'public.lista_espera'::regclass), 'USAGE')
    and current_setting('application_name', true) = any ('{cruza_negocios:purga}'::text[])
  );

create policy dueno_cruza_negocios on public.avisos_hueco
  using (
    pg_has_role(current_user, (select c.relowner from pg_class c where c.oid = 'public.avisos_hueco'::regclass), 'USAGE')
    and current_setting('application_name', true) = any ('{cruza_negocios:purga}'::text[])
  )
  with check (
    pg_has_role(current_user, (select c.relowner from pg_class c where c.oid = 'public.avisos_hueco'::regclass), 'USAGE')
    and current_setting('application_name', true) = any ('{cruza_negocios:purga}'::text[])
  );

-- ---------------------------------------------------------------------------
-- Grants. bot_service, enviador, scheduler_job, purge_job y los roles de plataforma no tienen ninguno.
-- ---------------------------------------------------------------------------
revoke all on public.lista_espera, public.avisos_hueco from public, anon, authenticated, service_role;

-- web de reservas: anotarse, ver y cerrar pedidos propios; leer un aviso y marcarlo usado
grant select on public.lista_espera to web_reservas;
grant insert (tenant_id, end_customer_id, service_id, professional_id, dia, franja)
  on public.lista_espera to web_reservas;
grant update (estado) on public.lista_espera to web_reservas;
grant select on public.avisos_hueco to web_reservas;
grant update (usado_at) on public.avisos_hueco to web_reservas;

-- panel: ver y dar de baja pedidos; crear y revocar avisos (sin leer el hash del token)
grant select on public.lista_espera to dashboard_service;
grant update (estado) on public.lista_espera to dashboard_service;
grant select (id, tenant_id, lista_espera_id, professional_id, time_range, created_at, vence_at, revocado_at, usado_at)
  on public.avisos_hueco to dashboard_service;
grant insert (tenant_id, lista_espera_id, professional_id, time_range, token_hash, vence_at)
  on public.avisos_hueco to dashboard_service;
grant update (revocado_at) on public.avisos_hueco to dashboard_service;

-- ---------------------------------------------------------------------------
-- Anonimización: los pedidos, avisos y enlaces de la ficha se borran
-- ---------------------------------------------------------------------------
-- Disparador y no una redefinición de anonymize_end_customer_core: cubre cualquier camino que anonimice. Se dispara en
-- cada actualización de `deleted_at` que la deja con valor (la reaplicación de un borrado tras restaurar una copia
-- vuelve a borrar). Fija el negocio de la ficha mientras borra (FORCE RLS aplica al dueño) y deja el contexto como
-- estaba. Quien anonimiza no necesita ningún grant sobre las tablas.
create function public.borrar_lista_espera_de_ficha_anonimizada()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
begin
  perform set_config('app.current_tenant_id', new.tenant_id::text, true);
  -- mismo orden que quien confirma (primero los avisos, después el pedido): sin esto se traban entre sí
  perform 1 from public.avisos_hueco a
    where a.tenant_id = new.tenant_id
      and a.lista_espera_id in (select l.id from public.lista_espera l
                                 where l.tenant_id = new.tenant_id and l.end_customer_id = new.id)
    order by a.id
      for update;
  delete from public.lista_espera l
   where l.tenant_id = new.tenant_id and l.end_customer_id = new.id;
  perform set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  return null;
end
$$;

revoke all on function public.borrar_lista_espera_de_ficha_anonimizada()
  from public, anon, authenticated, service_role;

create trigger lista_espera_borrar_al_anonimizar
  after update of deleted_at on public.end_customers
  for each row
  when (new.deleted_at is not null)
  execute function public.borrar_lista_espera_de_ficha_anonimizada();

-- ---------------------------------------------------------------------------
-- Poda: 30 días después de la fecha pedida u ofrecida (la llama el job de vencimiento)
-- ---------------------------------------------------------------------------
-- Lotes de 1000 con FOR UPDATE SKIP LOCKED y hasta 100 lotes por tabla y corrida, como la poda de la web. El día se
-- cuenta en la zona horaria de los negocios. `avisos` cuenta los avisos vencidos que se borran por su propia fecha; los
-- que cuelgan de un pedido borrado se van con él.
create function public.podar_lista_espera_vencida()
returns table (pedidos integer, avisos integer)
language plpgsql
security definer
set search_path = ''
set application_name = 'cruza_negocios:purga'
as $$
declare
  c_zona constant text := 'America/Argentina/Buenos_Aires';
  v_lote constant integer := 1000;
  v_max_lotes constant integer := 100;
  -- se borra lo anterior a este día
  v_corte date := (now() at time zone c_zona)::date - 30;
  v_corte_instante timestamptz := v_corte::timestamp at time zone c_zona;
  v_borradas integer;
  v_lotes integer;
  v_pedidos integer := 0;
  v_avisos integer := 0;
begin
  v_lotes := 0;
  loop
    delete from public.avisos_hueco a
     using (select x.id from public.avisos_hueco x
             where lower(x.time_range) < v_corte_instante
             limit v_lote
               for update skip locked) l
     where a.id = l.id;
    get diagnostics v_borradas = row_count;
    v_avisos := v_avisos + v_borradas;
    v_lotes := v_lotes + 1;
    exit when v_borradas < v_lote or v_lotes >= v_max_lotes;
  end loop;

  v_lotes := 0;
  loop
    delete from public.lista_espera p
     using (select x.id from public.lista_espera x
             where x.dia < v_corte
             limit v_lote
               for update skip locked) l
     where p.id = l.id;
    get diagnostics v_borradas = row_count;
    v_pedidos := v_pedidos + v_borradas;
    v_lotes := v_lotes + 1;
    exit when v_borradas < v_lote or v_lotes >= v_max_lotes;
  end loop;

  return query select v_pedidos, v_avisos;
end
$$;

revoke all on function public.podar_lista_espera_vencida() from public, anon, authenticated, service_role;
grant execute on function public.podar_lista_espera_vencida() to scheduler_job;

-- ---------------------------------------------------------------------------
-- Unir fichas: los pedidos pasan a la ficha que queda
-- ---------------------------------------------------------------------------
-- Si las dos fichas tienen el mismo pedido activo, queda el de la principal y los avisos del otro pasan a él, así un
-- enlace ya enviado sigue valiendo. Todo lo demás es idéntico a la versión de 20260103004640; misma firma y mismos
-- grants (create or replace los conserva).

create or replace function public.unir_end_customers_core(
  p_principal uuid, p_absorbida uuid, p_actor_type text, p_actor_id uuid
)
returns jsonb
language plpgsql
set search_path = ''
as $$
declare
  v_tenant uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_p public.end_customers%rowtype;
  v_a public.end_customers%rowtype;
  v_turnos integer;
  v_packs integer;
  v_canales integer;
  v_avisos integer;
  v_registros integer;
  v_email_descartado boolean;
  v_email_final text;
  v_telefono_descartado boolean;
begin
  if p_actor_type is null then
    raise exception 'actor no autorizado para unir fichas' using errcode = 'insufficient_privilege';
  end if;
  -- NULL no dispararía un IF sobre una comparación: se exige el contexto de tenant de forma explícita
  if v_tenant is null then
    raise exception 'tenant mismatch: contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;
  if p_principal is null or p_absorbida is null then
    raise exception 'ficha inexistente' using errcode = 'UF001';
  end if;
  if p_principal = p_absorbida then
    raise exception 'no se puede unir una ficha consigo misma' using errcode = 'UF004';
  end if;

  -- Las dos filas se bloquean siempre en el mismo orden (por id): dos uniones cruzadas a la vez no se traban
  -- entre sí; la segunda espera y, al obtener el lock, encuentra una ficha ya anonimizada.
  perform 1
    from public.end_customers ec
   where ec.tenant_id = v_tenant and ec.id in (p_principal, p_absorbida)
   order by ec.id
     for update;

  select * into v_p from public.end_customers ec where ec.tenant_id = v_tenant and ec.id = p_principal;
  if not found then
    raise exception 'ficha inexistente' using errcode = 'UF001';
  end if;
  select * into v_a from public.end_customers ec where ec.tenant_id = v_tenant and ec.id = p_absorbida;
  if not found then
    raise exception 'ficha inexistente' using errcode = 'UF001';
  end if;
  if v_p.deleted_at is not null or v_a.deleted_at is not null then
    raise exception 'una de las fichas ya está anonimizada' using errcode = 'UF002';
  end if;

  -- Mismo tipo de canal con identificadores distintos y verificados en las dos fichas (dos cuentas de Telegram, dos
  -- emails): no se decide solo cuál es el de la persona; se rechaza para que lo resuelva el negocio. Un canal sin
  -- verificar (declarado, sin comprobar) no es de nadie todavía y no impide la unión.
  if exists (
    select 1
      from public.canales_cliente p
      join public.canales_cliente a
        on a.tenant_id = p.tenant_id and a.canal = p.canal and a.identificador <> p.identificador
     where p.tenant_id = v_tenant and p.end_customer_id = p_principal and a.end_customer_id = p_absorbida
       and p.verificado_at is not null and a.verificado_at is not null
  ) then
    raise exception 'las fichas tienen el mismo canal con identificadores distintos' using errcode = 'UF003';
  end if;

  update public.canales_cliente cc set end_customer_id = p_principal
   where cc.tenant_id = v_tenant and cc.end_customer_id = p_absorbida;
  get diagnostics v_canales = row_count;

  update public.bookings b set end_customer_id = p_principal
   where b.tenant_id = v_tenant and b.end_customer_id = p_absorbida;
  get diagnostics v_turnos = row_count;

  update public.booking_packs bp set end_customer_id = p_principal
   where bp.tenant_id = v_tenant and bp.end_customer_id = p_absorbida;
  get diagnostics v_packs = row_count;

  update public.notification_outbox o set end_customer_id = p_principal
   where o.tenant_id = v_tenant and o.end_customer_id = p_absorbida;
  get diagnostics v_avisos = row_count;

  update public.notifications_log nl set end_customer_id = p_principal
   where nl.tenant_id = v_tenant and nl.end_customer_id = p_absorbida;
  get diagnostics v_registros = row_count;

  -- Una sola dirección de email por ficha. Si la principal (ya con los canales de la absorbida) tiene un canal de email
  -- verificado, ese es el email de la ficha: la columna se alinea a él, así los avisos y el login por código apuntan
  -- a la misma dirección. Sin canal verificado, la principal conserva el suyo y, si le falta, toma el de la absorbida.
  -- Los emails de las fichas que no quedan se registran como descartados en la constancia.
  select cc.identificador into v_email_final
    from public.canales_cliente cc
   where cc.tenant_id = v_tenant and cc.end_customer_id = p_principal and cc.canal = 'email'
     and cc.verificado_at is not null
   order by (cc.identificador = lower(coalesce(v_p.email, ''))) desc, cc.created_at, cc.id
   limit 1;
  v_email_final := coalesce(v_email_final, v_p.email, v_a.email);
  v_email_descartado := coalesce(
    (v_p.email is not null and lower(v_p.email) <> lower(v_email_final))
    or (v_a.email is not null and lower(v_a.email) <> lower(v_email_final)), false);
  v_telefono_descartado := coalesce(v_p.phone <> v_a.phone, false);

  -- El email de la absorbida se libera primero: la unicidad por tenant (sin distinguir mayúsculas) incluye a las dos
  -- filas. Si el email verificado ya es la columna de una tercera ficha (o lo toma otra a la vez), es un conflicto de
  -- dominio y no un error de base.
  update public.end_customers ec set email = null where ec.tenant_id = v_tenant and ec.id = p_absorbida;
  begin
    update public.end_customers ec
       set email = v_email_final,
           phone = coalesce(ec.phone, v_a.phone),
           name = coalesce(ec.name, v_a.name),
           extra_data = v_a.extra_data || ec.extra_data,
           -- La aceptación de la política se traspasa entera o no se traspasa: la de la absorbida solo si la principal
           -- no tiene ninguna, y siempre versión y fecha de la misma ficha.
           politica_version = case when ec.politica_aceptada_at is null and v_a.politica_aceptada_at is not null
                                   then v_a.politica_version else ec.politica_version end,
           politica_aceptada_at = case when ec.politica_aceptada_at is null and v_a.politica_aceptada_at is not null
                                       then v_a.politica_aceptada_at else ec.politica_aceptada_at end
     where ec.tenant_id = v_tenant and ec.id = p_principal;
  exception when unique_violation then
    raise exception 'el email de la ficha ya lo tiene otra ficha' using errcode = 'UF003';
  end;

  -- Un email declarado sin verificar que no es el de la ficha no queda como canal.
  delete from public.canales_cliente cc
   where cc.tenant_id = v_tenant and cc.end_customer_id = p_principal and cc.canal = 'email'
     and cc.verificado_at is null
     and (v_email_final is null or cc.identificador <> lower(v_email_final));

  -- Los avisos de las dos fichas se bloquean antes que sus pedidos, en el mismo orden que quien confirma.
  perform 1 from public.avisos_hueco a
    where a.tenant_id = v_tenant
      and a.lista_espera_id in (select l.id from public.lista_espera l
                                 where l.tenant_id = v_tenant
                                   and l.end_customer_id in (p_principal, p_absorbida))
    order by a.id
      for update;

  -- Lista de espera. Primero los avisos de los pedidos repetidos pasan al de la principal y esos repetidos se borran;
  -- después se mueve el resto. Va antes de anonimizar la absorbida, que borraría sus pedidos.
  update public.avisos_hueco a set lista_espera_id = p.id
    from public.lista_espera d
    join public.lista_espera p
      on p.tenant_id = d.tenant_id and p.end_customer_id = p_principal and p.estado = 'activo'
     and p.service_id = d.service_id and p.professional_id is not distinct from d.professional_id
     and p.dia = d.dia and p.franja = d.franja
   where d.tenant_id = v_tenant and d.end_customer_id = p_absorbida and d.estado = 'activo'
     and a.tenant_id = v_tenant and a.lista_espera_id = d.id;

  delete from public.lista_espera d
   using public.lista_espera p
   where d.tenant_id = v_tenant and d.end_customer_id = p_absorbida and d.estado = 'activo'
     and p.tenant_id = v_tenant and p.end_customer_id = p_principal and p.estado = 'activo'
     and p.service_id = d.service_id and p.professional_id is not distinct from d.professional_id
     and p.dia = d.dia and p.franja = d.franja;

  update public.lista_espera l set end_customer_id = p_principal
   where l.tenant_id = v_tenant and l.end_customer_id = p_absorbida;

  -- Con los turnos, packs, canales, avisos y la aceptación de la política ya movidos a la principal, anonimizar la
  -- absorbida borra sus datos personales y los códigos y sesiones de la web ligados a ella (codigos_web y sesiones_web);
  -- no cancela turnos ni borra nada de lo que ya pasó a la principal.
  perform public.anonymize_end_customer_core(p_absorbida, p_actor_type, p_actor_id);

  -- Constancia sin datos personales: ids, conteos y qué datos de la absorbida no se conservaron.
  perform public.audit_log_append(
    v_tenant, p_actor_type, p_actor_id, 'customers_merged', 'end_customers', p_principal,
    jsonb_build_object(
      'absorbida_id', p_absorbida,
      'turnos', v_turnos, 'packs', v_packs, 'canales', v_canales,
      'avisos', v_avisos, 'registros_envio', v_registros,
      'email_descartado', v_email_descartado, 'telefono_descartado', v_telefono_descartado));

  return jsonb_build_object(
    'turnos', v_turnos, 'packs', v_packs, 'canales', v_canales, 'avisos', v_avisos, 'registros_envio', v_registros);
end
$$;
