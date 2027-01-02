-- Cada invitación se acepta por separado (§2.9): confirmar el email solo acepta cuando hay una sola pertenencia
-- vigente, y las
-- demás las encuentra y acepta la propia cuenta. Un negocio con la invitación pendiente sigue viendo solo el email con
-- el que invitó.
begin;
select plan(52);

-- d1: invitada por A y B sin confirmar. d2: invitada solo por A. d3: con A ya aceptada y B pendiente.
insert into auth.users (id, email) values
  ('00000000-0000-0000-0000-0000000120c1', 'invitada-120@ejemplo.invalid'),
  ('00000000-0000-0000-0000-0000000120c2', 'sola-120@ejemplo.invalid'),
  ('00000000-0000-0000-0000-0000000120c3', 'duena-120@ejemplo.invalid');
insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000120a1', 'A', 'cada-invitacion-a'),
  ('00000000-0000-0000-0000-0000000120a2', 'B', 'cada-invitacion-b');
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, aceptada_at) values
  ('00000000-0000-0000-0000-0000000120b1', '00000000-0000-0000-0000-0000000120a1', '00000000-0000-0000-0000-0000000120c1', false, null),
  ('00000000-0000-0000-0000-0000000120b2', '00000000-0000-0000-0000-0000000120a2', '00000000-0000-0000-0000-0000000120c1', false, null),
  ('00000000-0000-0000-0000-0000000120b3', '00000000-0000-0000-0000-0000000120a1', '00000000-0000-0000-0000-0000000120c2', false, null),
  ('00000000-0000-0000-0000-0000000120b4', '00000000-0000-0000-0000-0000000120a1', '00000000-0000-0000-0000-0000000120c3', true, '2026-01-02+00'),
  ('00000000-0000-0000-0000-0000000120b5', '00000000-0000-0000-0000-0000000120a2', '00000000-0000-0000-0000-0000000120c3', false, null);

create function pg_temp.aceptada(p_fila text) returns boolean language sql as
  $$select aceptada_at is not null from public.tenant_users where id = ('00000000-0000-0000-0000-0000000120' || p_fila)::uuid$$;
-- En plpgsql: el actor queda fijado antes de llamar a la función
create function pg_temp.pendientes(p_cuenta text) returns text language plpgsql as $$
begin
  perform set_config('app.current_actor_id', '00000000-0000-0000-0000-0000000120' || p_cuenta, true);
  return (select coalesce(string_agg(i.nombre, ',' order by i.nombre), '') from public.listar_invitaciones_de_cuenta() i);
end
$$;

update auth.users set email_confirmed_at = now() where id in
  ('00000000-0000-0000-0000-0000000120c1', '00000000-0000-0000-0000-0000000120c2', '00000000-0000-0000-0000-0000000120c3');

select is(pg_temp.aceptada('b1'), false, 'con dos invitaciones, confirmar no acepta la de A');  -- 1
select is(pg_temp.aceptada('b2'), false, 'ni la de B');  -- 2
select is(pg_temp.aceptada('b3'), true, 'con una sola pertenencia, confirmar la acepta');  -- 3
select is(pg_temp.aceptada('b5'), false, 'quien ya es parte de A no acepta sola la de B');  -- 4
select is(pg_temp.pendientes('c1'), 'A,B', 'la cuenta encuentra sus invitaciones pendientes');  -- 5
select is(pg_temp.pendientes('c3'), 'B', 'sin las ya aceptadas ni las de otra cuenta');  -- 6

select set_config('app.current_actor_id', '00000000-0000-0000-0000-0000000120c1', true);
select is((select aceptada_ahora from public.aceptar_pertenencia('00000000-0000-0000-0000-0000000120b1')), true,
  'la persona acepta la de A con su sesión');  -- 7
select is(pg_temp.aceptada('b2'), false, 'aceptar la de A no acepta la de B');  -- 8

