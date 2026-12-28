-- El secreto del webhook de Telegram deja de compartir el secret del token del bot.
--
-- Antes: el secret de Vault de la integración `telegram_bot` era un JSON {bot_token, webhook_secret} y
-- `get_integration_secret` lo entregaba entero a cualquier rol con EXECUTE (bot, dashboard, enviador y purga).
-- Solo el bot necesita el secreto del webhook (compara el header de cada request); los demás necesitan, como mucho,
-- el token. Ahora:
--
--   * `tenant_integrations.webhook_secret_id` referencia un secret de Vault aparte con el secreto del webhook.
--   * `get_integration_webhook_secret(integration_id)` lo entrega y solo la ejecuta `bot_service`.
--   * `get_integration_secret` sigue igual; para una integración de Telegram ya solo devuelve {bot_token}.
--   * `store_tenant_integration` (alta y cambio de credencial desde el admin) conserva su firma: si el secret de
--     una integración `telegram_bot` trae `webhook_secret`, lo guarda en su propio secret de Vault y deja el resto
--     (el token) en el de siempre. Sin `webhook_secret` en el JSON, no toca el que ya había.
--   * Al purgar (`secret_id` pasa a null) o borrar la integración, el secret del webhook se borra de Vault.
--
-- Datos existentes: cada integración `telegram_bot` con `webhook_secret` dentro del JSON lo pasa a su secret propio y
-- lo quita del JSON del token. Es un movimiento, no una pérdida (el valor queda guardado en el secret nuevo), corre
-- en la misma transacción y se puede repetir sin efecto. Todavía no hay datos de producción.
--
-- Volver atrás (a mano, solo si hiciera falta): copiar cada webhook_secret al JSON del token con
-- vault.update_secret, `drop trigger tenant_integrations_liberar_webhook_secret_actualizar on public.tenant_integrations`,
-- `drop trigger tenant_integrations_liberar_webhook_secret_borrar on public.tenant_integrations`,
-- `drop function public.tenant_integrations_liberar_webhook_secret()`,
-- `drop function public.get_integration_webhook_secret(uuid)`, restaurar `store_tenant_integration` de la migración
-- 20260101000400_platform_funcs_a.sql y `alter table public.tenant_integrations drop column webhook_secret_id`.

alter table public.tenant_integrations
  add column webhook_secret_id uuid null unique;

comment on column public.tenant_integrations.webhook_secret_id is
  'Secret de Vault con el secreto del webhook de la integración telegram_bot; solo lo lee bot_service.';

-- ---------------------------------------------------------------------------
-- Lectura del secreto del webhook: mismas comprobaciones que get_integration_secret, solo bot_service
-- ---------------------------------------------------------------------------
create function public.get_integration_webhook_secret(p_integration_id uuid)
returns text
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_tenant_id uuid;
  v_webhook_secret_id uuid;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;

  select ti.tenant_id, ti.webhook_secret_id
    into v_tenant_id, v_webhook_secret_id
    from public.tenant_integrations ti
   where ti.id = p_integration_id;

  if not found or v_tenant_id <> v_ctx then
    raise exception 'integración inexistente o de otro tenant' using errcode = 'insufficient_privilege';
  end if;

  if v_webhook_secret_id is null then
    return null;
  end if;

  return (select ds.decrypted_secret from vault.decrypted_secrets ds where ds.id = v_webhook_secret_id);
end
$$;

revoke all on function public.get_integration_webhook_secret(uuid) from public, anon, authenticated, service_role;
grant execute on function public.get_integration_webhook_secret(uuid) to bot_service;

-- ---------------------------------------------------------------------------
-- Alta o cambio de credencial (solo platform_admin): separa el secreto del webhook del token
-- ---------------------------------------------------------------------------
create or replace function public.store_tenant_integration(
  p_tenant_id uuid,
  p_integration_type text,
  p_config jsonb,
  p_secret text
)
returns uuid
language plpgsql
security definer
set search_path = ''
set application_name = 'cruza_negocios:plataforma'
as $$
declare
  v_config jsonb := coalesce(p_config, '{}'::jsonb);
  v_actor_id uuid := nullif(current_setting('app.current_actor_id', true), '')::uuid;
  v_id uuid;
  v_secret_id uuid;
  v_webhook_secret_id uuid;
  v_secret text := p_secret;
  v_json jsonb;
  v_webhook text;
