-- cuenta_tiene_otro_negocio: rechazo transitorio del alta de una cuenta que ya está en otro negocio. La RLS impide ver
-- las filas de otros negocios, así que la consulta va por una función definer con la capacidad `resolucion`.
begin;
select plan(11);

-- el rol de la prueba tiene que poder asumir dashboard_service (como en turnos_107)
do $$
begin
  execute 'grant dashboard_service to current_user with inherit false, set true';
end
$$;

select has_function('public', 'cuenta_tiene_otro_negocio', array['uuid', 'uuid'], 'la función existe');  -- 1
select is((select prosecdef from pg_proc where oid = 'public.cuenta_tiene_otro_negocio(uuid, uuid)'::regprocedure),
  true, 'es SECURITY DEFINER');  -- 2
select ok((select 'application_name=cruza_negocios:resolucion' = any (proconfig)
             from pg_proc where oid = 'public.cuenta_tiene_otro_negocio(uuid, uuid)'::regprocedure),
  'declara la capacidad resolucion');  -- 3
select is_empty(  -- 4
  $$select r from unnest(array['platform_admin_readonly', 'bot_service', 'purge_job', 'scheduler_job',
                               'web_reservas', 'enviador', 'anon', 'authenticated', 'service_role']) r
     where has_function_privilege(r, 'public.cuenta_tiene_otro_negocio(uuid, uuid)', 'EXECUTE')$$,
  'solo dashboard_service y platform_admin la ejecutan');

insert into auth.users (id) values ('00000000-0000-0000-0000-0000000080c1'), ('00000000-0000-0000-0000-0000000080c2');
insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000080a1', 'A', 'cuenta-otro-a'),
  ('00000000-0000-0000-0000-0000000080a2', 'B', 'cuenta-otro-b');
insert into public.tenant_users (tenant_id, auth_user_id, is_owner) values
  ('00000000-0000-0000-0000-0000000080a1', '00000000-0000-0000-0000-0000000080c1', true);

select is(public.cuenta_tiene_otro_negocio('00000000-0000-0000-0000-0000000080c1', '00000000-0000-0000-0000-0000000080a2'),
  true, 'la cuenta de A tiene otro negocio visto desde B');  -- 5
select is(public.cuenta_tiene_otro_negocio('00000000-0000-0000-0000-0000000080c1', '00000000-0000-0000-0000-0000000080a1'),
  false, 'su propio negocio no cuenta como otro');  -- 6
select is(public.cuenta_tiene_otro_negocio('00000000-0000-0000-0000-0000000080c2', '00000000-0000-0000-0000-0000000080a2'),
  false, 'una cuenta sin filas no tiene otro negocio');  -- 7
select throws_ok(  -- 8
  $$select public.cuenta_tiene_otro_negocio(null, '00000000-0000-0000-0000-0000000080a2')$$, '22004', null,
  'la cuenta es obligatoria');

-- con el rol real y el contexto de B, la RLS no deja ver la fila de A, pero la función sí. Las consultas corren con el
-- rol real (que no puede usar las funciones de pgTAP): se guardan los resultados y se comprueban después de volver.
set local role dashboard_service;
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000080a2', true);
select set_config('test.filas_visibles',
         (select count(*) from public.tenant_users where auth_user_id = '00000000-0000-0000-0000-0000000080c1')::text, true),
       set_config('test.respuesta',
         public.cuenta_tiene_otro_negocio('00000000-0000-0000-0000-0000000080c1',
                                          '00000000-0000-0000-0000-0000000080a2')::text, true);
reset role;
select is(current_setting('test.filas_visibles'), '0',
  'dashboard_service con el contexto de B no ve las filas de A');  -- 9
select is(current_setting('test.respuesta'), 'true',
  'dashboard_service igual obtiene la respuesta (definer con capacidad)');  -- 10
select is(
  (select count(*) from pg_locks where locktype = 'advisory' and pid = pg_backend_pid()),
  2::bigint, 'toma un lock de transacción por cada cuenta consultada (dos cuentas distintas)');  -- 11

select * from finish();
rollback;
