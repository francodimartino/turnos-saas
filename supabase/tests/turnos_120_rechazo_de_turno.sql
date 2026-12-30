-- Rechazo de un turno: la marca de cómo terminó (`bookings.cierre`), el motivo en `rechazos_turno` (privilegios justos,
-- aislamiento entre negocios) y su borrado al anonimizar la ficha, reaplicar el borrado y purgar el negocio.
begin;
select plan(25);

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000117a1', 'A', 'rechazo-a'),
  ('00000000-0000-0000-0000-0000000117a2', 'B', 'rechazo-b');

create function pg_temp.negocio(p_sufijo text) returns void language plpgsql as $$
declare
  t uuid := ('00000000-0000-0000-0000-0000000117a' || p_sufijo)::uuid;
begin
  perform set_config('app.current_tenant_id', t::text, true);
  insert into public.services (id, tenant_id, name, duration_minutes, price)
    values (('00000000-0000-0000-0000-0000000117b' || p_sufijo)::uuid, t, 'Corte', 30, 100);
  insert into public.professionals (id, tenant_id, name)
    values (('00000000-0000-0000-0000-0000000117c' || p_sufijo)::uuid, t, 'Ana');
  insert into public.end_customers (id, tenant_id, name)
    values (('00000000-0000-0000-0000-0000000117d' || p_sufijo)::uuid, t, 'Cliente');
end $$;

-- Un turno 'pending' del negocio `p_sufijo`, a `p_dias` días; `p_vencido` deja el plazo cumplido.
create function pg_temp.turno(p_id text, p_sufijo text, p_dias int, p_vencido boolean) returns void
language plpgsql as $$
declare
  t uuid := ('00000000-0000-0000-0000-0000000117a' || p_sufijo)::uuid;
begin
  perform set_config('app.current_tenant_id', t::text, true);
  insert into public.bookings
    (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status, pending_expires_at)
  values (('00000000-0000-0000-0000-000000117' || p_id)::uuid, t,
          ('00000000-0000-0000-0000-0000000117d' || p_sufijo)::uuid,
          ('00000000-0000-0000-0000-0000000117b' || p_sufijo)::uuid,
          ('00000000-0000-0000-0000-0000000117c' || p_sufijo)::uuid,
          tstzrange(now() + make_interval(days => p_dias), now() + make_interval(days => p_dias, mins => 30)),
          'pending', case when p_vencido then now() - interval '1 minute' else now() + interval '1 day' end);
end $$;

select pg_temp.negocio('1');
select pg_temp.negocio('2');
select pg_temp.turno('001', '1', 1, false);  -- se rechaza
select pg_temp.turno('002', '1', 2, true);   -- vence
select pg_temp.turno('003', '1', 3, false);  -- se cancela
select pg_temp.turno('004', '2', 1, false);  -- del otro negocio, rechazado

select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000117a1', true);
update public.bookings set status = 'cancelled', cierre = 'rechazado' where id = '00000000-0000-0000-0000-000000117001';
update public.bookings set status = 'cancelled' where id = '00000000-0000-0000-0000-000000117002';
update public.bookings set status = 'cancelled' where id = '00000000-0000-0000-0000-000000117003';

select is((select cierre from public.bookings where id = '00000000-0000-0000-0000-000000117001'), 'rechazado',
  'el rechazo queda marcado');
select is((select cierre from public.bookings where id = '00000000-0000-0000-0000-000000117002'), 'vencido',
  'cancelar un pendiente con el plazo cumplido lo marca vencido');
select is((select cierre from public.bookings where id = '00000000-0000-0000-0000-000000117003'), null,
  'una cancelación común no lleva marca');
select throws_ok(
  $$update public.bookings set cierre = 'otro' where id = '00000000-0000-0000-0000-000000117001'$$,
  '23514', null, 'la marca solo admite rechazado y vencido');

select ok(not has_table_privilege('bot_service', 'public.rechazos_turno', 'select, insert, update, delete'),
  'el bot no accede al motivo');
select ok(has_column_privilege('dashboard_service', 'public.rechazos_turno', 'motivo', 'insert'),
  'el panel inserta el motivo');
select ok(not has_table_privilege('dashboard_service', 'public.rechazos_turno', 'select, update, delete'),
  'el panel no lo lee, cambia ni borra');
select ok(has_table_privilege('web_reservas', 'public.rechazos_turno', 'select')
  and not has_table_privilege('web_reservas', 'public.rechazos_turno', 'insert, update, delete'),
  'la web solo lo lee');
select ok(not has_table_privilege('enviador', 'public.rechazos_turno', 'select, insert, update, delete')
  and has_function_privilege('enviador', 'public.motivo_rechazo_outbox(uuid)', 'execute'),
  'el enviador no lee la tabla: solo pide el motivo por la función');
select ok(not has_table_privilege('platform_admin_readonly', 'public.rechazos_turno', 'select'),
  'la lectura de soporte no lo ve');
select ok((select relrowsecurity and relforcerowsecurity from pg_class where oid = 'public.rechazos_turno'::regclass),
  'RLS forzada');