update auth.users set email = 'cambiada-120@ejemplo.invalid' where id = '00000000-0000-0000-0000-0000000120c1';
select is(
  (select email from public.identidad_staff_de_tenant('00000000-0000-0000-0000-0000000120a2')
    where tenant_user_id = '00000000-0000-0000-0000-0000000120b2'),
  'invitada-120@ejemplo.invalid', 'B, con la invitación pendiente, sigue viendo el email con el que invitó');  -- 9
select is(
  (select email from public.identidad_staff_de_tenant('00000000-0000-0000-0000-0000000120a1')
    where tenant_user_id = '00000000-0000-0000-0000-0000000120b1'),
  'cambiada-120@ejemplo.invalid', 'A, que fue aceptado, ve el actual');  -- 10

update public.tenants set status = 'inactive', deactivated_at = now() where id = '00000000-0000-0000-0000-0000000120a2';
select is(pg_temp.pendientes('c1'), '', 'un negocio que no está activo no se ofrece');  -- 11

select set_config('app.current_actor_id', '', true);
select is((select count(*)::int from public.listar_invitaciones_de_cuenta()), 0, 'sin actor no hay nada');  -- 12
select ok(has_function_privilege('dashboard_service', 'public.listar_invitaciones_de_cuenta()', 'execute'),
  'el panel la puede ejecutar');  -- 13
select is_empty(
  $$select r from unnest(array['anon', 'authenticated', 'service_role', 'bot_service', 'web_reservas', 'enviador']) r
     where has_function_privilege(r, 'public.listar_invitaciones_de_cuenta()', 'execute')$$,
  'ningún otro rol la ejecuta');  -- 14
select ok(has_column_privilege('dashboard_service', 'public.tenant_users', 'pending_invite_email', 'INSERT'),
  'el panel puede guardar el email de una invitación sin cuenta');  -- 15

-- Lo dado de baja no cuenta. d4: pendiente en A y desactivada en B. d5: pendiente en A y en un negocio dado de baja.
-- d6: solo una desactivada. d7: pendiente en A y en un negocio suspendido.
insert into auth.users (id, email)
  select ('00000000-0000-0000-0000-0000000120c' || n)::uuid, 'baja' || n || '-120@ejemplo.invalid'
    from generate_series(4, 7) n;
insert into public.tenants (id, name, slug, status, deactivated_at) values
  ('00000000-0000-0000-0000-0000000120a3', 'C', 'cada-invitacion-c', 'inactive', now()),
  ('00000000-0000-0000-0000-0000000120a4', 'D', 'cada-invitacion-d', 'suspended', null);
insert into public.tenant_users (id, tenant_id, auth_user_id, is_active)
  select ('00000000-0000-0000-0000-0000000120' || f)::uuid, ('00000000-0000-0000-0000-0000000120' || t)::uuid,
         ('00000000-0000-0000-0000-0000000120' || c)::uuid, activa
    from (values ('d1', 'a1', 'c4', true), ('d2', 'a2', 'c4', false), ('d3', 'a1', 'c5', true), ('d4', 'a3', 'c5', true),
                 ('d5', 'a1', 'c6', false), ('d6', 'a1', 'c7', true), ('d7', 'a4', 'c7', true)) v(f, t, c, activa);
update auth.users set email_confirmed_at = now() where id in
  ('00000000-0000-0000-0000-0000000120c4', '00000000-0000-0000-0000-0000000120c5',
   '00000000-0000-0000-0000-0000000120c6', '00000000-0000-0000-0000-0000000120c7');
select ok(pg_temp.aceptada('d1') and not pg_temp.aceptada('d2'),
  'con una vigente y una desactivada se acepta la vigente, y la desactivada no');  -- 16
select ok(pg_temp.aceptada('d3') and not pg_temp.aceptada('d4'),
  'un negocio dado de baja tampoco cuenta');  -- 17
