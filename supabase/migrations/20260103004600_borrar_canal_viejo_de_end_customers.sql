-- Borra de end_customers las columnas viejas del canal de chat: channel y channel_user_id. El canal de la persona
-- vive solo en canales_cliente (§2.10, §2.12). MIGRACIÓN DESTRUCTIVA: lo que guardan esas dos columnas se pierde.
--
-- Qué hace, en este orden:
--
-- 1) Recrea las funciones que leían o escribían las columnas, sin cambiar firma ni permisos (create or replace
--    conserva los grants):
--      anonymize_end_customer_core   toma el canal de chat solo de canales_cliente. Sin la clave HMAC en Vault ya no hay
--                                    un check de la tabla que haga fallar la operación, así que falla ella misma
--                                    (check_violation) en vez de anonimizar sin dejar el pseudónimo.
--      unir_end_customers_core       ya no copia el canal viejo ni lo refleja en la principal.
--      release_expired_pending_overlaps  devuelve channel y channel_user_id del mejor canal de chat verificado de
--                                    canales_cliente (telegram, si no whatsapp), con la misma regla de notify.
--      find_dormant_end_customer y reactivate_end_customer  reconocen la ficha dormida solo por el pseudónimo.
--    reflejar_canal_en_end_customer (y su trigger) se borra: copiaba el canal a las columnas que desaparecen.
--    reclamar_avisos_telegram también se borra: no la llama ningún proceso ni la ejecuta ningún rol.
--
-- 2) channel_user_hash SE CONSERVA. Es el pseudónimo HMAC(tenant | canal | identificador) que permite el recontacto
--    de §2.3 (quien pidió el borrado vuelve a escribir y se le ofrece reactivar su ficha): el canal ya va dentro del
--    hash, así que la ficha dormida se reconoce sin la columna channel. Borrarlo habría perdido ese recontacto para
--    todas las fichas ya anonimizadas, sin forma de recuperarlo. Su índice pasa a (tenant_id, channel_user_hash).
--
-- 3) Verificación y borrado en la misma transacción (un solo bloque, con la tabla bloqueada): si alguna ficha con
--    channel_user_id no tiene su fila en canales_cliente (mismo tenant, mismo canal, mismo identificador, misma
--    ficha), aborta con la cantidad y sin datos personales, y no se borra nada. Las fichas anonimizadas (sin
--    channel_user_id) no tienen nada que copiar.
--    Al borrar las columnas se van con ellas la unicidad (tenant_id, channel, channel_user_id), el check que exigía
--    canal si y solo si identificador o hash, y el índice por (tenant_id, channel, channel_user_hash). La unicidad
--    (tenant_id, canal, identificador) ya existe en canales_cliente.
--
-- bot_sessions conserva channel y channel_user_id: solo se tocan las columnas de end_customers.
--
-- Volver atrás: no hay deshacer. Recrear las columnas (nulas) es posible, pero los valores solo se recuperan de
-- canales_cliente (los canales de chat verificados) o de un backup anterior a esta migración.

-- ---------------------------------------------------------------------------
-- 1) Funciones
-- ---------------------------------------------------------------------------
drop trigger if exists canales_cliente_reflejar_en_end_customer on public.canales_cliente;
drop function if exists public.reflejar_canal_en_end_customer();

-- reclamar_avisos_telegram: función del reclamo del job de vencimiento que ya nadie llama (el job solo vence y
-- encola; el envío es del servicio enviador) y que ningún rol puede ejecutar desde la migración
-- 20260103004520_scheduler_job_recorte_de_funciones.sql. Se borra con las demás cosas que dependían del canal viejo.
drop function if exists public.reclamar_avisos_telegram(integer, integer, integer);

create or replace function public.anonymize_end_customer_core(p_id uuid, p_actor_type text, p_actor_id uuid)
returns void
language plpgsql
set search_path = ''
as $$
declare
  v_caller_tenant uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_tenant_id uuid;
  v_cancelados integer;
  v_canal_chat text;
  v_identificador_chat text;
  v_hash text;
  v_pedido_canal text := nullif(current_setting('app.requesting_channel', true), '');
  v_pedido_id text := nullif(current_setting('app.requesting_channel_user_id', true), '');
