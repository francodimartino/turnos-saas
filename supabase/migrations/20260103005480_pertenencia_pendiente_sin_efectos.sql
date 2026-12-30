-- Una pertenencia sin aceptar (tenant_users.aceptada_at null) no tiene ningún efecto sobre el negocio
-- (ARCHITECTURE.md §2.9 y §2.12): no cuenta como owner para el invariante del último owner, no recibe los avisos del
-- negocio y no cuenta como destinataria de la garantía de "al menos un email".
--
-- Solo redefine cuatro funciones (misma firma, mismos privilegios y mismos disparadores): no toca datos ni tablas.
-- Las filas que ya existían tienen aceptada_at desde la migración 20260103005400 (aceptada_at = created_at), y las
-- altas del panel admin y de la invitación de una cuenta nueva lo ponen al insertar: nadie pierde avisos ni el rol.
--
-- El alta de un negocio no dispara el invariante del último owner (es un insert) y aceptar una invitación tampoco
-- (el disparador no mira aceptada_at).
--
-- Cómo volver atrás: volver a ejecutar las definiciones anteriores de las cuatro funciones (migraciones
-- 20260101000100, 20260103003700 y 20260103004930) con create or replace.

-- Invariante del último owner: solo protege y solo cuenta pertenencias aceptadas.
create or replace function public.tenant_users_proteger_ultimo_owner()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if not (old.is_owner and old.is_active and old.aceptada_at is not null) then
    -- no era un owner activo: nada que proteger
    if tg_op = 'DELETE' then
      return old;
    end if;
    return new;
  end if;

  if tg_op = 'UPDATE'
     and new.is_owner and new.is_active and new.tenant_id = old.tenant_id then
    return new;
  end if;

  -- serializa cambios concurrentes sobre los owners del mismo tenant
  perform pg_advisory_xact_lock(hashtextextended('tenant_owners:' || old.tenant_id::text, 0));

  if not exists (
    select 1
    from public.tenant_users tu
    where tu.tenant_id = old.tenant_id
      and tu.id <> old.id
      and tu.is_owner
      and tu.is_active
      and tu.aceptada_at is not null
  ) then
    raise exception 'No se puede eliminar, desactivar ni quitar is_owner al último owner activo del tenant %', old.tenant_id
      using errcode = 'check_violation';
  end if;

  if tg_op = 'DELETE' then
    return old;
  end if;
  return new;
end
$$;

-- Destinatarios de email del negocio (garantía de al menos uno).
create or replace function public.avisos_negocio_destinatarios_email(p_tenant_id uuid)
returns integer
language sql
stable
security definer
set search_path = ''
as $$
  select count(*)::integer
    from public.tenant_users tu
    left join public.avisos_negocio_config c
      on c.tenant_id = tu.tenant_id and c.tenant_user_id = tu.id
   where tu.tenant_id = p_tenant_id
     and tu.is_active
     and tu.aceptada_at is not null
     and case
           when c.tenant_user_id is null then
             tu.is_owner or exists (
               select 1 from public.tenant_user_permissions p
                where p.tenant_user_id = tu.id and p.permission_key = 'approve_bookings')
           else c.recibe_avisos and c.canal_email
         end
$$;

create or replace function public.avisos_negocio_verificar_tenant(p_tenant_id uuid)
returns void
language plpgsql
security definer
set search_path = ''
as $$
begin
  perform pg_advisory_xact_lock(hashtextextended('avisos_negocio:' || p_tenant_id::text, 0));

  if exists (select 1 from public.tenant_users tu where tu.tenant_id = p_tenant_id and tu.is_owner and tu.is_active
               and tu.aceptada_at is not null)
     and public.avisos_negocio_destinatarios_email(p_tenant_id) < 1 then
    raise exception 'el negocio no puede quedar sin ningún destinatario de avisos por email'
      using errcode = 'check_violation';
  end if;
end
$$;

-- A quién se le entrega cada fila del outbox (20260103004930 más la condición de aceptada_at).
create or replace function public.outbox_destinatarios(p_tenant_id uuid, p_outbox_id uuid)
returns table (clave text, canal text, identificador text)
language sql
stable
security definer
set search_path = ''
as $$
  with o as (
    select x.tenant_id, x.destino, x.end_customer_id, x.template, x.origen
      from public.notification_outbox x
     where x.id = p_outbox_id and x.tenant_id = p_tenant_id
  )
  -- cliente: cada canal verificado de una ficha vigente; si la acción vino del bot, sin su Telegram cuando hay email
  select 'cc:' || cc.id::text, cc.canal, cc.identificador
    from o
    join public.end_customers ec
      on ec.tenant_id = o.tenant_id and ec.id = o.end_customer_id and ec.deleted_at is null
    join public.canales_cliente cc
      on cc.tenant_id = ec.tenant_id and cc.end_customer_id = ec.id and cc.verificado_at is not null
   where o.destino = 'cliente' and cc.canal in ('telegram', 'email')
     and not (
       o.origen = 'bot' and cc.canal = 'telegram'
       and exists (
         select 1 from public.canales_cliente e
          where e.tenant_id = ec.tenant_id and e.end_customer_id = ec.id
            and e.canal = 'email' and e.verificado_at is not null)
     )
  union all
  -- negocio: el personal activo que recibe avisos por email (misma regla que avisos_negocio_destinatarios_email)
  select 'tu:' || tu.id::text || ':email', 'email', coalesce(au.email::text, tu.pending_invite_email)
    from o
    join public.tenant_users tu on tu.tenant_id = o.tenant_id and tu.is_active and tu.aceptada_at is not null
    left join auth.users au on au.id = tu.auth_user_id
    left join public.avisos_negocio_config c on c.tenant_id = tu.tenant_id and c.tenant_user_id = tu.id
   where o.destino = 'negocio' and o.template <> 'sincronizacion_calendar'
     and coalesce(au.email::text, tu.pending_invite_email) is not null
     and case
           when c.tenant_user_id is null then
             tu.is_owner or exists (
               select 1 from public.tenant_user_permissions p
                where p.tenant_user_id = tu.id and p.permission_key = 'approve_bookings')
           else c.recibe_avisos and c.canal_email
         end
  union all
  -- sincronización de Calendar: un único destino, sin identificador
  select 'calendar', 'calendar', null::text
    from o
   where o.destino = 'negocio' and o.template = 'sincronizacion_calendar'
$$;