select is(pg_temp.aceptada('d5'), false, 'una invitación dada de baja no se acepta sola');  -- 18
select ok(not pg_temp.aceptada('d6') and not pg_temp.aceptada('d7'),
  'un negocio suspendido no está dado de baja: con dos no se acepta ninguna');  -- 19

-- La policy de la invitación sin cuenta, con el rol del panel en el contexto de A
do $$
begin
  execute 'grant dashboard_service to current_user with inherit false, set true';
end
$$;
insert into auth.users (id, email) values ('00000000-0000-0000-0000-0000000120c8', 'policy-120@ejemplo.invalid');
create function pg_temp.alta(p_columnas text, p_valores text) returns text language plpgsql as $$
declare
  v_res text := 'ok';
begin
  perform set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000120a1', true);
  set role dashboard_service;
  begin
    execute format('insert into public.tenant_users (%s) values (%s)', p_columnas, p_valores);
  exception when others then
    v_res := 'err ' || sqlstate;
  end;
  reset role;
  return v_res;
end
$$;
select is(pg_temp.alta('tenant_id, pending_invite_email',
  $v$'00000000-0000-0000-0000-0000000120a1', 'sin-cuenta-120@ejemplo.invalid'$v$), 'ok',
  'sin cuenta, sin rol de owner y pendiente: entra');  -- 20
select is(pg_temp.alta('tenant_id, is_owner, pending_invite_email',
  $v$'00000000-0000-0000-0000-0000000120a1', true, 'owner-120@ejemplo.invalid'$v$), 'err 42501',
  'con is_owner no entra');  -- 21
select is(pg_temp.alta('tenant_id, aceptada_at, pending_invite_email',
  $v$'00000000-0000-0000-0000-0000000120a1', now(), 'ya-120@ejemplo.invalid'$v$), 'err 42501',
  'con aceptada_at no entra');  -- 22
select is(pg_temp.alta('tenant_id, pending_invite_email',
  $v$'00000000-0000-0000-0000-0000000120a2', 'ajeno-120@ejemplo.invalid'$v$), 'err 42501',
  'en otro negocio no entra');  -- 23
-- Con cuenta la fila es un alta común: el disparador anula el email antes de que la policy lo evalúe
-- Sin `select` suelto: el 'ok' que devuelve se contaría como una prueba más
do $$
begin
  perform pg_temp.alta('tenant_id, auth_user_id, pending_invite_email',
    $v$'00000000-0000-0000-0000-0000000120a1', '00000000-0000-0000-0000-0000000120c8', 'con-cuenta-120@ejemplo.invalid'$v$);
end
$$;
select ok((select pending_invite_email is null from public.tenant_users
            where auth_user_id = '00000000-0000-0000-0000-0000000120c8'),
  'con auth_user_id el email no se guarda');  -- 24

-- La cuenta con una fila en A bajo otro email acepta la invitación sin cuenta de su email actual
insert into auth.users (id, email, email_confirmed_at) values
  ('00000000-0000-0000-0000-0000000120c9', 'vieja9-120@ejemplo.invalid', now());
insert into public.tenant_users (id, tenant_id, auth_user_id) values ('00000000-0000-0000-0000-0000000120f1', '00000000-0000-0000-0000-0000000120a1', '00000000-0000-0000-0000-0000000120c9');
update auth.users set email = 'nueva9-120@ejemplo.invalid' where id = '00000000-0000-0000-0000-0000000120c9';
insert into auth.users (id, email) values ('00000000-0000-0000-0000-0000000120ca', 'sin-confirmar-120@ejemplo.invalid');
insert into public.tenant_users (id, tenant_id, pending_invite_email) values
  ('00000000-0000-0000-0000-0000000120f2', '00000000-0000-0000-0000-0000000120a1', 'NUEVA9-120@ejemplo.invalid'),
  ('00000000-0000-0000-0000-0000000120f3', '00000000-0000-0000-0000-0000000120a1', 'de-nadie-120@ejemplo.invalid'),
  ('00000000-0000-0000-0000-0000000120f4', '00000000-0000-0000-0000-0000000120a1', 'duena-120@ejemplo.invalid'),
  ('00000000-0000-0000-0000-0000000120f5', '00000000-0000-0000-0000-0000000120a1', 'sin-confirmar-120@ejemplo.invalid');

