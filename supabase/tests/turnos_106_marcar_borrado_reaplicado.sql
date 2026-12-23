-- marcar_borrado_reaplicado: deja en audit_log una sola fila 'reaplicado' por borrado reaplicado tras restaurar un
-- backup. Solo la ejecuta purge_job; los datos inválidos y los recursos inexistentes se rechazan con un código claro
-- y nunca dejan una fila; el audit_log sigue siendo solo-agregar. Aislamiento entre dos negocios con roles reales.
-- La concurrencia con conexiones reales está en tests/integracion/test_marcar_borrado_reaplicado.py.
begin;
select plan(34);

do $$
declare v_rol text;
begin
  foreach v_rol in array array['purge_job', 'bot_service', 'dashboard_service', 'platform_admin',
                               'platform_admin_readonly', 'scheduler_job', 'web_reservas', 'enviador'] loop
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
    return 'err ' || sqlstate;
  end;
end
$f$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000106a1', 'A', 'reapl-a'),
  ('00000000-0000-0000-0000-0000000106a2', 'B', 'reapl-b');
insert into public.end_customers (id, tenant_id) values
  ('00000000-0000-0000-0000-0000000106c1', '00000000-0000-0000-0000-0000000106a1'),
  ('00000000-0000-0000-0000-0000000106c2', '00000000-0000-0000-0000-0000000106a2');

-- Permisos
select ok(has_function_privilege('purge_job',
  'public.marcar_borrado_reaplicado(uuid, text, uuid, text)', 'execute'), 'purge_job la ejecuta');  -- 1
select is_empty(
  $$select r from unnest(array['bot_service', 'dashboard_service', 'platform_admin', 'platform_admin_readonly',
                               'scheduler_job', 'web_reservas', 'enviador', 'anon', 'authenticated', 'service_role']) r
     where has_function_privilege(r, 'public.marcar_borrado_reaplicado(uuid, text, uuid, text)', 'execute')$$,
  'ningún otro rol la ejecuta');  -- 2
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000106a1',
  $$select public.marcar_borrado_reaplicado('00000000-0000-0000-0000-0000000106a1', 'end_customers',
      '00000000-0000-0000-0000-0000000106c1', 'prueba')::text$$), 'err 42501', 'dashboard_service recibe 42501');  -- 3
select is(pg_temp.como('platform_admin', null,
  $$select public.marcar_borrado_reaplicado('00000000-0000-0000-0000-0000000106a1', 'end_customers',
      '00000000-0000-0000-0000-0000000106c1', 'prueba')::text$$), 'err 42501', 'platform_admin recibe 42501');  -- 4
select is((select count(*) from public.audit_log where action = 'reaplicado'), 0::bigint,
  'los intentos rechazados no dejan filas');  -- 5

-- Caso normal: una persona anonimizada
create temp table r1 as
  select pg_temp.como('purge_job', null,
    $$select public.marcar_borrado_reaplicado('00000000-0000-0000-0000-0000000106a1', 'end_customers',
        '00000000-0000-0000-0000-0000000106c1', 'restauracion de backup')::text$$) as id;
select ok((select id from r1) ~ '^[0-9a-f-]{36}$', 'devuelve el id de la fila de auditoría');  -- 6
select is((select count(*) from public.audit_log where action = 'reaplicado'
            and tenant_id = '00000000-0000-0000-0000-0000000106a1'), 1::bigint, 'queda una fila');  -- 7
select is((select actor_type || '|' || entity || '|' || entity_id::text || '|' || (metadata ->> 'motivo')
             from public.audit_log where id = (select id::uuid from r1)),
  'system|end_customers|00000000-0000-0000-0000-0000000106c1|restauracion de backup',
  'actor system, recurso y motivo');  -- 8

