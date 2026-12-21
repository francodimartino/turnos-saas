-- Ultimo uso de una integracion de Google Calendar (tenant_integrations.last_used_at): lo registra
-- get_integration_secret al leer la credencial (como mucho una vez por dia), solo en integraciones
-- google_calendar y solo si la integracion es del tenant del contexto; lo lee el panel de plataforma sin
-- exponer la credencial.
begin;
select plan(21);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['bot_service', 'dashboard_service', 'platform_admin',
                               'platform_admin_readonly'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

create function pg_temp.como(p_rol text, p_ctx text, p_sql text) returns text
language plpgsql as $$
declare
  v text;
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
$$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000078a1', 'A', 'uso-a'),
  ('00000000-0000-0000-0000-0000000078a2', 'B', 'uso-b');
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000000078b1', '00000000-0000-0000-0000-0000000078a1', 'Prof A'),
  ('00000000-0000-0000-0000-0000000078b2', '00000000-0000-0000-0000-0000000078a2', 'Prof B');

do $$
begin
  perform vault.create_secret('cred-uso-a', 'uso-test-secret-a');
  perform vault.create_secret('cred-uso-b', 'uso-test-secret-b');
  perform vault.create_secret('{"bot_token": "tok-uso"}', 'uso-test-secret-bot');
end
$$;

insert into public.tenant_integrations (id, tenant_id, integration_type, professional_id, secret_id, config) values
  ('00000000-0000-0000-0000-0000000078f1', '00000000-0000-0000-0000-0000000078a1', 'google_calendar',
    '00000000-0000-0000-0000-0000000078b1', (select id from vault.secrets where name = 'uso-test-secret-a'), '{}'),
  ('00000000-0000-0000-0000-0000000078f2', '00000000-0000-0000-0000-0000000078a2', 'google_calendar',
    '00000000-0000-0000-0000-0000000078b2', (select id from vault.secrets where name = 'uso-test-secret-b'), '{}'),
  ('00000000-0000-0000-0000-0000000078f3', '00000000-0000-0000-0000-0000000078a1', 'telegram_bot', null,
    (select id from vault.secrets where name = 'uso-test-secret-bot'), '{"webhook_key": "uso-k-a"}');

-- la columna
select col_type_is('public', 'tenant_integrations', 'last_used_at', 'timestamp with time zone',
  'last_used_at es timestamptz');
select col_not_null('public', 'tenant_integrations', 'last_used_at', 'last_used_at es not null');
select ok((select last_used_at >= now() - interval '1 minute' from public.tenant_integrations
            where id = '00000000-0000-0000-0000-0000000078f1'),
  'una integracion nueva arranca con el uso en el momento del alta');

-- leer la credencial vieja registra el uso
update public.tenant_integrations set last_used_at = now() - interval '100 days'
 where id = '00000000-0000-0000-0000-0000000078f1';
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000078a1',
  $$select public.get_integration_secret('00000000-0000-0000-0000-0000000078f1')$$),
  'cred-uso-a', 'la lectura sigue devolviendo la credencial');
select ok((select last_used_at >= now() - interval '1 minute' from public.tenant_integrations
            where id = '00000000-0000-0000-0000-0000000078f1'),
  'leer la credencial de Calendar registra el uso');

-- como mucho una vez por dia: un uso reciente no se reescribe
update public.tenant_integrations set last_used_at = now() - interval '2 hours'
 where id = '00000000-0000-0000-0000-0000000078f1';
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000078a1',
  $$select public.get_integration_secret('00000000-0000-0000-0000-0000000078f1')$$),
  'cred-uso-a', 'segunda lectura el mismo dia devuelve la credencial');
select ok((select last_used_at < now() - interval '1 hour' from public.tenant_integrations
            where id = '00000000-0000-0000-0000-0000000078f1'),
  'un uso de hace 2 horas no se reescribe (como mucho una vez por dia)');

-- justo en el borde del dia
update public.tenant_integrations set last_used_at = now() - interval '25 hours'
 where id = '00000000-0000-0000-0000-0000000078f1';
select pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000078a1',
  $$select public.get_integration_secret('00000000-0000-0000-0000-0000000078f1')$$);
select ok((select last_used_at >= now() - interval '1 minute' from public.tenant_integrations
            where id = '00000000-0000-0000-0000-0000000078f1'),
  'un uso de hace mas de un dia si se actualiza');

