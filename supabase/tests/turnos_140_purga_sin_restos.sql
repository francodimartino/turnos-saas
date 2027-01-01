-- Lo que queda de un negocio al terminar su purga.
--
-- Qué prueba: al pasar a `purged` no quedan dirección, contacto, horarios, configuración de integraciones ni seudónimos
-- de chat; una purga cortada antes de marcar conserva todo y la corrida siguiente vuelve a recibir la ruta del logo; la
-- auditoría no se borra; y otro negocio no se toca.
begin;
select plan(18);

grant purge_job to current_user with inherit false, set true;

-- Ejecuta p_sql como p_rol con el tenant p_ctx ('' = sin contexto). Las aserciones de pgTAP corren fuera del rol, que
-- no alcanza su esquema. Un select devuelve su valor como texto; un error, 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_ctx text, p_sql text) returns text
language plpgsql as $$
declare
  v text;
begin
  execute format('set role %I', p_rol);
  perform set_config('app.current_tenant_id', p_ctx, true);
  begin
    execute p_sql into v;
    reset role;
    return coalesce(v, '<null>');
  exception when others then
    reset role;
    return 'err ' || sqlstate;
  end;
end
$$;

-- El negocio A se purga; B es el testigo.
create function pg_temp.a() returns uuid language sql immutable as $$ select '00000000-0000-0000-0000-0000014000a1'::uuid $$;
create function pg_temp.b() returns uuid language sql immutable as $$ select '00000000-0000-0000-0000-0000014000a2'::uuid $$;

insert into public.tenants (id, name, slug, status, deactivated_at) values
  (pg_temp.a(), 'A', 'restos-a', 'inactive', now() - interval '400 days'),
  (pg_temp.b(), 'B', 'restos-b', 'active', null);
update public.tenants
   set settings = jsonb_build_object('direccion', 'Calle 1', 'telefono', '+5491100014000', 'horarios', 'lunes a viernes',
                                     'logo_ruta', id::text || '/logo-' || repeat('a', 32) || '.png')
 where id in (pg_temp.a(), pg_temp.b());

insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000014000b1', pg_temp.a(), 'Pro A'),
  ('00000000-0000-0000-0000-0000014000b2', pg_temp.b(), 'Pro B');
insert into public.availability_rules (tenant_id, professional_id, day_of_week, start_time, end_time) values
  (pg_temp.a(), '00000000-0000-0000-0000-0000014000b1', 1, '09:00', '13:00'),
  (pg_temp.b(), '00000000-0000-0000-0000-0000014000b2', 1, '09:00', '13:00');
insert into public.availability_blocks (tenant_id, professional_id, time_range, reason) values
  (pg_temp.a(), null, tstzrange(now(), now() + interval '1 day'), 'motivo A'),
  (pg_temp.b(), null, tstzrange(now(), now() + interval '1 day'), 'motivo B');
-- una ficha ya anonimizada y otra sin anonimizar, las dos con seudónimo
insert into public.end_customers (tenant_id, phone, name, channel_user_hash, deleted_at) values
  (pg_temp.a(), null, null, repeat('1', 64), now()),
  (pg_temp.a(), '+5491100014001', 'Cliente A', repeat('2', 64), null),
  (pg_temp.b(), null, null, repeat('3', 64), now());
insert into public.tenant_integrations (tenant_id, integration_type, config) values
  (pg_temp.a(), 'telegram_bot', '{"bot_id": "140001", "webhook_key": "00000000-0000-0000-0000-0000014000c1"}'),
  (pg_temp.b(), 'telegram_bot', '{"bot_id": "140002", "webhook_key": "00000000-0000-0000-0000-0000014000c2"}');

-- Lo que queda de un negocio, en una sola línea comparable.
create function pg_temp.restos(p uuid) returns text language sql as $$
  select format('settings=%s seudonimos=%s reglas=%s bloqueos=%s config=%s',
    (select count(*) from public.tenants t, jsonb_object_keys(t.settings) where t.id = p),
    (select count(*) from public.end_customers ec where ec.tenant_id = p and ec.channel_user_hash is not null),
    (select count(*) from public.availability_rules r where r.tenant_id = p),
    (select count(*) from public.availability_blocks b where b.tenant_id = p),
    (select count(*) from public.tenant_integrations ti where ti.tenant_id = p and ti.config <> '{}'::jsonb))