-- Idempotencia: la segunda llamada devuelve la misma fila y no escribe otra
select is(pg_temp.como('purge_job', null,
  $$select public.marcar_borrado_reaplicado('00000000-0000-0000-0000-0000000106a1', 'end_customers',
      '00000000-0000-0000-0000-0000000106c1', 'otro motivo')::text$$), (select id from r1),
  'llamarla de nuevo devuelve el mismo id');  -- 9
select is((select count(*) from public.audit_log where action = 'reaplicado'
            and tenant_id = '00000000-0000-0000-0000-0000000106a1'), 1::bigint, 'no duplica la fila');  -- 10
select is((select metadata ->> 'motivo' from public.audit_log where id = (select id::uuid from r1)),
  'restauracion de backup', 'la fila original no se modifica');  -- 11

-- Un negocio purgado: el recurso es el propio negocio
create temp table r2 as
  select pg_temp.como('purge_job', null,
    $$select public.marcar_borrado_reaplicado('00000000-0000-0000-0000-0000000106a2', 'tenants',
        '00000000-0000-0000-0000-0000000106a2', 'restauracion de backup')::text$$) as id;
select is((select entity || '|' || entity_id::text from public.audit_log where id = (select id::uuid from r2)),
  'tenants|00000000-0000-0000-0000-0000000106a2', 'marca la purga de un negocio');  -- 12
select is(pg_temp.como('purge_job', null,
  $$select public.marcar_borrado_reaplicado('00000000-0000-0000-0000-0000000106a2', 'tenants',
      '00000000-0000-0000-0000-0000000106a2', 'x')::text$$), (select id from r2), 'la purga también es idempotente');  -- 13
select is(pg_temp.como('purge_job', null,
  $$select public.marcar_borrado_reaplicado('00000000-0000-0000-0000-0000000106a2', 'end_customers',
      '00000000-0000-0000-0000-0000000106c2', 'x')::text$$) ~ '^[0-9a-f-]{36}$', true,
  'otra persona del mismo negocio se marca aparte');  -- 14

-- Entradas inválidas o vacías: 22023, sin fila
select is(pg_temp.como('purge_job', null, $$select public.marcar_borrado_reaplicado(null, 'tenants',
  '00000000-0000-0000-0000-0000000106a1', 'x')::text$$), 'err 22023', 'negocio nulo');  -- 15
select is(pg_temp.como('purge_job', null, $$select public.marcar_borrado_reaplicado(
  '00000000-0000-0000-0000-0000000106a1', null, '00000000-0000-0000-0000-0000000106c1', 'x')::text$$),
  'err 22023', 'recurso nulo');  -- 16
select is(pg_temp.como('purge_job', null, $$select public.marcar_borrado_reaplicado(
  '00000000-0000-0000-0000-0000000106a1', 'end_customers', null, 'x')::text$$), 'err 22023', 'id de recurso nulo');  -- 17
select is(pg_temp.como('purge_job', null, $$select public.marcar_borrado_reaplicado(
  '00000000-0000-0000-0000-0000000106a1', 'end_customers', '00000000-0000-0000-0000-0000000106c1', null)::text$$),
  'err 22023', 'motivo nulo');  -- 18
select is(pg_temp.como('purge_job', null, $$select public.marcar_borrado_reaplicado(
  '00000000-0000-0000-0000-0000000106a1', 'end_customers', '00000000-0000-0000-0000-0000000106c1', '   ')::text$$),
  'err 22023', 'motivo en blanco');  -- 19
select is(pg_temp.como('purge_job', null, $$select public.marcar_borrado_reaplicado(
  '00000000-0000-0000-0000-0000000106a1', '', '00000000-0000-0000-0000-0000000106c1', 'x')::text$$),
  'err 22023', 'recurso vacío');  -- 20
select is(pg_temp.como('purge_job', null, $$select public.marcar_borrado_reaplicado(
  '00000000-0000-0000-0000-0000000106a1', 'bookings', '00000000-0000-0000-0000-0000000106c1', 'x')::text$$),
  'err 22023', 'recurso no soportado');  -- 21
