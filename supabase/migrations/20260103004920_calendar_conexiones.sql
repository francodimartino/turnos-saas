-- Registro permanente de que un profesional tuvo conexión de Google Calendar, para que la limpieza de eventos
-- (borrado de mis datos, anonimización y purga) no registre como sobrante lo que nunca existió.
--
-- Problema: `calendar_scrub_targets_core` devuelve `integration_id` nulo cuando el profesional no tiene conexión de
-- Calendar, y los que llaman (bot, dashboard y purga) lo registran como `calendar_scrub_failed` con motivo
-- `sin_integracion`: un evento sobrante pendiente de limpieza. Para quien nunca conectó Calendar eso es ruido en cada
-- anonimización o purga. Hoy no hay evidencia de que alguien haya conectado: `tenant_integrations` se borra al
-- desconectar y no queda otro rastro.
--
-- Cambio:
--   * Tabla `calendar_conexiones`: una fila por (negocio, profesional) que conectó Calendar alguna vez, con la fecha de
--     la primera conexión, de la última y de la desconexión (nula mientras siga conectado). Solo ids y fechas: ningún
--     token, secreto ni dato de Google. RLS con aislamiento por negocio y FORCE; ningún rol de la aplicación tiene
--     privilegios sobre la tabla, solo la escriben los disparadores y la lee la limpieza.
--   * Disparadores sobre `tenant_integrations`: al conectar (alta de una integración `google_calendar` de un
--     profesional) se registra o se limpia la fecha de desconexión; al desconectar (baja) se marca la fecha. Funciona
--     igual para quien conecta por la función de la aplicación o por cualquier otro camino, sin tocar esas funciones.
--   * Backfill: los profesionales que hoy tienen la conexión quedan registrados con la fecha de creación de la integración.
--   * `calendar_scrub_targets_core` (misma firma y mismo control de actor y de negocio) deja de devolver filas con
--     `integration_id` nulo de un profesional que nunca conectó según el registro. Siguen saliendo:
--       - las de quien conectó y perdió la conexión (el sobrante se sigue registrando);
--       - las de un turno con id de evento guardado, aunque el profesional no figure: un id guardado prueba que hubo
--         conexión (cubre a quien se desconectó antes de existir este registro y no se puede reconstruir).
--     Lo que no se puede reconstruir: quien conectó, desconectó antes de esta migración y tiene turnos sin id guardado
--     no figura, y esos turnos ya no se prueban en Google.
--
-- Contexto de negocio del disparador: la función es SECURITY DEFINER y, con FORCE RLS, la tabla solo deja escribir las
-- filas del negocio en curso. Las funciones de la aplicación ya tienen el contexto del negocio de la fila, pero una
-- escritura sin contexto (o con el de otro negocio) también debe registrarse: el disparador fija el contexto del negocio
-- de la fila mientras escribe y lo deja como estaba. No cruza negocios: solo toca el de la fila que lo disparó.
--
-- Lectura de la purga: `calendar_scrub_targets` corre sin contexto de negocio (capacidad `purga`, docs/force-rls.md),
-- así que la tabla lleva la policy del dueño para esa capacidad, igual que las demás que lee la purga. La purga no borra
-- esta tabla: no guarda datos personales (ids y fechas), el negocio y sus profesionales siguen existiendo, y la limpieza
-- de Calendar que reintenta el job necesita saber que hubo conexión.
--
-- No es destructiva: crea una tabla, dos disparadores y reemplaza una función de lógica sin cambiar su firma. La función
-- pública `calendar_scrub_targets` no cambia, conserva su capacidad `cruza_negocios:purga` y sus grants. No cambian los
-- privilegios de ningún rol: la tabla y el disparador no tienen grants.

create table public.calendar_conexiones (
  tenant_id           uuid        not null,
  professional_id     uuid        not null,
  primera_conexion_at timestamptz not null default now(),
  ultima_conexion_at  timestamptz not null default now(),
  desconectada_at     timestamptz,
  primary key (tenant_id, professional_id),
  foreign key (tenant_id, professional_id) references public.professionals (tenant_id, id) on delete cascade
);

alter table public.calendar_conexiones enable row level security;
alter table public.calendar_conexiones force row level security;

create policy tenant_isolation on public.calendar_conexiones
  using (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid);

-- Solo el dueño de la tabla, y solo mientras corre una función con la capacidad de la purga (docs/force-rls.md).
create policy dueno_cruza_negocios on public.calendar_conexiones
  using (
    pg_has_role(current_user, (select c.relowner from pg_class c where c.oid = 'public.calendar_conexiones'::regclass), 'USAGE')
    and current_setting('application_name', true) = any ('{cruza_negocios:purga}'::text[])
  )
  with check (
    pg_has_role(current_user, (select c.relowner from pg_class c where c.oid = 'public.calendar_conexiones'::regclass), 'USAGE')
    and current_setting('application_name', true) = any ('{cruza_negocios:purga}'::text[])
  );

revoke all on public.calendar_conexiones from public, anon, authenticated, service_role;

