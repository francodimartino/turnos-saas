-- Al confirmar su email, una cuenta nueva con una sola pertenencia la acepta (§2.9); con más de una no se acepta ninguna.
-- Una cuenta ya confirmada tampoco: las acepta ella misma.
begin;
select plan(8);

-- c1: nueva (sin confirmar). c2: otra nueva. c3: ya confirmada.
insert into auth.users (id, email, email_confirmed_at) values
  ('00000000-0000-0000-0000-0000000117c1', 'uno@ejemplo.invalid', null),
  ('00000000-0000-0000-0000-0000000117c2', 'dos@ejemplo.invalid', null),
  ('00000000-0000-0000-0000-0000000117c3', 'tres@ejemplo.invalid', '2026-01-01+00');
insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000117a1', 'A', 'confirma-email-a'),
  ('00000000-0000-0000-0000-0000000117a2', 'B', 'confirma-email-b'),
  ('00000000-0000-0000-0000-0000000117a3', 'C', 'confirma-email-c');
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, is_active, aceptada_at) values
  ('00000000-0000-0000-0000-0000000117b1', '00000000-0000-0000-0000-0000000117a1', '00000000-0000-0000-0000-0000000117c1', false, true, null),
  ('00000000-0000-0000-0000-0000000117b2', '00000000-0000-0000-0000-0000000117a2', '00000000-0000-0000-0000-0000000117c1', false, false, null),
  ('00000000-0000-0000-0000-0000000117b3', '00000000-0000-0000-0000-0000000117a3', '00000000-0000-0000-0000-0000000117c1', true, true, '2026-01-02+00'),
  ('00000000-0000-0000-0000-0000000117b4', '00000000-0000-0000-0000-0000000117a1', '00000000-0000-0000-0000-0000000117c2', false, true, null),
  ('00000000-0000-0000-0000-0000000117b5', '00000000-0000-0000-0000-0000000117a1', '00000000-0000-0000-0000-0000000117c3', false, true, null);

create function pg_temp.aceptada(p_fila text) returns boolean language sql as
  $$select aceptada_at is not null from public.tenant_users where id = ('00000000-0000-0000-0000-0000000117' || p_fila)::uuid$$;

update auth.users set raw_user_meta_data = '{"full_name": "Uno"}' where id = '00000000-0000-0000-0000-0000000117c1';
select is(pg_temp.aceptada('b1'), false, 'un cambio de la cuenta que no confirma el email no acepta nada');  -- 1

select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000117a3', true);
update auth.users set email_confirmed_at = now() where id = '00000000-0000-0000-0000-0000000117c1';
select is(current_setting('app.current_tenant_id'), '00000000-0000-0000-0000-0000000117a3',
  'el contexto de negocio de la transacción queda como estaba');  -- 2
select is(pg_temp.aceptada('b1'), false, 'con pertenencias en varios negocios, confirmar no acepta ninguna');  -- 3
select is(pg_temp.aceptada('b2'), false, 'tampoco la desactivada de otro negocio');  -- 4
select is(
  (select aceptada_at from public.tenant_users where id = '00000000-0000-0000-0000-0000000117b3'),
  '2026-01-02+00'::timestamptz, 'una pertenencia ya aceptada no cambia');  -- 5
select is(pg_temp.aceptada('b4'), false, 'no toca las invitaciones de otra cuenta');  -- 6

update auth.users set email_confirmed_at = now() where id = '00000000-0000-0000-0000-0000000117c3';
select is(pg_temp.aceptada('b5'), false, 'una cuenta que ya estaba confirmada tiene que aceptar ella');  -- 7

select ok(not has_function_privilege('dashboard_service', 'public.aceptar_pertenencias_al_confirmar_email()', 'execute'),
  'ningún rol de la aplicación ejecuta la función: solo la alcanza el disparador');  -- 8

select * from finish();
rollback;