select is(pg_temp.como('purge_job', null, $$select public.marcar_borrado_reaplicado(
  '00000000-0000-0000-0000-0000000106a1', 'tenants', '00000000-0000-0000-0000-0000000106a2', 'x')::text$$),
  'err 22023', 'el recurso de un negocio purgado debe ser el propio negocio');  -- 22

-- Inexistentes: P0002, sin fila
select is(pg_temp.como('purge_job', null, $$select public.marcar_borrado_reaplicado(
  '00000000-0000-0000-0000-0000000106ff', 'tenants', '00000000-0000-0000-0000-0000000106ff', 'x')::text$$),
  'err P0002', 'negocio inexistente');  -- 23
select is(pg_temp.como('purge_job', null, $$select public.marcar_borrado_reaplicado(
  '00000000-0000-0000-0000-0000000106a1', 'end_customers', '00000000-0000-0000-0000-0000000106ff', 'x')::text$$),
  'err P0002', 'recurso inexistente');  -- 24
select is(pg_temp.como('purge_job', null, $$select public.marcar_borrado_reaplicado(
  '00000000-0000-0000-0000-0000000106a1', 'end_customers', '00000000-0000-0000-0000-0000000106c2', 'x')::text$$),
  'err P0002', 'una persona de otro negocio no se marca en este');  -- 25
select is((select count(*) from public.audit_log where action = 'reaplicado'), 3::bigint,
  'ningún rechazo dejó una fila');  -- 26

-- Valores en el borde: el motivo se recorta a 200 caracteres y se le quitan los espacios de los extremos
create temp table r3 as
  select pg_temp.como('purge_job', null,
    format($$select public.marcar_borrado_reaplicado('00000000-0000-0000-0000-0000000106a1', 'tenants',
        '00000000-0000-0000-0000-0000000106a1', %L)::text$$, '  ' || repeat('m', 300) || '  ')) as id;
select is((select length(metadata ->> 'motivo') from public.audit_log where id = (select id::uuid from r3)), 200,
  'el motivo se recorta a 200');  -- 27
select is((select metadata ->> 'motivo' from public.audit_log where id = (select id::uuid from r3)),
  repeat('m', 200), 'sin espacios en los extremos');  -- 28

-- El contexto de negocio de la sesión se restituye
select is(pg_temp.como('purge_job', '00000000-0000-0000-0000-0000000106a2',
  $$select public.marcar_borrado_reaplicado('00000000-0000-0000-0000-0000000106a1', 'end_customers',
      '00000000-0000-0000-0000-0000000106c1', 'x')::text || '|' || current_setting('app.current_tenant_id')$$),
  (select id from r1) || '|00000000-0000-0000-0000-0000000106a2', 'el contexto previo queda como estaba');  -- 29

-- audit_log sigue siendo solo-agregar: ni purge_job ni el dueño editan las filas marcadas
select is(pg_temp.como('purge_job', null, $$update public.audit_log set action = 'otra' where action = 'reaplicado'$$),
  'err 42501', 'purge_job no edita audit_log');  -- 30
select is(pg_temp.como('purge_job', null, $$delete from public.audit_log where action = 'reaplicado'$$),
  'err 42501', 'purge_job no borra de audit_log');  -- 31
select throws_ok($$update public.audit_log set action = 'otra' where action = 'reaplicado'$$, '42501', null,
  'ni el dueño edita una fila marcada');  -- 32

-- La cadena de hashes sigue íntegra y el índice único impide duplicar a mano
select is(public.verify_audit_chain('00000000-0000-0000-0000-0000000106a1'), null::uuid, 'la cadena sigue íntegra');  -- 33
select throws_ok($$insert into public.audit_log (tenant_id, actor_type, action, entity, entity_id)
  values ('00000000-0000-0000-0000-0000000106a1', 'system', 'reaplicado', 'end_customers',
          '00000000-0000-0000-0000-0000000106c1')$$, '23505', null, 'el índice único impide una segunda fila marcada');  -- 34

select * from finish();
rollback;
