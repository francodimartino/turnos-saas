-- Notas internas del negocio en la ficha del cliente y registro de los envíos de WhatsApp hechos a mano.
--
-- Qué guarda:
--   * `end_customers.notas`: lo que el negocio anota sobre la persona (hasta 1000 caracteres). Es interno: el cliente no
--     lo ve en la web. Lo leen y escriben el panel y, solo para leer, el soporte de plataforma. Dura lo que la ficha.
--   * `envios_manuales`: que alguien del negocio confirmó que mandó un mensaje (a qué ficha, de qué tipo, sobre qué
--     turno o aviso de hueco, quién y cuándo). No guarda el texto ni el teléfono. Se conserva 12 meses.
--
-- `bot_service` pasa del SELECT de tabla sobre `end_customers` a un SELECT por columnas, sin `notas`. Una columna que se
-- agregue después no la lee hasta que se le dé el permiso.
--
-- Datos personales: anonimizar una ficha borra sus notas y sus envíos (disparadores sobre `end_customers`, que cubren el
-- panel, la web, el bot, la purga de un negocio y la reaplicación de borrados tras restaurar una copia) y no admite
-- escribirlos después; unir fichas junta las notas y pasa los envíos; `podar_envios_manuales_vencidos`, que llama el job
-- de vencimiento, borra los envíos a los 12 meses.
--
-- Orden de bloqueo: ficha, turno y después lo demás.
--
-- Migración no destructiva: una columna nueva sin valor, una tabla, funciones y disparadores nuevos, un recorte de
-- permisos de lectura y `unir_end_customers_core` redefinida con un bloque más. No borra ni cambia datos.
--
-- Volver atrás: `grant select on public.end_customers to bot_service`; recrear `unir_end_customers_core` con el cuerpo
-- de 20260103005500; drop table public.envios_manuales; drop de los disparadores y funciones nuevos; alter table
-- public.end_customers drop column notas.

-- ---------------------------------------------------------------------------
-- end_customers.notas
-- ---------------------------------------------------------------------------
alter table public.end_customers
  add column notas text null,
  add constraint end_customers_notas_largo check (length(notas) <= 1000);

comment on column public.end_customers.notas is
  'Notas internas del negocio sobre la persona. El cliente no las ve. Se borran al anonimizar la ficha.';

-- La anonimización las borra sin depender de su cuerpo, y una ficha anonimizada no las vuelve a recibir. Es un
-- disparador BEFORE: corre con la fila ya bloqueada y sobre su última versión, así una escritura que esperó a una
-- anonimización simultánea la ve.
create function public.end_customers_cuidar_notas()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if new.deleted_at is not null then
    if tg_op = 'UPDATE' and new.notas is not null and new.notas is distinct from old.notas then
      raise exception 'la ficha está anonimizada' using errcode = 'check_violation';
    end if;
    new.notas := null;
  end if;
  return new;
end
$$;

create trigger end_customers_cuidar_notas
  before insert or update of notas, deleted_at on public.end_customers
  for each row execute function public.end_customers_cuidar_notas();

-- ---------------------------------------------------------------------------
-- envios_manuales
-- ---------------------------------------------------------------------------
create table public.envios_manuales (
  id uuid primary key default gen_random_uuid(),
  -- forzado por trigger desde la ficha
  tenant_id uuid not null,
  end_customer_id uuid not null,
  tipo text not null check (tipo in ('recordatorio', 'aviso_hueco', 'cambio', 'recuperacion')),
  booking_id uuid null,
  -- queda en null si la poda de la lista de espera borra el aviso antes de que venza el envío
  aviso_hueco_id uuid null,
  -- los pone la base: la persona del negocio de la sesión y el momento
  confirmado_por uuid not null,
  confirmado_at timestamptz not null default now(),
  constraint envios_manuales_referencia check (
    case tipo
      when 'aviso_hueco' then booking_id is null
      when 'recuperacion' then aviso_hueco_id is null
      else booking_id is not null and aviso_hueco_id is null
    end),
  constraint envios_manuales_tenant_end_customer_fkey
    foreign key (tenant_id, end_customer_id)
    references public.end_customers (tenant_id, id)
    on delete cascade,
  constraint envios_manuales_tenant_booking_fkey
    foreign key (tenant_id, booking_id)
    references public.bookings (tenant_id, id)
    on delete cascade,
  constraint envios_manuales_tenant_aviso_hueco_fkey
    foreign key (tenant_id, aviso_hueco_id)
    references public.avisos_hueco (tenant_id, id)
    on delete set null (aviso_hueco_id),
  constraint envios_manuales_tenant_confirmado_por_fkey
    foreign key (tenant_id, confirmado_por)
    references public.tenant_users (tenant_id, id)
);

