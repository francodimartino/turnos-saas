-- Secreto del webhook de Telegram separado del token del bot: get_integration_webhook_secret solo la ejecuta
-- bot_service y respeta el aislamiento por tenant; el token (get_integration_secret) ya no trae el secreto del webhook;
-- la columna webhook_secret_id no la lee ningún rol de la app salvo platform_admin; el secret de Vault del webhook se
-- borra al purgar (secret_id en null) y al borrar la integración. El alta y el cambio con session_user real
-- (store_tenant_integration) se prueban en tests/integracion/test_funciones_plataforma.py.
begin;
select plan(29);

do $$
declare v_rol text;
begin
  foreach v_rol in array array['bot_service', 'dashboard_service', 'platform_admin', 'platform_admin_readonly',
                               'purge_job', 'scheduler_job', 'web_reservas', 'enviador'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

create function pg_temp.como(p_rol text, p_ctx text, p_sql text) returns text
language plpgsql as $f$
declare v text;
begin
  execute format('set role %I', p_rol);
  perform set_config('app.current_tenant_id', coalesce(p_ctx, ''), true);
  begin
    execute p_sql into v;
    reset role;
    return coalesce(v, '<null>');
  exception when others then
    reset role;
    return 'err ' || sqlstate || ' ' || sqlerrm;
  end;
end
$f$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000107a1', 'A', 'whs-a'),
  ('00000000-0000-0000-0000-0000000107a2', 'B', 'whs-b');

do $$
begin
  perform vault.create_secret('{"bot_token": "tok-a"}', 'whs-token-a');
  perform vault.create_secret('whs-secreto-a', 'whs-webhook-a');
  perform vault.create_secret('{"bot_token": "tok-b"}', 'whs-token-b');
  perform vault.create_secret('whs-secreto-b', 'whs-webhook-b');
  perform vault.create_secret('{"bot_token": "tok-c"}', 'whs-token-c');
end
$$;

insert into public.tenant_integrations (id, tenant_id, integration_type, secret_id, webhook_secret_id, config) values
  ('00000000-0000-0000-0000-0000000107f1', '00000000-0000-0000-0000-0000000107a1', 'telegram_bot',
    (select id from vault.secrets where name = 'whs-token-a'),
    (select id from vault.secrets where name = 'whs-webhook-a'), '{"webhook_key": "whs-k-a"}'),
  ('00000000-0000-0000-0000-0000000107f2', '00000000-0000-0000-0000-0000000107a2', 'telegram_bot',
    (select id from vault.secrets where name = 'whs-token-b'),
    (select id from vault.secrets where name = 'whs-webhook-b'), '{"webhook_key": "whs-k-b"}');
-- Integración sin secreto de webhook guardado
insert into public.tenant_integrations (id, tenant_id, integration_type, professional_id, secret_id, config) values
  ('00000000-0000-0000-0000-0000000107f3', '00000000-0000-0000-0000-0000000107a1', 'mercadopago', null,
    (select id from vault.secrets where name = 'whs-token-c'), '{}');

-- Permisos de EXECUTE (1-3)
select ok(has_function_privilege('bot_service', 'public.get_integration_webhook_secret(uuid)', 'execute'),
  'bot_service ejecuta get_integration_webhook_secret');
select is_empty(
  $$select r from unnest(array['dashboard_service', 'enviador', 'purge_job', 'scheduler_job', 'platform_admin',
                               'platform_admin_readonly', 'web_reservas', 'anon', 'authenticated', 'service_role']) r
     where has_function_privilege(r, 'public.get_integration_webhook_secret(uuid)', 'execute')$$,
  'ningún otro rol ejecuta get_integration_webhook_secret (ni dashboard, ni enviador, ni purga)');
select is_empty(
  $$select r from unnest(array['bot_service', 'dashboard_service', 'enviador', 'purge_job', 'scheduler_job',
                               'platform_admin', 'platform_admin_readonly', 'web_reservas', 'anon', 'authenticated',
                               'service_role']) r
     where has_function_privilege(r, 'public.tenant_integrations_liberar_webhook_secret()', 'execute')$$,
  'nadie ejecuta la función del trigger que libera el secreto del webhook');

-- Lectura (4-10)
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000107a1',
  $$select public.get_integration_webhook_secret('00000000-0000-0000-0000-0000000107f1')$$),
  'whs-secreto-a', 'bot_service lee el secreto del webhook de su tenant');
select ok(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000107a1',
  $$select public.get_integration_webhook_secret('00000000-0000-0000-0000-0000000107f2')$$)
  like 'err 42501%otro tenant%', 'rechaza la integración de otro tenant (B desde A)');
select ok(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000107a2',
  $$select public.get_integration_webhook_secret('00000000-0000-0000-0000-0000000107f1')$$)
  like 'err 42501%otro tenant%', 'rechaza la integración de otro tenant (A desde B)');
select ok(pg_temp.como('bot_service', null,
  $$select public.get_integration_webhook_secret('00000000-0000-0000-0000-0000000107f1')$$)
  like 'err 42501%contexto de tenant%', 'sin contexto de tenant: rechaza');
select ok(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000107a1',
  $$select public.get_integration_webhook_secret('00000000-0000-0000-0000-00000000dead')$$)
  like 'err 42501%otro tenant%', 'integración inexistente: mismo rechazo (no revela qué ids existen)');
