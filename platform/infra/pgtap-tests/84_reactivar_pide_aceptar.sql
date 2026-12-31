-- Reactivar a quien estaba de baja deja la pertenencia pendiente de aceptar, la reactive quien la reactive: no cuenta
-- como owner ni recibe avisos hasta que la persona acepta, y los demás negocios no cambian (ARCHITECTURE.md §2.9).
begin;
select plan(19);

insert into auth.users (id, email) values
  ('00000000-0000-0000-0000-0000000084a1', 'duena-84@prueba.invalid'),
  ('00000000-0000-0000-0000-0000000084a2', 'persona-84@prueba.invalid'),
  ('00000000-0000-0000-0000-0000000084a3', 'sin-confirmar-84@prueba.invalid');
insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000084f1', 'A', 'reactivar-84-a'),
  ('00000000-0000-0000-0000-0000000084f2', 'B', 'reactivar-84-b');
-- En A: la dueña (b1), la persona, también owner (b2), y una invitación dada de baja sin aceptar (b3). En B: la persona
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, aceptada_at) values
  ('00000000-0000-0000-0000-0000000084b1', '00000000-0000-0000-0000-0000000084f1',
   '00000000-0000-0000-0000-0000000084a1', true, now()),
  ('00000000-0000-0000-0000-0000000084b2', '00000000-0000-0000-0000-0000000084f1',
   '00000000-0000-0000-0000-0000000084a2', true, now()),
  ('00000000-0000-0000-0000-0000000084b3', '00000000-0000-0000-0000-0000000084f1',
   '00000000-0000-0000-0000-0000000084a3', false, null),
  ('00000000-0000-0000-0000-0000000084b4', '00000000-0000-0000-0000-0000000084f2',
   '00000000-0000-0000-0000-0000000084a2', true, now());
update public.tenant_users set is_active = false
 where id in ('00000000-0000-0000-0000-0000000084b2', '00000000-0000-0000-0000-0000000084b3');

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['anon', 'dashboard_service', 'platform_admin'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

-- Ejecuta p_sql como p_rol con el negocio p_ctx ('' = sin contexto): 'ok <filas>' o 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_ctx text, p_sql text) returns text language plpgsql as $$
declare
  v text;
  v_filas bigint;
begin
  perform set_config('app.current_tenant_id', p_ctx, true);
  execute format('set role %I', p_rol);
  begin
    execute p_sql;
    get diagnostics v_filas = row_count;
    v := 'ok ' || v_filas;
  exception when others then
    v := 'err ' || sqlstate;
  end;
  reset role;
  perform set_config('app.current_tenant_id', '', true);
  return v;
end
$$;

create function pg_temp.reactivar() returns text language sql immutable as $$
  select $q$update public.tenant_users set is_active = true where id = '00000000-0000-0000-0000-0000000084b2'$q$
$$;

select is(pg_temp.como('anon', '00000000-0000-0000-0000-0000000084f1', pg_temp.reactivar()), 'err 42501',
  'anon no puede reactivar');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000084f2', pg_temp.reactivar()), 'ok 0',
  'el panel de otro negocio no la reactiva');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000084f1', pg_temp.reactivar()), 'ok 1',
  'el panel de su negocio la reactiva');
select ok((select is_active and aceptada_at is null and identidad_congelada from public.tenant_users
            where id = '00000000-0000-0000-0000-0000000084b2'),
  'reactivada: activa, pendiente de aceptar y con la identidad congelada');
select ok((select is_active and aceptada_at is not null from public.tenant_users
            where id = '00000000-0000-0000-0000-0000000084b4'),
  'su pertenencia a otro negocio no cambia');
select is(public.avisos_negocio_destinatarios_email('00000000-0000-0000-0000-0000000084f1'), 1,
  'hasta aceptar no recibe avisos');
select throws_ok(
  $$update public.tenant_users set is_active = false where id = '00000000-0000-0000-0000-0000000084b1'$$,
  '23514', null, 'owner pendiente no cuenta: la última con acceso no se puede dar de baja');
select throws_ok(
  $$update public.tenant_users set is_owner = false where id = '00000000-0000-0000-0000-0000000084b1'$$,
  '23514', null, 'ni se le puede quitar el rol');

-- Acepta la persona y recién ahí cuenta
select set_config('app.current_actor_id', '00000000-0000-0000-0000-0000000084a2', true);
select is((select aceptada_ahora from public.aceptar_pertenencia('00000000-0000-0000-0000-0000000084b2')), true,
  'la persona acepta');
select is(public.avisos_negocio_destinatarios_email('00000000-0000-0000-0000-0000000084f1'), 2,
  'aceptada vuelve a recibir avisos');

-- Una nueva baja: la invitación ya no se puede aceptar
update public.tenant_users set is_active = false where id = '00000000-0000-0000-0000-0000000084b2';
select is_empty($$select * from public.aceptar_pertenencia('00000000-0000-0000-0000-0000000084b2')$$,
  'dada de baja de nuevo no se acepta');

-- platform_admin reactiva con la misma regla
select is(pg_temp.como('platform_admin', '', pg_temp.reactivar()), 'ok 1', 'la plataforma la reactiva');
select ok((select is_active and aceptada_at is null from public.tenant_users
            where id = '00000000-0000-0000-0000-0000000084b2'),
  'reactivada por la plataforma: también pendiente');

-- Activar a quien ya estaba activo no toca su aceptación
update public.tenant_users set is_active = true where id = '00000000-0000-0000-0000-0000000084b1';
select ok((select aceptada_at is not null from public.tenant_users
            where id = '00000000-0000-0000-0000-0000000084b1'),
  'quien ya estaba activa sigue aceptada');

-- La que nunca había aceptado sigue pendiente, y confirmar la cuenta la acepta como a cualquier invitación
update public.tenant_users set is_active = true where id = '00000000-0000-0000-0000-0000000084b3';
select is((select aceptada_at from public.tenant_users where id = '00000000-0000-0000-0000-0000000084b3'), null,
  'nunca aceptada: sigue pendiente');
update auth.users set email_confirmed_at = now() where id = '00000000-0000-0000-0000-0000000084a3';
select ok((select aceptada_at is not null from public.tenant_users
            where id = '00000000-0000-0000-0000-0000000084b3'),
  'al confirmar la cuenta queda aceptada');

-- Aceptada con la cuenta sin confirmar y dada de baja antes: al reactivar vuelve a pendiente
update public.tenant_users set is_active = false where id = '00000000-0000-0000-0000-0000000084b3';
update public.tenant_users set is_active = true, aceptada_at = now()
 where id = '00000000-0000-0000-0000-0000000084b3';
select ok((select aceptada_at is null and identidad_congelada from public.tenant_users
            where id = '00000000-0000-0000-0000-0000000084b3'),
  'reactivar no admite una aceptación en la misma sentencia');

select ok(not has_function_privilege('dashboard_service', 'public.tenant_users_aceptacion_al_reactivar()', 'EXECUTE'),
  'el disparador no se llama a mano');
select ok(not has_function_privilege('anon', 'public.tenant_users_aceptacion_al_reactivar()', 'EXECUTE'),
  'ni anon');

select * from finish();
rollback;