create index envios_manuales_ficha_idx on public.envios_manuales (tenant_id, end_customer_id, confirmado_at);
create index envios_manuales_booking_idx on public.envios_manuales (tenant_id, booking_id);
create index envios_manuales_aviso_idx on public.envios_manuales (tenant_id, aviso_hueco_id);
create index envios_manuales_confirmado_por_idx on public.envios_manuales (tenant_id, confirmado_por);
-- el panel mira los envíos del día; la poda recorre por fecha en todos los negocios
create index envios_manuales_tenant_fecha_idx on public.envios_manuales (tenant_id, confirmado_at);
create index envios_manuales_fecha_idx on public.envios_manuales (confirmado_at);

-- El negocio sale de la ficha. Orden de bloqueo: ficha y después el turno. Que la ficha esté anonimizada se mira en una
-- sentencia posterior a la que la toma: ve lo que confirmó quien la tenía antes.
create function public.envios_manuales_validar()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  v_tenant_id uuid;
  v_de_la_ficha uuid;
  v_actor uuid := nullif(current_setting('app.current_actor_id', true), '')::uuid;
begin
  select ec.tenant_id into v_tenant_id
    from public.end_customers ec
   where ec.id = new.end_customer_id
     for share;

  if v_tenant_id is null then
    raise exception 'ficha inexistente' using errcode = 'foreign_key_violation';
  end if;
  if exists (select 1 from public.end_customers ec
              where ec.tenant_id = v_tenant_id and ec.id = new.end_customer_id and ec.deleted_at is not null) then
    raise exception 'la ficha está anonimizada' using errcode = 'check_violation';
  end if;
  new.tenant_id := v_tenant_id;

  if new.booking_id is not null then
    select b.end_customer_id into v_de_la_ficha
      from public.bookings b
     where b.tenant_id = v_tenant_id and b.id = new.booking_id
       for share;
    if v_de_la_ficha is distinct from new.end_customer_id then
      raise exception 'el turno no es de esa ficha' using errcode = 'foreign_key_violation';
    end if;
  end if;

  if new.tipo = 'aviso_hueco' then
    if new.aviso_hueco_id is null then
      raise exception 'falta el aviso de hueco' using errcode = 'check_violation';
    end if;
    select l.end_customer_id into v_de_la_ficha
      from public.avisos_hueco a
      join public.lista_espera l on l.tenant_id = a.tenant_id and l.id = a.lista_espera_id
     where a.tenant_id = v_tenant_id and a.id = new.aviso_hueco_id;
    if v_de_la_ficha is distinct from new.end_customer_id then
      raise exception 'el aviso de hueco no es de esa ficha' using errcode = 'foreign_key_violation';
    end if;
  end if;

  select tu.id into new.confirmado_por
    from public.tenant_users tu
   where tu.tenant_id = v_tenant_id and tu.auth_user_id = v_actor and tu.is_active;
  if new.confirmado_por is null then
    raise exception 'el envío lo confirma una persona activa del negocio' using errcode = 'check_violation';
  end if;
  new.confirmado_at := now();
  return new;
end
$$;

create trigger envios_manuales_validar
  before insert on public.envios_manuales
  for each row execute function public.envios_manuales_validar();

-- SECURITY DEFINER: quien anonimiza no necesita permisos sobre los envíos. Fija el negocio de la ficha mientras borra
-- (FORCE RLS aplica al dueño) y deja el contexto como estaba.
create function public.borrar_envios_de_ficha_anonimizada()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
begin
  perform set_config('app.current_tenant_id', new.tenant_id::text, true);
  delete from public.envios_manuales em
   where em.tenant_id = new.tenant_id and em.end_customer_id = new.id;
  perform set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  return null;
end
$$;

create trigger envios_manuales_borrar_al_anonimizar
  after update of deleted_at on public.end_customers
  for each row
  when (new.deleted_at is not null)
  execute function public.borrar_envios_de_ficha_anonimizada();

revoke all on function public.end_customers_cuidar_notas() from public, anon, authenticated, service_role;
revoke all on function public.envios_manuales_validar() from public, anon, authenticated, service_role;
revoke all on function public.borrar_envios_de_ficha_anonimizada() from public, anon, authenticated, service_role;

-- ---------------------------------------------------------------------------
-- RLS: aislamiento por negocio, y la puerta del dueño para la poda global (docs/force-rls.md)
-- ---------------------------------------------------------------------------
alter table public.envios_manuales enable row level security;
alter table public.envios_manuales force row level security;

create policy tenant_isolation on public.envios_manuales
  using (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid);