select ok(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000107a1',
  $$select public.get_integration_webhook_secret(null)$$) like 'err 42501%', 'id nulo: rechaza');
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000107a1',
  $$select public.get_integration_webhook_secret('00000000-0000-0000-0000-0000000107f3')$$),
  '<null>', 'una integración sin secreto de webhook devuelve null');

-- Los demás roles no lo leen (11-17)
select ok(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $$select public.get_integration_webhook_secret('00000000-0000-0000-0000-0000000107f1')$$)
  like 'err 42501%permission denied%', 'dashboard_service no lee el secreto del webhook');
select ok(pg_temp.como('enviador', '00000000-0000-0000-0000-0000000107a1',
  $$select public.get_integration_webhook_secret('00000000-0000-0000-0000-0000000107f1')$$)
  like 'err 42501%permission denied%', 'enviador no lee el secreto del webhook');
select ok(pg_temp.como('purge_job', '00000000-0000-0000-0000-0000000107a1',
  $$select public.get_integration_webhook_secret('00000000-0000-0000-0000-0000000107f1')$$)
  like 'err 42501%permission denied%', 'purge_job no lee el secreto del webhook');
select ok(pg_temp.como('scheduler_job', '00000000-0000-0000-0000-0000000107a1',
  $$select public.get_integration_webhook_secret('00000000-0000-0000-0000-0000000107f1')$$)
  like 'err 42501%permission denied%', 'scheduler_job no lee el secreto del webhook');
select ok(pg_temp.como('platform_admin', '00000000-0000-0000-0000-0000000107a1',
  $$select public.get_integration_webhook_secret('00000000-0000-0000-0000-0000000107f1')$$)
  like 'err 42501%permission denied%', 'platform_admin no lee el secreto del webhook');
select ok(pg_temp.como('platform_admin_readonly', '00000000-0000-0000-0000-0000000107a1',
  $$select public.get_integration_webhook_secret('00000000-0000-0000-0000-0000000107f1')$$)
  like 'err 42501%permission denied%', 'platform_admin_readonly no lee el secreto del webhook');
select ok(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000107a1',
  $$select public.get_integration_webhook_secret('00000000-0000-0000-0000-0000000107f1')$$)
  like 'err 42501%permission denied%', 'web_reservas no lee el secreto del webhook');

-- El token que entregan get_integration_secret y la tabla no traen el secreto (18-23)
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $$select public.get_integration_secret('00000000-0000-0000-0000-0000000107f1')$$),
  '{"bot_token": "tok-a"}', 'dashboard_service lee el token y nada del webhook');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-0000000107a1',
  $$select public.get_integration_secret('00000000-0000-0000-0000-0000000107f1')$$),
  '{"bot_token": "tok-a"}', 'enviador lee el token y nada del webhook');
select is(pg_temp.como('purge_job', '00000000-0000-0000-0000-0000000107a1',
  $$select public.get_integration_secret('00000000-0000-0000-0000-0000000107f1')$$),
  '{"bot_token": "tok-a"}', 'purge_job lee el token y nada del webhook');
select is_empty(
  $$select r from unnest(array['bot_service', 'dashboard_service', 'enviador', 'purge_job', 'scheduler_job',
                               'platform_admin_readonly', 'web_reservas', 'anon', 'authenticated', 'service_role']) r
     where has_column_privilege(r, 'public.tenant_integrations', 'webhook_secret_id', 'select')$$,
  'ningún rol de la app salvo platform_admin lee la columna webhook_secret_id');
select ok(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000107a1',
  $$select webhook_secret_id::text from public.tenant_integrations$$) like 'err 42501%',
  'dashboard_service no puede seleccionar webhook_secret_id');
select ok(not has_column_privilege('platform_admin', 'public.tenant_integrations', 'webhook_secret_id', 'update')
          and not has_column_privilege('platform_admin', 'public.tenant_integrations', 'webhook_secret_id', 'insert'),
  'platform_admin no escribe webhook_secret_id directo (solo store_tenant_integration)');

-- Ciclo de vida del secret de Vault del webhook (24-29)
select is((select count(*) from vault.secrets where name = 'whs-webhook-a'), 1::bigint,
  'antes de purgar, el secret del webhook existe');
-- La purga deja secret_id en null: el secreto del webhook se borra de Vault y la columna queda en null.
update public.tenant_integrations set secret_id = null where id = '00000000-0000-0000-0000-0000000107f1';
select is((select count(*) from vault.secrets where name = 'whs-webhook-a'), 0::bigint,
  'al purgar (secret_id en null) se borra el secret del webhook de Vault');
select is((select webhook_secret_id::text from public.tenant_integrations
            where id = '00000000-0000-0000-0000-0000000107f1'), null,
  'y webhook_secret_id queda en null');
select is((select count(*) from vault.secrets where name = 'whs-webhook-b'), 1::bigint,
  'el secret del webhook de otro tenant no se toca');
delete from public.tenant_integrations where id = '00000000-0000-0000-0000-0000000107f2';
select is((select count(*) from vault.secrets where name = 'whs-webhook-b'), 0::bigint,
  'al borrar la integración se borra el secret del webhook de Vault');
select is((select count(*) from vault.secrets where name in ('whs-token-b')), 1::bigint,
  'el trigger no toca el secret del token (eso lo hace la purga)');

select * from finish();
rollback;
