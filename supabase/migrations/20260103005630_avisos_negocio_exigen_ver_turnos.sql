-- Migración de plataforma: los avisos al negocio exigen poder ver turnos (§2.12, §2.10).
--
-- Los avisos al negocio llevan datos del turno. Además del owner, solo los recibe quien tiene `approve_bookings` y
-- `view_bookings`, tenga o no una fila en `avisos_negocio_config`: la fila apaga o deja, no suma a quien no cumple.
-- La regla vale en el envío (`outbox_destinatarios`) y en la garantía de al menos un destinatario
-- (`avisos_negocio_destinatarios_email`, que usan los triggers).
--
-- Un negocio que con la regla nueva quedaría sin ningún destinatario (el owner tenía los avisos apagados y quien los
-- recibía no ve turnos) recupera a sus owners: se borra su fila y vuelven al default.
--
-- `create or replace` conserva dueños y grants. Depende de: 20260103005480.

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
     and (tu.is_owner or (
       exists (
         select 1 from public.tenant_user_permissions p
          where p.tenant_user_id = tu.id and p.permission_key = 'approve_bookings')
       and exists (
         select 1 from public.tenant_user_permissions p
          where p.tenant_user_id = tu.id and p.permission_key = 'view_bookings')))
     and coalesce(c.recibe_avisos and c.canal_email, true)
$$;
-- A quién se le entrega cada fila del outbox.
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
     and (tu.is_owner or (
       exists (
         select 1 from public.tenant_user_permissions p
          where p.tenant_user_id = tu.id and p.permission_key = 'approve_bookings')
       and exists (
         select 1 from public.tenant_user_permissions p
          where p.tenant_user_id = tu.id and p.permission_key = 'view_bookings')))
     and coalesce(c.recibe_avisos and c.canal_email, true)
  union all
  -- sincronización de Calendar: un único destino, sin identificador
  select 'calendar', 'calendar', null::text
    from o
   where o.destino = 'negocio' and o.template = 'sincronizacion_calendar'
$$;
comment on table public.avisos_negocio_config is
  'Quién recibe los avisos al negocio y por qué canales. Una fila por miembro del staff. Reciben el owner y quienes tienen los permisos approve_bookings y view_bookings, por email; la fila de una persona puede apagarlo y borrarla vuelve a ese default, pero no suma a quien no tiene los dos permisos. canal_whatsapp queda en falso y sin efecto hasta que exista el envío por WhatsApp. Ni un cambio de esta tabla ni de tenant_users (is_active, is_owner) ni de tenant_user_permissions puede dejar al negocio sin ningún destinatario de email.';

-- Ningún negocio queda sin destinatarios por este cambio.
delete from public.avisos_negocio_config c
 using public.tenant_users tu
 where tu.tenant_id = c.tenant_id and tu.id = c.tenant_user_id
   and tu.is_owner and tu.is_active and tu.aceptada_at is not null
   and public.avisos_negocio_destinatarios_email(c.tenant_id) < 1;
