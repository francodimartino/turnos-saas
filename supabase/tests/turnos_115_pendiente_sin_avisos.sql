-- Una pertenencia sin aceptar (aceptada_at null) no recibe avisos del negocio ni cuenta como destinataria (§2.12).
begin;
select plan(7);

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000115a1', 'A', 'pendiente-avisos-a'),
  ('00000000-0000-0000-0000-0000000115a2', 'B', 'pendiente-avisos-b');
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000115a1', true);
-- b1: owner aceptado. b2: puede ver y aprobar turnos, sin aceptar.
insert into public.tenant_users (id, tenant_id, is_owner, pending_invite_email, aceptada_at) values
  ('00000000-0000-0000-0000-0000000115b1', '00000000-0000-0000-0000-0000000115a1', true, 'duenio@a.test', now()),
  ('00000000-0000-0000-0000-0000000115b2', '00000000-0000-0000-0000-0000000115a1', false, 'nuevo@a.test', null);
insert into public.tenant_user_permissions (tenant_id, tenant_user_id, permission_key) values
  ('00000000-0000-0000-0000-0000000115a1', '00000000-0000-0000-0000-0000000115b2', 'approve_bookings'),
  ('00000000-0000-0000-0000-0000000115a1', '00000000-0000-0000-0000-0000000115b2', 'view_bookings');
insert into public.notification_outbox (id, tenant_id, destino, template) values
  ('00000000-0000-0000-0000-0000000115f1', '00000000-0000-0000-0000-0000000115a1', 'negocio', 'aviso_negocio_reserva');

select is(
  public.avisos_negocio_destinatarios_email('00000000-0000-0000-0000-0000000115a1'), 1,
  'solo el owner aceptado cuenta como destinatario');
select is(
  (select string_agg(identificador, ',' order by identificador) from public.outbox_destinatarios(
    '00000000-0000-0000-0000-0000000115a1', '00000000-0000-0000-0000-0000000115f1')),
  'duenio@a.test', 'el aviso no va a la pertenencia sin aceptar');
select throws_ok(
  $$insert into public.avisos_negocio_config (tenant_id, tenant_user_id, recibe_avisos, canal_email) values
      ('00000000-0000-0000-0000-0000000115a1', '00000000-0000-0000-0000-0000000115b1', false, false)$$,
  '23514', null, 'la pendiente no alcanza para dejar al owner sin avisos');

update public.tenant_users set aceptada_at = now() where id = '00000000-0000-0000-0000-0000000115b2';
select is(
  public.avisos_negocio_destinatarios_email('00000000-0000-0000-0000-0000000115a1'), 2,
  'al aceptar pasa a contar');
select is(
  (select string_agg(identificador, ',' order by identificador) from public.outbox_destinatarios(
    '00000000-0000-0000-0000-0000000115a1', '00000000-0000-0000-0000-0000000115f1')),
  'duenio@a.test,nuevo@a.test', 'y a recibir');
select lives_ok(
  $$insert into public.avisos_negocio_config (tenant_id, tenant_user_id, recibe_avisos, canal_email) values
      ('00000000-0000-0000-0000-0000000115a1', '00000000-0000-0000-0000-0000000115b1', false, false)$$,
  'con la otra persona aceptada, el owner puede dejar de recibir');

-- Sin ningún owner aceptado no se exige destinatario: el alta de un negocio no se traba.
insert into public.tenant_users (id, tenant_id, is_owner, aceptada_at) values
  ('00000000-0000-0000-0000-0000000115b3', '00000000-0000-0000-0000-0000000115a2', true, null);
select lives_ok(
  $$insert into public.avisos_negocio_config (tenant_id, tenant_user_id, recibe_avisos, canal_email) values
      ('00000000-0000-0000-0000-0000000115a2', '00000000-0000-0000-0000-0000000115b3', false, false)$$,
  'un owner sin aceptar no activa la exigencia');

select * from finish();
rollback;