create function pg_temp.aceptar(p_cuenta text, p_fila text) returns int language plpgsql as $$
begin
  perform set_config('app.current_actor_id', '00000000-0000-0000-0000-0000000120' || p_cuenta, true);
  return (select count(*)::int from public.aceptar_pertenencia(('00000000-0000-0000-0000-0000000120' || p_fila)::uuid));
end
$$;
create function pg_temp.visto(p_fila text) returns text language sql as
  $$select email from public.identidad_staff_de_tenant('00000000-0000-0000-0000-0000000120a1')
     where tenant_user_id = ('00000000-0000-0000-0000-0000000120' || p_fila)::uuid$$;

select is(pg_temp.pendientes('c9'), 'A', 'con una más nueva para el email actual no ofrece también la anterior');  -- 25
select is(pg_temp.aceptar('c3', 'f3') + pg_temp.aceptar('c3', 'f2'), 0, 'con otro email no se acepta');  -- 26
select is(pg_temp.aceptar('c3', 'f4'), 0, 'quien ya es parte activa del negocio no acepta otra');  -- 27
select is(pg_temp.aceptar('ca', 'f5'), 0, 'sin el email confirmado no se acepta');  -- 28
-- Vale la última que el negocio mandó o reactivó: el id viejo no se acepta, y reactivar la vieja da vuelta la regla
insert into public.tenant_user_permissions (tenant_user_id, permission_key) values ('00000000-0000-0000-0000-0000000120f2', 'view_bookings');
select is(pg_temp.aceptar('c9', 'f1'), 0, 'con una más nueva, la anterior no se acepta por su id');
select ok(not pg_temp.aceptada('f1') and pg_temp.aceptar('c9', 'f1') = 0, 'y sigue pendiente');
update public.tenant_users set is_active = false where id = '00000000-0000-0000-0000-0000000120f1';
update public.tenant_users set is_active = true where id = '00000000-0000-0000-0000-0000000120f1';
select is(pg_temp.pendientes('c9'), 'A', 'reactivada la anterior, sigue habiendo una sola');
select is(pg_temp.aceptar('c9', 'f2'), 0, 'reactivada la anterior, la que no vale es la otra');
select ok(not pg_temp.aceptada('f2'), 'la otra sigue pendiente');
update public.tenant_users set invitada_at = now() where id = '00000000-0000-0000-0000-0000000120f2';
select is((select count(*)::int from public.tenant_user_permissions where tenant_user_id = '00000000-0000-0000-0000-0000000120f2'), 1,
  'la invitación nueva conserva sus permisos');
select ok(not has_function_privilege('dashboard_service', 'public.invitaciones_de_cuenta(uuid, text)', 'execute'),
  'el panel no puede preguntar cuál vale');

-- Confirmar el email tampoco acepta la que no vale
insert into auth.users (id, email) values ('00000000-0000-0000-0000-0000000120cb', 'tarde-120@ejemplo.invalid');
insert into public.tenant_users (id, tenant_id, auth_user_id) values ('00000000-0000-0000-0000-0000000120f6', '00000000-0000-0000-0000-0000000120a1', '00000000-0000-0000-0000-0000000120cb');
insert into public.tenant_users (id, tenant_id, pending_invite_email) values
  ('00000000-0000-0000-0000-0000000120f7', '00000000-0000-0000-0000-0000000120a1', 'tarde-120@ejemplo.invalid');
update auth.users set email_confirmed_at = now() where id = '00000000-0000-0000-0000-0000000120cb';
select ok(not pg_temp.aceptada('f6'), 'con una invitación más nueva a su email, confirmar no acepta la anterior');
select is(pg_temp.aceptar('cb', 'f6'), 0, 'ni con la sesión');
select is(pg_temp.aceptar('cb', 'f7'), 1, 'la nueva sí');