insert into public.rechazos_turno (booking_id, tenant_id, motivo) values
  ('00000000-0000-0000-0000-000000117001', '00000000-0000-0000-0000-0000000117a1', 'no hay lugar');
select throws_ok(
  $$insert into public.rechazos_turno (booking_id, tenant_id, motivo) values
      ('00000000-0000-0000-0000-000000117003', '00000000-0000-0000-0000-0000000117a1', repeat('x', 201))$$,
  '23514', null, 'el largo máximo lo exige la base');
select throws_ok(
  $$insert into public.rechazos_turno (booking_id, tenant_id, motivo) values
      ('00000000-0000-0000-0000-000000117003', '00000000-0000-0000-0000-0000000117a2', 'ajeno')$$,
  null, null, 'no se escribe el motivo de un turno a nombre de otro negocio');
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000117a2', true);
update public.bookings set status = 'cancelled', cierre = 'rechazado' where id = '00000000-0000-0000-0000-000000117004';
insert into public.rechazos_turno (booking_id, tenant_id, motivo) values
  ('00000000-0000-0000-0000-000000117004', '00000000-0000-0000-0000-0000000117a2', 'del otro negocio');

-- Los motivos que ve el rol de la web con ese contexto de negocio ('' = sin contexto).
grant web_reservas to current_user with inherit false, set true;
create function pg_temp.visibles_por_la_web(p_ctx text) returns text language plpgsql as $$
declare
  v_motivos text;
begin
  set local role web_reservas;
  perform set_config('app.current_tenant_id', p_ctx, true);
  select coalesce(string_agg(r.motivo, ','), '-') into v_motivos from public.rechazos_turno r;
  reset role;
  return v_motivos;
end $$;
select is(pg_temp.visibles_por_la_web('00000000-0000-0000-0000-0000000117a2'), 'del otro negocio',
  'con el contexto de B solo se ven los motivos de B');
select is(pg_temp.visibles_por_la_web('00000000-0000-0000-0000-0000000117a1'), 'no hay lugar',
  'con el contexto de A solo se ven los motivos de A');
select is(pg_temp.visibles_por_la_web(''), '-', 'sin contexto no se ve nada');

-- El enviador obtiene el motivo solo por un aviso de rechazo pendiente del negocio del contexto.
insert into public.notification_outbox (id, tenant_id, end_customer_id, channel, template, params) values
  ('00000000-0000-0000-0000-0000000117f1', '00000000-0000-0000-0000-0000000117a1',
   '00000000-0000-0000-0000-0000000117d1', 'telegram', 'turno_rechazado',
   '{"booking_id": "00000000-0000-0000-0000-000000117001"}');
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000117a1', true);
select is(public.motivo_rechazo_outbox('00000000-0000-0000-0000-0000000117f1'), 'no hay lugar',
  'el aviso de rechazo pendiente lleva su motivo');
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000117a2', true);
select is(public.motivo_rechazo_outbox('00000000-0000-0000-0000-0000000117f1'), null,
  'otro negocio no lo obtiene');
select set_config('app.current_tenant_id', '', true);
select throws_ok($$select public.motivo_rechazo_outbox('00000000-0000-0000-0000-0000000117f1')$$,
  '42501', null, 'sin contexto de negocio no responde');

-- Anonimizar la ficha borra su motivo y no toca el de otro negocio.
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000117a1', true);
select lives_ok(
  $$select public.anonymize_end_customer_core('00000000-0000-0000-0000-0000000117d1', 'system', null)$$,
  'se anonimiza la ficha');
select is((select count(*) from public.rechazos_turno where tenant_id = '00000000-0000-0000-0000-0000000117a1'), 0::bigint, 'anonimizar borra el motivo');
select is((select count(*) from public.rechazos_turno where tenant_id = '00000000-0000-0000-0000-0000000117a2'), 1::bigint,
  'y no toca el del otro negocio');

-- Reaplicar el borrado tras restaurar una copia (que trae de vuelta el motivo) lo borra de nuevo.
insert into public.rechazos_turno (booking_id, tenant_id, motivo) values
  ('00000000-0000-0000-0000-000000117001', '00000000-0000-0000-0000-0000000117a1', 'restaurado');
select public.anonymize_end_customer_core('00000000-0000-0000-0000-0000000117d1', 'system', null);
select is((select count(*) from public.rechazos_turno where tenant_id = '00000000-0000-0000-0000-0000000117a1'), 0::bigint, 'reaplicar el borrado lo elimina');

-- Purgar el negocio B borra sus motivos.
update public.tenants set status = 'inactive', deactivated_at = now() - interval '100 days'
 where id = '00000000-0000-0000-0000-0000000117a2';
select lives_ok($$select public.purge_tenant_data('00000000-0000-0000-0000-0000000117a2')$$, 'se purga el negocio');
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000117a2', true);
select is((select count(*) from public.rechazos_turno where tenant_id = '00000000-0000-0000-0000-0000000117a2'), 0::bigint, 'purgar borra el motivo');

select * from finish();
rollback;