create function public.calendar_conexiones_registrar()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_tenant uuid;
  v_profesional uuid;
  v_previo text := current_setting('app.current_tenant_id', true);
begin
  if tg_op = 'DELETE' then
    v_tenant := old.tenant_id;
    v_profesional := old.professional_id;
  else
    v_tenant := new.tenant_id;
    v_profesional := new.professional_id;
  end if;

  -- El contexto del negocio de la fila, solo mientras se escribe el registro
  if v_previo is distinct from v_tenant::text then
    perform set_config('app.current_tenant_id', v_tenant::text, true);
  end if;

  if tg_op = 'INSERT' then
    insert into public.calendar_conexiones (tenant_id, professional_id)
    values (v_tenant, v_profesional)
    on conflict (tenant_id, professional_id) do update
      set ultima_conexion_at = now(), desconectada_at = null;
  else
    -- Una conexión anterior a este registro y sin fila también queda registrada al desconectarse
    insert into public.calendar_conexiones (tenant_id, professional_id, desconectada_at)
    values (v_tenant, v_profesional, now())
    on conflict (tenant_id, professional_id) do update
      set desconectada_at = now();
  end if;

  if v_previo is distinct from v_tenant::text then
    perform set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  end if;

  return null;
end
$$;

revoke all on function public.calendar_conexiones_registrar() from public, anon, authenticated, service_role;

create trigger calendar_conexiones_al_conectar
  after insert on public.tenant_integrations
  for each row
  when (new.integration_type = 'google_calendar' and new.professional_id is not null)
  execute function public.calendar_conexiones_registrar();

create trigger calendar_conexiones_al_desconectar
  after delete on public.tenant_integrations
  for each row
  when (old.integration_type = 'google_calendar' and old.professional_id is not null)
  execute function public.calendar_conexiones_registrar();

-- Backfill: quien tiene hoy la conexión. Corre como dueño y sin contexto de negocio: declara la capacidad de la purga
-- solo dentro de esta transacción y la deja como estaba.
do $$
declare
  v_previo text := current_setting('application_name', true);
begin
  perform set_config('application_name', 'cruza_negocios:purga', true);

  insert into public.calendar_conexiones (tenant_id, professional_id, primera_conexion_at, ultima_conexion_at)
  select ti.tenant_id, ti.professional_id, ti.created_at, ti.created_at
    from public.tenant_integrations ti
   where ti.integration_type = 'google_calendar' and ti.professional_id is not null
  on conflict (tenant_id, professional_id) do nothing;

  perform set_config('application_name', coalesce(v_previo, ''), true);
end
$$;

create or replace function public.calendar_scrub_targets_core(p_tenant_id uuid, p_end_customer_id uuid, p_actor_type text)
returns table (integration_id uuid, google_calendar_event_id text)
language plpgsql
set search_path = ''
as $$
declare
  v_caller_tenant uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
begin
  if p_actor_type is null or p_actor_type not in ('bot', 'staff', 'platform_admin', 'system') then
    raise exception 'actor_type no autorizado para calendar_scrub_targets'
      using errcode = 'insufficient_privilege';
  end if;

  if p_tenant_id is null then
    raise exception 'tenant_id requerido' using errcode = 'invalid_parameter_value';
  end if;

  if p_actor_type in ('bot', 'staff') then
    if v_caller_tenant is null or v_caller_tenant <> p_tenant_id then
      raise exception 'tenant mismatch: el tenant pedido no es el del contexto'
        using errcode = 'insufficient_privilege';
    end if;
  elsif p_actor_type = 'system' then
    if not exists (select 1 from public.list_tenants_due_for_purge() l where l.tenant_id = p_tenant_id) then
      raise exception 'purga rechazada: el tenant no está inactive con el período de gracia vencido'
        using errcode = 'check_violation';
    end if;
  end if;

  -- Eventos de los turnos del negocio (o solo los de la ficha): el id guardado, o el determinístico si no se guardó.
  -- Sin conexión actual del profesional (integration_id nulo) el evento solo sale si hubo conexión: la registra
  -- calendar_conexiones, o la prueba un id de evento guardado en el turno.
  return query
    select distinct x.integ, x.evento
      from (
        select (select ti.id
                  from public.tenant_integrations ti
                 where ti.tenant_id = b.tenant_id
                   and ti.integration_type = 'google_calendar'
                   and ti.professional_id = b.professional_id) as integ,
               coalesce(b.google_calendar_event_id, replace(b.id::text, '-', '')) as evento,
               b.professional_id as profesional,
               b.google_calendar_event_id as guardado
          from public.bookings b
         where b.tenant_id = p_tenant_id
           and (b.google_calendar_event_id is not null or b.status <> 'pending')
           and (p_end_customer_id is null or b.end_customer_id = p_end_customer_id)
      ) x
     where x.integ is not null
        or x.guardado is not null
        or exists (select 1
                     from public.calendar_conexiones c
                    where c.tenant_id = p_tenant_id and c.professional_id = x.profesional)
     order by 2, 1;
end
$$;