$$;

create temp table antes as
  select (select count(*) from public.audit_log where tenant_id = pg_temp.a()) as auditoria;
create temp table rutas (ruta text);
grant insert on rutas to purge_job;

-- 1) la purga se corta antes de borrar el logo: nada de esto se tocó
set local role purge_job;
insert into rutas select logo_ruta from public.purge_tenant_data('00000000-0000-0000-0000-0000014000a1');
reset role;
select is(pg_temp.restos(pg_temp.a()), 'settings=4 seudonimos=2 reglas=1 bloqueos=1 config=1',
  'antes de marcar purged no se vacía nada');
select is((select status from public.tenants where id = pg_temp.a()), 'purging', 'el negocio quedó a mitad de la purga');

-- 2) la corrida siguiente vuelve a recibir la ruta del logo
set local role purge_job;
insert into rutas select logo_ruta from public.purge_tenant_data('00000000-0000-0000-0000-0000014000a1');
reset role;
select is((select count(*)::int from rutas
            where ruta = pg_temp.a()::text || '/logo-' || repeat('a', 32) || '.png'), 2,
  'la corrida que retoma recibe otra vez la ruta del logo');

-- 3) se termina
select ok(pg_temp.como('purge_job', pg_temp.b()::text,
  $$select public.mark_tenant_purged('00000000-0000-0000-0000-0000014000a1')$$) ~ '^restos-a-purged-[0-9]{8}$',
  'se marca purged');
select is(current_setting('app.current_tenant_id', true), pg_temp.b()::text,
  'el contexto de negocio de quien llama queda como estaba');
select set_config('app.current_tenant_id', '', true);

select is((select status from public.tenants where id = pg_temp.a()), 'purged', 'quedó purged');
select is((select settings from public.tenants where id = pg_temp.a()), '{}'::jsonb,
  'sin dirección, contacto, horarios ni ruta del logo');
select is((select count(*)::int from public.end_customers
            where tenant_id = pg_temp.a() and channel_user_hash is not null), 0, 'ninguna ficha conserva el seudónimo');
select is((select count(*)::int from public.end_customers where tenant_id = pg_temp.a()), 2, 'las fichas siguen');
select is(pg_temp.restos(pg_temp.a()), 'settings=0 seudonimos=0 reglas=0 bloqueos=0 config=0', 'no quedan restos');
select ok((select count(*) from public.audit_log where tenant_id = pg_temp.a()) > (select auditoria from antes),
  'la auditoría no se borra: suma los pasos de la purga');
select is((select count(*)::int from public.audit_log
            where tenant_id = pg_temp.a() and metadata ->> 'step' = 'mark_tenant_purged'), 1, 'el último paso se audita');

-- otro negocio, intacto
select is(pg_temp.restos(pg_temp.b()), 'settings=4 seudonimos=1 reglas=1 bloqueos=1 config=1', 'B no cambió');

-- repetir es inofensivo
select ok(pg_temp.como('purge_job', '',
  $$select public.mark_tenant_purged('00000000-0000-0000-0000-0000014000a1')$$) ~ '^restos-a-purged-[0-9]{8}$',
  'marcar dos veces no falla');
select is(pg_temp.restos(pg_temp.b()), 'settings=4 seudonimos=1 reglas=1 bloqueos=1 config=1', 'B sigue igual');

-- solo el paso a purged vacía: otros cambios de estado no
update public.tenants set status = 'suspended' where id = pg_temp.b();
select is(pg_temp.restos(pg_temp.b()), 'settings=4 seudonimos=1 reglas=1 bloqueos=1 config=1',
  'suspender no vacía nada');
update public.tenants set status = 'inactive', deactivated_at = now() where id = pg_temp.b();
select is(pg_temp.restos(pg_temp.b()), 'settings=4 seudonimos=1 reglas=1 bloqueos=1 config=1',
  'dar de baja no vacía nada');
select ok(not has_function_privilege('purge_job', 'public.vaciar_restos_de_tenant_purgado()', 'execute'),
  'ningún rol de la aplicación ejecuta la función a mano');

select * from finish();
rollback;