select is(pg_temp.aceptar('c9', 'f2'), 1, 'la cuenta acepta la invitación nueva');  -- 29
select ok(pg_temp.aceptada('f2') and not pg_temp.aceptada('f1'), 'queda aceptada la nueva y no la anterior');  -- 30
select ok((select auth_user_id is null from public.tenant_users where id = '00000000-0000-0000-0000-0000000120f1'),
  'la anterior queda sin cuenta');  -- 31
select is(pg_temp.visto('f1') || ' ' || pg_temp.visto('f2'),
  'vieja9-120@ejemplo.invalid nueva9-120@ejemplo.invalid', 'el negocio ve la anterior como antes');  -- 32
select is(pg_temp.pendientes('c9'), '', 'la anterior ya no se le ofrece');  -- 33
select is((select pending_invite_email from public.tenant_users
            where id = '00000000-0000-0000-0000-0000000120f1'),
  'vieja9-120@ejemplo.invalid', 'la anterior queda como invitación al email que el negocio veía');  -- 34

-- Quien tiene una fila de owner vuelve por ella: la invitación a su email nuevo no se acepta mientras la tenga
insert into auth.users (id, email, email_confirmed_at) values
  ('00000000-0000-0000-0000-0000000120ce', 'ex-duena-120@ejemplo.invalid', now());
insert into public.tenants (id, name, slug) values ('00000000-0000-0000-0000-0000000120a5', 'E', 'cada-invitacion-e');
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, aceptada_at) values
  (gen_random_uuid(), '00000000-0000-0000-0000-0000000120a5', '00000000-0000-0000-0000-0000000120c3', true, now()),
  ('00000000-0000-0000-0000-0000000120e1', '00000000-0000-0000-0000-0000000120a5',
   '00000000-0000-0000-0000-0000000120ce', true, now());
update public.tenant_users set is_active = false where id = '00000000-0000-0000-0000-0000000120e1';
update auth.users set email = 'nueva-ex-120@ejemplo.invalid' where id = '00000000-0000-0000-0000-0000000120ce';
insert into public.tenant_users (id, tenant_id, pending_invite_email) values
  ('00000000-0000-0000-0000-0000000120e2', '00000000-0000-0000-0000-0000000120a5', 'nueva-ex-120@ejemplo.invalid');
select is(pg_temp.pendientes('ce'), '', 'owner de baja: no se le ofrece nada de ese negocio');
select is(pg_temp.aceptar('ce', 'e2'), 0, 'ni acepta la invitación a su email nuevo');
update public.tenant_users set is_active = true where id = '00000000-0000-0000-0000-0000000120e1';
update public.tenant_users set invitada_at = now() where id = '00000000-0000-0000-0000-0000000120e2';
select is(pg_temp.pendientes('ce'), 'E', 'reactivado: el negocio aparece una vez');
select is(pg_temp.aceptar('ce', 'e2'), 0, 'la invitación nueva sigue sin aceptarse, aunque sea la última mandada');
select set_config('app.current_actor_id', '00000000-0000-0000-0000-0000000120ce', true);
select is((select tenant_user_id from public.listar_invitaciones_de_cuenta()),
  '00000000-0000-0000-0000-0000000120e1'::uuid, 'la que se ofrece es la fila de owner');
update public.tenant_users set is_owner = false where id = '00000000-0000-0000-0000-0000000120e1';
select is(pg_temp.aceptar('ce', 'e1'), 0, 'sin el rol de owner vuelve a valer la última mandada');
select is(pg_temp.aceptar('ce', 'e2'), 1, 'y la invitación nueva se acepta');
select ok((select auth_user_id is null and not is_owner from public.tenant_users
            where id = '00000000-0000-0000-0000-0000000120e1'), 'la fila anterior queda sin cuenta');

select * from finish();
rollback;