begin
  if p_actor_type is null or p_actor_type not in ('bot', 'staff', 'web', 'platform_admin', 'system') then
    raise exception 'actor_type no autorizado para anonimizar' using errcode = 'insufficient_privilege';
  end if;

  if p_actor_type in ('platform_admin', 'system') then
    select ec.tenant_id
      into v_tenant_id
      from public.end_customers ec
     where ec.id = p_id
       for update;
    if not found then
      raise exception 'end_customer inexistente' using errcode = 'no_data_found';
    end if;
  else
    -- NULL <> tenant no dispararía la excepción (NULL se trata como false en un IF): se exige no nulo
    if v_caller_tenant is null then
      raise exception 'tenant mismatch: contexto de tenant requerido' using errcode = 'insufficient_privilege';
    end if;
    select ec.tenant_id
      into v_tenant_id
      from public.end_customers ec
     where ec.id = p_id and ec.tenant_id = v_caller_tenant
       for update;
    if not found then
      raise exception 'tenant mismatch: end_customer inexistente o de otro tenant'
        using errcode = 'insufficient_privilege';
    end if;
  end if;

  -- El canal de chat (telegram o whatsapp) de la persona vive en canales_cliente. La ficha guarda un único
  -- pseudónimo: el del canal desde el que se pidió el borrado (el bot lo informa en app.requesting_channel y
  -- app.requesting_channel_user_id, y solo vale si ese canal es de esta ficha), para que el recontacto funcione desde
  -- esa cuenta; sin ese dato, el de Telegram y, si no, el más antiguo.
  select cc.canal, cc.identificador
    into v_canal_chat, v_identificador_chat
    from public.canales_cliente cc
   where cc.tenant_id = v_tenant_id
     and cc.end_customer_id = p_id
     and cc.canal in ('telegram', 'whatsapp')
   order by (cc.canal = v_pedido_canal and cc.identificador = v_pedido_id) desc,
            (cc.canal = 'telegram') desc, cc.created_at, cc.id
   limit 1;

  -- Sin la clave HMAC en Vault (o con más de una) pseudonymize_channel_user devuelve NULL: falla cerrada, antes de
  -- tocar nada, en vez de anonimizar sin dejar el pseudónimo.
  if v_identificador_chat is not null then
    v_hash := public.pseudonymize_channel_user(v_tenant_id, v_canal_chat, v_identificador_chat);
    if v_hash is null then
      raise exception 'no se pudo calcular el pseudónimo del canal: falta la clave en Vault o hay más de una'
        using errcode = 'check_violation';
    end if;
  end if;

  -- Idempotente: sin canal de chat (ya anonimizado o sin canal) se conserva el pseudónimo que ya tuviera.
  update public.end_customers ec
     set phone = null,
         name = null,
         email = null,
         politica_version = null,
         politica_aceptada_at = null,
         extra_data = '{}'::jsonb,
         deleted_at = coalesce(ec.deleted_at, now()),
         channel_user_hash = coalesce(v_hash, ec.channel_user_hash)
   where ec.id = p_id;

  -- copias de PII fuera de end_customers (§2.10)

  -- datos del pagador en el payload crudo del webhook (de los bookings y packs del cliente);
  -- provider_payment_id y el resto del payload se conservan: permiten consultar el pago en Mercado Pago
  update public.payments p
     set webhook_payload = (((p.webhook_payload - 'payer') #- '{additional_info,payer}') #- '{card,cardholder}')
   where p.tenant_id = v_tenant_id
     and p.webhook_payload is not null
     and ((p.payable_type = 'booking_deposit'
           and p.payable_id in (select b.id from public.bookings b
                                 where b.tenant_id = v_tenant_id and b.end_customer_id = p_id))
          or (p.payable_type = 'booking_pack'
              and p.payable_id in (select bp.id from public.booking_packs bp
                                    where bp.tenant_id = v_tenant_id and bp.end_customer_id = p_id)));

  update public.notifications_log nl
     set last_error = null
   where nl.end_customer_id = p_id and nl.tenant_id = v_tenant_id;

  -- avisos pendientes de enviar (notification_outbox): se borran, no se anonimizan; la anonimización los descarta
  delete from public.notification_outbox o
   where o.end_customer_id = p_id and o.tenant_id = v_tenant_id;

  -- sesiones de todos los canales de chat de la ficha (con el identificador en claro), antes de borrar los canales
  delete from public.bot_sessions bs
   using public.canales_cliente cc
   where cc.tenant_id = v_tenant_id
     and cc.end_customer_id = p_id
     and bs.tenant_id = v_tenant_id
     and bs.channel = cc.canal
     and bs.channel_user_id = cc.identificador;

  -- canales de la ficha (canales_cliente): guardan el identificador en claro (p. ej. el id de Telegram), así que se
  -- borran; la unicidad (tenant, canal, identificador) queda libre
  delete from public.canales_cliente cc
   where cc.end_customer_id = p_id and cc.tenant_id = v_tenant_id;

  -- acceso web: las sesiones de la ficha y los códigos que se pidieron para ella
  delete from public.sesiones_web sw
   where sw.tenant_id = v_tenant_id and sw.end_customer_id = p_id;
  delete from public.codigos_web cw
   where cw.tenant_id = v_tenant_id and cw.end_customer_id = p_id;

  -- turnos futuros pendientes: se cancelan y liberan el horario (decisión de §3.5). La sesión del pack, si
  -- usaban una, la devuelve el trigger AFTER UPDATE de bookings, nunca esta función. Los confirmed quedan:
  -- el dashboard los muestra "sin cliente identificable" (end_customers.deleted_at).
  update public.bookings b
     set status = 'cancelled',
         pending_expires_at = null
   where b.tenant_id = v_tenant_id
     and b.end_customer_id = p_id
     and b.status = 'pending'
     and lower(b.time_range) > now();
  get diagnostics v_cancelados = row_count;


  -- constancia del borrado: fecha, actor y campos, sin retener ningún valor original
  perform public.audit_log_append(
    v_tenant_id, p_actor_type, p_actor_id, 'anonymize_end_customer', 'end_customers', p_id,
    jsonb_build_object('fields_anonymized',
      jsonb_build_array('phone', 'name', 'email', 'extra_data', 'channel_user_id', 'politica_version',
                        'politica_aceptada_at', 'payments.payer', 'notifications_log.last_error',
                        'notification_outbox', 'canales_cliente', 'sesiones_web', 'codigos_web'),
      'bookings_cancelled', v_cancelados));
end
$$;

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

  -- Mismo tipo de canal con identificadores distintos (dos cuentas de Telegram, dos emails): no se decide solo
  -- cuál es el de la persona; se rechaza para que lo resuelva el negocio.
  if exists (
    select 1
      from public.canales_cliente p
      join public.canales_cliente a
        on a.tenant_id = p.tenant_id and a.canal = p.canal and a.identificador <> p.identificador
     where p.tenant_id = v_tenant and p.end_customer_id = p_principal and a.end_customer_id = p_absorbida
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

  -- La principal conserva su email y su teléfono; si le faltan, toma los de la absorbida. El email de la
  -- absorbida se libera primero: la unicidad por tenant (sin distinguir mayúsculas) incluye a las dos filas.
  v_email_descartado := coalesce(lower(v_p.email) <> lower(v_a.email), false);
  v_telefono_descartado := coalesce(v_p.phone <> v_a.phone, false);
  update public.end_customers ec set email = null where ec.tenant_id = v_tenant and ec.id = p_absorbida;
  update public.end_customers ec
     set email = coalesce(ec.email, v_a.email),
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

-- Misma firma, mismo retorno y mismos grants (bot_service, dashboard_service y web_reservas: create or replace los
-- conserva) que la versión anterior (20260103002400_vencimiento_devuelve_inicio_y_servicio.sql).
-- channel y channel_user_id salen del mejor canal de chat verificado de la ficha (telegram, si no whatsapp, el más
-- antiguo) y solo si hay a quién avisar (notify); sin canal de chat verificado, notify es false.
create or replace function public.release_expired_pending_overlaps(p_professional_id uuid, p_range tstzrange)
returns table (tenant_id uuid, booking_id uuid, channel text, channel_user_id text, notify boolean,
               end_customer_id uuid, starts_at timestamptz, service_name text)
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;

  if not exists (
    select 1 from public.professionals p
     where p.id = p_professional_id and p.tenant_id = v_ctx
  ) then
    raise exception 'profesional inexistente o de otro tenant' using errcode = 'insufficient_privilege';
  end if;

  if p_range is null or isempty(p_range) then
    raise exception 'rango inválido' using errcode = 'invalid_parameter_value';
  end if;

  perform pg_advisory_xact_lock(
    hashtextextended('turnos_profesional:' || v_ctx::text || ':' || p_professional_id::text, 0));

  return query
  with liberados as (
    update public.bookings b
       set status = 'cancelled'
     where b.tenant_id = v_ctx
       and b.professional_id = p_professional_id
       and b.status = 'pending'
       and b.pending_expires_at <= now()
       and b.time_range && p_range
    returning b.tenant_id, b.id, b.end_customer_id, b.service_id, lower(b.time_range) as inicio
  )
  select l.tenant_id,
         l.id,
         case when n.notificar then ch.canal end,
         case when n.notificar then ch.identificador end,
         n.notificar,
         case when n.notificar then l.end_customer_id end,
         l.inicio,
         s.name
    from liberados l
    join public.tenants t on t.id = l.tenant_id
    join public.services s on s.tenant_id = l.tenant_id and s.id = l.service_id
    left join lateral (
      select cc.canal, cc.identificador
        from public.canales_cliente cc
       where cc.tenant_id = l.tenant_id
         and cc.end_customer_id = l.end_customer_id
         and cc.canal in ('telegram', 'whatsapp')
         and cc.verificado_at is not null
       order by (cc.canal = 'telegram') desc, cc.created_at, cc.id
       limit 1
    ) ch on true
   cross join lateral (
     select (t.status = 'active' and ch.canal is not null) as notificar
   ) n;
end
$$;

-- Recontacto (§2.3): la ficha dormida se reconoce solo por el pseudónimo (el canal ya va dentro del hash).
create or replace function public.find_dormant_end_customer(p_channel text, p_channel_user_id text)
returns setof public.end_customers
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_hash text;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;

  v_hash := public.pseudonymize_channel_user(v_ctx, p_channel, p_channel_user_id);
  if v_hash is null then
    return;
  end if;

  return query
    select ec.*
      from public.end_customers ec
     where ec.tenant_id = v_ctx
       and ec.channel_user_hash = v_hash
       and ec.deleted_at is not null
     order by ec.deleted_at desc
     limit 1;
end
$$;

create or replace function public.reactivate_end_customer(p_id uuid, p_channel text, p_channel_user_id text)
returns setof public.end_customers
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_hash text;
  v_fila public.end_customers;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;

  v_hash := public.pseudonymize_channel_user(v_ctx, p_channel, p_channel_user_id);
  if v_hash is null then
    return;
  end if;

  update public.end_customers ec
     set channel_user_hash = null,
         deleted_at = null
   where ec.id = p_id
     and ec.tenant_id = v_ctx
     and ec.channel_user_hash = v_hash
     and ec.deleted_at is not null
  returning ec.* into v_fila;
  if not found then
    return;
  end if;

  insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at)
  values (v_ctx, p_id, p_channel, p_channel_user_id, now());

  perform public.write_audit_log('reactivate_end_customer', 'end_customers', p_id,
    jsonb_build_object('canal', p_channel), v_ctx);

  return next v_fila;
end
$$;

-- ---------------------------------------------------------------------------
-- 2) y 3) Verificación y borrado, en un solo bloque (una sola transacción)
-- ---------------------------------------------------------------------------
do $$
declare
  v_sin_canal bigint;
