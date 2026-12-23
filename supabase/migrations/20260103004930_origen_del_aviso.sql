-- Origen de la acción en el outbox: un aviso al cliente por una acción que vino del bot no se repite por Telegram.
--
-- Decisión: cuando la persona hace algo desde el bot (reservar, cancelar, mover), ya vio la respuesta en el chat; un
-- aviso más por el mismo Telegram es ruido. El aviso sigue llegando por email (es el único registro fuera del chat).
-- Si la persona no tiene otro canal verificado que Telegram, lo recibe igual por Telegram: nunca se pierde un aviso.
--
-- 1) notification_outbox.origen ('bot' | 'web' | 'panel', por defecto 'web'): de dónde vino la acción que originó la
--    fila. El valor por defecto es el seguro: 'web' avisa por todos los canales, así que quien no declara el origen
--    (el job de vencimiento, los backends que todavía no lo pasan) no pierde ningún aviso. Solo 'bot' recorta canales.
-- 2) enqueue_notification_con_origen(...): igual que enqueue_notification, con el origen como sexto parámetro
--    (obligatorio y validado: otro valor es 22023). enqueue_notification no cambia de firma ni de comportamiento: sigue
--    encolando con origen 'web'. Mismos privilegios, sin el job de vencimiento (que inserta sus filas por su cuenta).
--    Lee el contexto de negocio como su hermana: sin contexto, 42501; una ficha de otro negocio, 42501.
-- 3) outbox_destinatarios (interna): en una fila del cliente con origen 'bot' no devuelve el Telegram de la ficha si la
--    ficha tiene un email verificado. Las filas con otro origen, los avisos al negocio y la sincronización de Calendar
--    no cambian. Es la definición de 20260103004000_outbox_multicanal.sql con ese único filtro; propiedades y
--    privilegios quedan como estaban.
--
-- Los recordatorios (cuando existan) se encolan sin origen 'bot': salen por todos los canales.
-- Migración aditiva: no borra ni cambia datos, y las filas existentes quedan con origen 'web'. No destructiva.

alter table public.notification_outbox
  add column origen text not null default 'web'
    constraint notification_outbox_origen_check check (origen in ('bot', 'web', 'panel'));

comment on column public.notification_outbox.origen is
  'De dónde vino la acción que originó el aviso: bot, web o panel. Un aviso al cliente de una acción del bot no se repite por Telegram si la ficha tiene un email verificado.';

create function public.enqueue_notification_con_origen(
  p_end_customer_id uuid,
  p_channel text,
  p_template text,
  p_params jsonb,
  p_first_attempt_delay_seconds integer,
  p_origen text
)
returns uuid
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_deleted_at timestamptz;
  v_id uuid;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;

  if p_origen is null or p_origen not in ('bot', 'web', 'panel') then
    raise exception 'origen del aviso invalido' using errcode = 'invalid_parameter_value';
  end if;
  if p_first_attempt_delay_seconds is null or p_first_attempt_delay_seconds not between 0 and 86400 then
    raise exception 'demora del primer intento invalida' using errcode = 'invalid_parameter_value';
  end if;

  select ec.deleted_at into v_deleted_at
    from public.end_customers ec
   where ec.id = p_end_customer_id and ec.tenant_id = v_ctx;
  if not found then
    raise exception 'cliente inexistente o de otro tenant' using errcode = 'insufficient_privilege';
  end if;
  if v_deleted_at is not null then
    return null;  -- anonimizado: no hay a quien avisar y no se retiene nada
  end if;

  insert into public.notification_outbox
    (tenant_id, end_customer_id, channel, template, params, next_attempt_at, origen)
  values
    (v_ctx, p_end_customer_id, p_channel, p_template, coalesce(p_params, '{}'::jsonb),
     now() + make_interval(secs => p_first_attempt_delay_seconds), p_origen)
  returning id into v_id;

  return v_id;
end
$$;

revoke all on function public.enqueue_notification_con_origen(uuid, text, text, jsonb, integer, text)
  from public, anon, authenticated, service_role;
grant execute on function public.enqueue_notification_con_origen(uuid, text, text, jsonb, integer, text)
  to bot_service, dashboard_service, web_reservas;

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
    join public.tenant_users tu on tu.tenant_id = o.tenant_id and tu.is_active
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