begin
  if session_user <> 'platform_admin' then
    raise exception 'rol no autorizado para guardar integraciones: %', session_user
      using errcode = 'insufficient_privilege';
  end if;

  if p_integration_type is null or p_integration_type not in ('telegram_bot', 'whatsapp_business', 'mercadopago') then
    raise exception 'tipo de integración de tenant no soportado'
      using errcode = 'invalid_parameter_value';
  end if;
  if p_secret is null or p_secret = '' then
    raise exception 'el secret es obligatorio'
      using errcode = 'invalid_parameter_value';
  end if;
  if jsonb_typeof(v_config) <> 'object' then
    raise exception 'config debe ser un objeto JSON'
      using errcode = 'invalid_parameter_value';
  end if;

  -- El secreto del webhook va a su propio secret: del JSON del token se lo quita siempre.
  if p_integration_type = 'telegram_bot' then
    begin
      v_json := p_secret::jsonb;
    exception when others then
      v_json := null;
    end;
    if v_json is not null and jsonb_typeof(v_json) = 'object' and v_json ? 'webhook_secret' then
      if jsonb_typeof(v_json -> 'webhook_secret') = 'string' and (v_json ->> 'webhook_secret') <> '' then
        v_webhook := v_json ->> 'webhook_secret';
      end if;
      v_secret := (v_json - 'webhook_secret')::text;
    end if;
  end if;

  perform 1 from public.tenants t where t.id = p_tenant_id for share;
  if not found then
    raise exception 'tenant inexistente' using errcode = 'foreign_key_violation';
  end if;

  select ti.id, ti.secret_id, ti.webhook_secret_id
    into v_id, v_secret_id, v_webhook_secret_id
    from public.tenant_integrations ti
   where ti.tenant_id = p_tenant_id
     and ti.integration_type = p_integration_type
     and ti.professional_id is null
   for update;

  if found then
    if v_secret_id is null then
      v_secret_id := vault.create_secret(
        v_secret, 'tenant_integration:' || gen_random_uuid()::text, p_integration_type || ' del tenant');
    else
      perform vault.update_secret(v_secret_id, v_secret);
    end if;
    if v_webhook is not null then
      if v_webhook_secret_id is null then
        v_webhook_secret_id := vault.create_secret(
          v_webhook, 'tenant_integration_webhook:' || gen_random_uuid()::text, 'webhook de ' || p_integration_type);
      else
        perform vault.update_secret(v_webhook_secret_id, v_webhook);
      end if;
    end if;
    update public.tenant_integrations
       set secret_id = v_secret_id, webhook_secret_id = v_webhook_secret_id, config = v_config
     where id = v_id;
  else
    v_id := gen_random_uuid();
    v_secret_id := vault.create_secret(
      v_secret, 'tenant_integration:' || gen_random_uuid()::text, p_integration_type || ' del tenant');
    if v_webhook is not null then
      v_webhook_secret_id := vault.create_secret(
        v_webhook, 'tenant_integration_webhook:' || gen_random_uuid()::text, 'webhook de ' || p_integration_type);
    end if;
    insert into public.tenant_integrations
      (id, tenant_id, integration_type, professional_id, secret_id, webhook_secret_id, config)
    values (v_id, p_tenant_id, p_integration_type, null, v_secret_id, v_webhook_secret_id, v_config);
  end if;

  perform public.audit_log_append(
    p_tenant_id, 'platform_admin', v_actor_id, 'store_tenant_integration', 'tenant_integrations', v_id,
    jsonb_build_object('integration_type', p_integration_type));

  return v_id;
end
$$;

-- ---------------------------------------------------------------------------
-- El secret del webhook no sobrevive a la credencial: la purga deja secret_id en null y borrar la fila lo libera
-- ---------------------------------------------------------------------------
create function public.tenant_integrations_liberar_webhook_secret()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if tg_op = 'DELETE' then
    if old.webhook_secret_id is not null then
      delete from vault.secrets s where s.id = old.webhook_secret_id;
    end if;
    return old;
  end if;

  if new.secret_id is null and old.webhook_secret_id is not null then
    delete from vault.secrets s where s.id = old.webhook_secret_id;
    new.webhook_secret_id := null;
  end if;
  return new;
end
$$;

revoke all on function public.tenant_integrations_liberar_webhook_secret()
  from public, anon, authenticated, service_role;

create trigger tenant_integrations_liberar_webhook_secret_actualizar
  before update of secret_id on public.tenant_integrations
  for each row
  execute function public.tenant_integrations_liberar_webhook_secret();

create trigger tenant_integrations_liberar_webhook_secret_borrar
  after delete on public.tenant_integrations
  for each row
  execute function public.tenant_integrations_liberar_webhook_secret();

-- ---------------------------------------------------------------------------
-- Datos existentes: el webhook_secret sale del JSON del token y pasa a su secret propio
-- ---------------------------------------------------------------------------
do $$
declare
  v_fila record;
  v_json jsonb;
  v_webhook_secret_id uuid;
begin
  -- Corre como dueño y con FORCE RLS no vería ninguna fila sin la capacidad de plataforma (docs/force-rls.md,
  -- "Scripts y migraciones que corren como dueño"): se fija solo dentro de esta transacción.
  perform set_config('application_name', 'cruza_negocios:plataforma', true);

  for v_fila in
    select ti.id, ti.secret_id, ti.webhook_secret_id
      from public.tenant_integrations ti
     where ti.integration_type = 'telegram_bot'
       and ti.professional_id is null
       and ti.secret_id is not null
     for update
  loop
    begin
      select ds.decrypted_secret::jsonb into v_json
        from vault.decrypted_secrets ds where ds.id = v_fila.secret_id;
    exception when others then
      v_json := null;
    end;
    if v_json is null or jsonb_typeof(v_json) <> 'object' or not (v_json ? 'webhook_secret') then
      continue;
    end if;

    if v_fila.webhook_secret_id is null
       and jsonb_typeof(v_json -> 'webhook_secret') = 'string' and (v_json ->> 'webhook_secret') <> '' then
      v_webhook_secret_id := vault.create_secret(
        v_json ->> 'webhook_secret', 'tenant_integration_webhook:' || gen_random_uuid()::text,
        'webhook de telegram_bot');
      update public.tenant_integrations set webhook_secret_id = v_webhook_secret_id where id = v_fila.id;
    end if;
    perform vault.update_secret(v_fila.secret_id, (v_json - 'webhook_secret')::text);
  end loop;

  perform set_config('application_name', '', true);
end
$$;