-- aislamiento: leer desde otro tenant falla y no toca el uso ajeno
update public.tenant_integrations set last_used_at = now() - interval '100 days'
 where id = '00000000-0000-0000-0000-0000000078f2';
select ok(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000078a1',
  $$select public.get_integration_secret('00000000-0000-0000-0000-0000000078f2')$$)
  like 'err 42501%otro tenant%', 'A no lee la integracion de B');
select ok((select last_used_at < now() - interval '99 days' from public.tenant_integrations
            where id = '00000000-0000-0000-0000-0000000078f2'),
  'el intento cruzado no marca uso en la integracion de B');
select ok(pg_temp.como('dashboard_service', null,
  $$select public.get_integration_secret('00000000-0000-0000-0000-0000000078f2')$$)
  like 'err 42501%contexto de tenant%', 'sin contexto de tenant: rechaza');
select ok((select last_used_at < now() - interval '99 days' from public.tenant_integrations
            where id = '00000000-0000-0000-0000-0000000078f2'),
  'sin contexto tampoco se marca uso');

-- solo Calendar: el bot de Telegram no lleva marca de uso
update public.tenant_integrations set last_used_at = now() - interval '100 days'
 where id = '00000000-0000-0000-0000-0000000078f3';
select pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000078a1',
  $$select public.get_integration_secret('00000000-0000-0000-0000-0000000078f3')$$);
select ok((select last_used_at < now() - interval '99 days' from public.tenant_integrations
            where id = '00000000-0000-0000-0000-0000000078f3'),
  'leer la credencial del bot no cambia last_used_at');

-- id nulo e inexistente: mismo rechazo de siempre
select ok(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000078a1',
  $$select public.get_integration_secret(null)$$) like 'err 42501%', 'id nulo: rechaza');

-- grants: la plataforma lee last_used_at, nadie de aplicacion lo escribe directo
select is(pg_temp.como('platform_admin', null,
  $$select last_used_at::date::text from public.tenant_integrations where id = '00000000-0000-0000-0000-0000000078f2'$$),
  (current_date - 100)::text, 'platform_admin lee last_used_at');
select is(pg_temp.como('platform_admin_readonly', '00000000-0000-0000-0000-0000000078a2',
  $$select last_used_at::date::text from public.tenant_integrations where id = '00000000-0000-0000-0000-0000000078f2'$$),
  (current_date - 100)::text, 'platform_admin_readonly lee last_used_at de su tenant');
select ok(pg_temp.como('platform_admin_readonly', '00000000-0000-0000-0000-0000000078a2',
  $$select secret_id::text from public.tenant_integrations where id = '00000000-0000-0000-0000-0000000078f2'$$)
  like 'err 42501%permission denied%', 'platform_admin_readonly sigue sin leer secret_id');
select ok(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000078a1',
  $$update public.tenant_integrations set last_used_at = now() where id = '00000000-0000-0000-0000-0000000078f1' returning 'x'$$)
  like 'err 42501%permission denied%', 'dashboard_service no escribe last_used_at directo');

-- reconexion: store_professional_integration reinicia el reloj del uso
update public.tenant_integrations set last_used_at = now() - interval '100 days'
 where id = '00000000-0000-0000-0000-0000000078f1';
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000078a1',
  $$select public.store_professional_integration('google_calendar', '00000000-0000-0000-0000-0000000078b1', '{}', 'cred-nueva')::text$$),
  '00000000-0000-0000-0000-0000000078f1', 'reconectar conserva la misma integracion');
select ok((select last_used_at >= now() - interval '1 minute' from public.tenant_integrations
            where id = '00000000-0000-0000-0000-0000000078f1'),
  'reconectar reinicia last_used_at');

-- reconexion de una fila que quedo sin credencial (baja previa)
update public.tenant_integrations set secret_id = null, last_used_at = now() - interval '300 days'
 where id = '00000000-0000-0000-0000-0000000078f1';
select pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000078a1',
  $$select public.store_professional_integration('google_calendar', '00000000-0000-0000-0000-0000000078b1', '{}', 'cred-otra')::text$$);
select ok((select last_used_at >= now() - interval '1 minute' and secret_id is not null
             from public.tenant_integrations where id = '00000000-0000-0000-0000-0000000078f1'),
  'reconectar una fila sin credencial la deja con credencial y uso reciente');

select * from finish();
rollback;