create policy dueno_cruza_negocios on public.envios_manuales
  using (
    pg_has_role(current_user, (select c.relowner from pg_class c where c.oid = 'public.envios_manuales'::regclass), 'USAGE')
    and current_setting('application_name', true) = any ('{cruza_negocios:purga}'::text[])
  )
  with check (
    pg_has_role(current_user, (select c.relowner from pg_class c where c.oid = 'public.envios_manuales'::regclass), 'USAGE')
    and current_setting('application_name', true) = any ('{cruza_negocios:purga}'::text[])
  );

-- ---------------------------------------------------------------------------
-- Grants. web_reservas, bot_service, enviador, scheduler_job y purge_job no leen ni escriben notas ni envíos.
-- ---------------------------------------------------------------------------
revoke all on public.envios_manuales from public, anon, authenticated, service_role;

revoke select on public.end_customers from bot_service;
grant select (id, tenant_id, phone, name, extra_data, deleted_at, created_at, channel_user_hash, email, email_alias,
              politica_version, politica_aceptada_at, telefono_confiable)
  on public.end_customers to bot_service;

-- el panel ya tiene el SELECT de tabla
grant insert (notas) on public.end_customers to dashboard_service;
grant update (notas) on public.end_customers to dashboard_service;

-- panel: ver los envíos y registrar uno; no se corrigen ni se borran
grant select on public.envios_manuales to dashboard_service;
grant insert (tenant_id, end_customer_id, tipo, booking_id, aviso_hueco_id)
  on public.envios_manuales to dashboard_service;
grant select on public.envios_manuales to platform_admin_readonly;

-- ---------------------------------------------------------------------------
-- Poda: a los 12 meses de confirmado el envío (la llama el job de vencimiento)
-- ---------------------------------------------------------------------------
-- Lotes de 1000 con FOR UPDATE SKIP LOCKED y hasta 100 lotes por corrida. El día se cuenta en la zona horaria de los
-- negocios.
create function public.podar_envios_manuales_vencidos()
returns integer
language plpgsql
security definer
set search_path = ''
set application_name = 'cruza_negocios:purga'
as $$
declare
  c_zona constant text := 'America/Argentina/Buenos_Aires';
  v_lote constant integer := 1000;
  v_max_lotes constant integer := 100;
  -- se borra lo confirmado antes de este instante
  v_corte timestamptz :=
    ((now() at time zone c_zona)::date - interval '12 months')::timestamp at time zone c_zona;
  v_borradas integer;
  v_lotes integer := 0;
  v_total integer := 0;
begin
  loop
    delete from public.envios_manuales e
     using (select x.id from public.envios_manuales x
             where x.confirmado_at < v_corte
             limit v_lote
               for update skip locked) l
     where e.id = l.id;
    get diagnostics v_borradas = row_count;
    v_total := v_total + v_borradas;
    v_lotes := v_lotes + 1;
    exit when v_borradas < v_lote or v_lotes >= v_max_lotes;
  end loop;

  return v_total;
end
$$;

revoke all on function public.podar_envios_manuales_vencidos() from public, anon, authenticated, service_role;
grant execute on function public.podar_envios_manuales_vencidos() to scheduler_job;

-- ---------------------------------------------------------------------------
-- Unir fichas: las notas de las dos quedan en la principal y los envíos pasan a ella
-- ---------------------------------------------------------------------------
-- Todo lo demás es idéntico a la versión de 20260103005500; misma firma y mismos grants (create or replace los conserva).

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
  v_cupo_absorbida integer;
  v_notas text;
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

  -- Notas: se conservan las de las dos, las de la principal primero, sin pasar el máximo. Si juntas no entran, se
  -- recorta cada una a lo sumo a la mitad y lo que una no usa queda para la otra.
  if v_a.notas is not null and v_a.notas is distinct from v_p.notas then
    if v_p.notas is null then
      v_notas := v_a.notas;
    else
      -- 999: el máximo menos el salto de línea que las separa
      v_cupo_absorbida := least(length(v_a.notas), greatest(499, 999 - length(v_p.notas)));
      v_notas := left(v_p.notas, 999 - v_cupo_absorbida) || E'\n' || left(v_a.notas, v_cupo_absorbida);
    end if;
    update public.end_customers ec set notas = v_notas where ec.tenant_id = v_tenant and ec.id = p_principal;
  end if;

  -- Envíos manuales: pasan a la ficha que queda. Va antes de anonimizar la absorbida, que borraría los suyos.
  update public.envios_manuales em set end_customer_id = p_principal
   where em.tenant_id = v_tenant and em.end_customer_id = p_absorbida;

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