begin
  -- bloquea la tabla antes de verificar: nadie puede escribir una ficha con canal viejo entre el chequeo y el borrado
  lock table public.end_customers in access exclusive mode;

  -- re-ejecutable: si las columnas ya no existen no hay nada que verificar (la consulta es dinámica porque nombra
  -- columnas que pueden no estar)
  if exists (select 1 from information_schema.columns
              where table_schema = 'public' and table_name = 'end_customers' and column_name = 'channel_user_id') then
    execute $q$
      select count(*)
        from public.end_customers ec
       where ec.channel_user_id is not null
         and not exists (
           select 1
             from public.canales_cliente cc
            where cc.tenant_id = ec.tenant_id
              and cc.end_customer_id = ec.id
              and cc.canal = ec.channel
              and cc.identificador = ec.channel_user_id)
    $q$ into v_sin_canal;
  else
    v_sin_canal := 0;
  end if;

  if v_sin_canal > 0 then
    raise exception 'no se borran las columnas viejas de canal de end_customers: % ficha(s) con canal viejo no tienen su fila en canales_cliente; no se borró nada',
      v_sin_canal
      using errcode = 'check_violation';
  end if;

  alter table public.end_customers drop column if exists channel;
  alter table public.end_customers drop column if exists channel_user_id;

  -- recontacto de §2.3: la búsqueda del pseudónimo dentro del tenant (el índice por canal se fue con la columna)
  create index if not exists end_customers_tenant_hash_idx
    on public.end_customers (tenant_id, channel_user_hash)
    where channel_user_hash is not null;
end
$$;
