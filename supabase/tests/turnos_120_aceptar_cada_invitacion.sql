-- Cada invitación se acepta por separado (§2.9): confirmar el email solo acepta cuando no hay otra pertenencia, y las
-- demás las encuentra y acepta la propia cuenta. Un negocio con la invitación pendiente sigue viendo solo el email con
-- el que invitó.
begin;
select plan(15);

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

select * from finish();
rollback;
