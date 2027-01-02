-- Retiro del Google Calendar al dar de baja a quien atiende (cuenta o perfil).
--
-- Qué prueba: la conexión sale de `tenant_integrations` en la misma transacción y el secret se conserva hasta el
-- cierre; entran al retiro solo los turnos futuros con evento (o confirmados sin id) del perfil dado de baja; un id
-- guardado tarde se suma y el de una conexión nueva no; reclamo, marcado, reprogramación y cierre; aislamiento entre
-- negocios; mínimo privilegio; y que la purga del negocio se lleva los retiros y sus secrets.
begin;
select plan(37);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['bot_service', 'dashboard_service', 'platform_admin', 'purge_job', 'scheduler_job',
                               'web_reservas', 'enviador'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

-- Ejecuta p_sql como p_rol con el tenant p_ctx ('' = sin contexto). Un select de un valor devuelve ese valor como
-- texto ('<null>' si es nulo); cualquier otra sentencia devuelve 'ok <filas>'. Un error devuelve 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_ctx text, p_sql text) returns text
language plpgsql as $$
declare
  v text;
  v_filas bigint;
begin
  execute format('set role %I', p_rol);
  perform set_config('app.current_tenant_id', coalesce(p_ctx, ''), true);
  begin
    if lower(left(ltrim(p_sql), 6)) = 'select' then
      execute p_sql into v;
      reset role;
      return coalesce(v, '<null>');
    end if;
    execute p_sql;
    get diagnostics v_filas = row_count;
    reset role;
    return 'ok ' || v_filas;
  exception when others then
    reset role;
    return 'err ' || sqlstate;
  end;
end
$$;

insert into auth.users (id, email) values ('00000000-0000-0000-0000-0000012500c1', 'uno.125@ejemplo.invalid'), ('00000000-0000-0000-0000-0000012500c2', 'dos.125@ejemplo.invalid');
insert into public.tenants (id, name, slug, status) values ('00000000-0000-0000-0000-0000012500a1', 'A', 'retiro-a', 'active'), ('00000000-0000-0000-0000-0000012500a2', 'B', 'retiro-b', 'active');
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, is_active, aceptada_at) values
  ('00000000-0000-0000-0000-0000012500d1', '00000000-0000-0000-0000-0000012500a1', '00000000-0000-0000-0000-0000012500c1', false, true, now()),
  ('00000000-0000-0000-0000-0000012500d2', '00000000-0000-0000-0000-0000012500a2', '00000000-0000-0000-0000-0000012500c2', false, true, now());
insert into public.professionals (id, tenant_id, name, tenant_user_id) values
  ('00000000-0000-0000-0000-0000012500b1', '00000000-0000-0000-0000-0000012500a1', 'Se da de baja', '00000000-0000-0000-0000-0000012500d1'),
  ('00000000-0000-0000-0000-0000012500b2', '00000000-0000-0000-0000-0000012500a1', 'Otro', null),
  ('00000000-0000-0000-0000-0000012500b3', '00000000-0000-0000-0000-0000012500a2', 'De otro negocio', '00000000-0000-0000-0000-0000012500d2');
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  ('00000000-0000-0000-0000-0000012500e1', '00000000-0000-0000-0000-0000012500a1', 'Corte A', 30, 100), ('00000000-0000-0000-0000-0000012500e2', '00000000-0000-0000-0000-0000012500a2', 'Corte B', 30, 100);
insert into public.end_customers (id, tenant_id, phone, name) values
  ('00000000-0000-0000-0000-0000012500c5', '00000000-0000-0000-0000-0000012500a1', '+5491100012501', 'Cliente A'), ('00000000-0000-0000-0000-0000012500c6', '00000000-0000-0000-0000-0000012500a2', '+5491100012502', 'Cliente B');
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                             google_calendar_event_id)
select v.id::uuid, v.t::uuid, v.c::uuid, v.s::uuid, v.p::uuid,
       tstzrange(now() + v.d, now() + v.d + interval '30 minutes'), v.estado, v.evento
  from (values
    ('00000000-0000-0000-0000-0000012500f1', '00000000-0000-0000-0000-0000012500a1', '00000000-0000-0000-0000-0000012500c5', '00000000-0000-0000-0000-0000012500e1', '00000000-0000-0000-0000-0000012500b1', interval '1 day', 'confirmed', 'evento-futuro'),
    ('00000000-0000-0000-0000-0000012500f2', '00000000-0000-0000-0000-0000012500a1', '00000000-0000-0000-0000-0000012500c5', '00000000-0000-0000-0000-0000012500e1', '00000000-0000-0000-0000-0000012500b1', interval '2 days', 'confirmed', null),
    ('00000000-0000-0000-0000-0000012500f3', '00000000-0000-0000-0000-0000012500a1', '00000000-0000-0000-0000-0000012500c5', '00000000-0000-0000-0000-0000012500e1', '00000000-0000-0000-0000-0000012500b1', interval '-2 days', 'confirmed', 'evento-pasado'),
    ('00000000-0000-0000-0000-0000012500f4', '00000000-0000-0000-0000-0000012500a1', '00000000-0000-0000-0000-0000012500c5', '00000000-0000-0000-0000-0000012500e1', '00000000-0000-0000-0000-0000012500b2', interval '1 day', 'confirmed', 'evento-de-otro'),
    ('00000000-0000-0000-0000-0000012500f5', '00000000-0000-0000-0000-0000012500a2', '00000000-0000-0000-0000-0000012500c6', '00000000-0000-0000-0000-0000012500e2', '00000000-0000-0000-0000-0000012500b3', interval '1 day', 'confirmed', 'evento-de-b')
  ) as v(id, t, c, s, p, d, estado, evento);
do $$
begin
  perform vault.create_secret('{"refresh_token":"r1"}', 'retiro-125-b1');
  perform vault.create_secret('{"refresh_token":"r2"}', 'retiro-125-b2');
  perform vault.create_secret('{"refresh_token":"r3"}', 'retiro-125-b3');
end
$$;
insert into public.tenant_integrations (tenant_id, integration_type, professional_id, secret_id)
select p.tenant_id, 'google_calendar', p.id, s.id
  from (values ('00000000-0000-0000-0000-0000012500b1', 'retiro-125-b1'), ('00000000-0000-0000-0000-0000012500b2', 'retiro-125-b2'), ('00000000-0000-0000-0000-0000012500b3', 'retiro-125-b3')) v(p, n)
  join public.professionals p on p.id = v.p::uuid
  join vault.secrets s on s.name = v.n;

-- Baja de la cuenta
update public.tenant_users set is_active = false where id = '00000000-0000-0000-0000-0000012500d1';
select is((select count(*) from public.tenant_integrations where professional_id = '00000000-0000-0000-0000-0000012500b1'), 0::bigint,
  'la baja de la cuenta saca la conexión del perfil vinculado');
select is((select count(*) from vault.secrets where name = 'retiro-125-b1'), 1::bigint, 'el secret se conserva');
select is((select count(*) from public.tenant_integrations where professional_id in ('00000000-0000-0000-0000-0000012500b2', '00000000-0000-0000-0000-0000012500b3')), 2::bigint,
  'las conexiones de otros perfiles y de otro negocio siguen');
select ok((select proximo_intento_at > now() + interval '1 minute' from public.calendar_retiros),
  'el retiro espera a las escrituras en vuelo');
select set_eq($$select event_id from public.calendar_retiro_eventos$$,
  array[replace('00000000-0000-0000-0000-0000012500f2', '-', ''), 'evento-futuro',
        substr(encode(sha256(convert_to(replace('00000000-0000-0000-0000-0000012500f1', '-', '') || ':evento-futuro', 'UTF8')), 'hex'), 1, 32)],
  'entran los eventos futuros del perfil (sin id, el determinístico; con id, también el derivado); ni pasados ni ajenos');
select is((select google_calendar_event_id from public.bookings where id = '00000000-0000-0000-0000-0000012500f1'), null,
  'el turno futuro queda sin id de evento');
select is((select google_calendar_event_id from public.bookings where id = '00000000-0000-0000-0000-0000012500f3'), 'evento-pasado',
  'el turno pasado no se toca');

-- Una sincronización en vuelo guarda su id después de la baja
update public.bookings set google_calendar_event_id = 'evento-tardio' where id = '00000000-0000-0000-0000-0000012500f2';
select ok(exists (select 1 from public.calendar_retiro_eventos where event_id = 'evento-tardio'),
  'un id guardado tarde se suma al retiro');

select throws_ok(
  $$insert into public.tenant_integrations (tenant_id, integration_type, professional_id)
    values ('00000000-0000-0000-0000-0000012500a1', 'google_calendar', '00000000-0000-0000-0000-0000012500b1')$$,
  '42501', null, 'con la cuenta de baja no se conecta un calendario en su perfil');
update public.tenant_users set is_active = true where id = '00000000-0000-0000-0000-0000012500d1';
select is((select count(*) from public.tenant_integrations where professional_id = '00000000-0000-0000-0000-0000012500b1'), 0::bigint,
  'reactivar no reconecta');

-- Mínimo privilegio
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000012500a1', 'select estado from public.calendar_retiros'), 'pendiente',
  'el panel consulta el estado del retiro');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000012500a2', 'select count(*) from public.calendar_retiros'), '0',
  'otro negocio no lo ve');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000012500a1', 'select secret_id from public.calendar_retiros'), 'err 42501',
  'el panel no lee el secret');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000012500a1', 'select * from public.reclamar_retiro_calendar(600)'), 'err 42501',
  'el panel no reclama retiros');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-0000012500a1', 'select count(*) from public.calendar_retiros'), 'err 42501',
  'el enviador no lee la tabla');

-- Reclamo y trabajo
update public.calendar_retiros set proximo_intento_at = now() - interval '1 second';
select is(pg_temp.como('enviador', '', 'select tenant_id from public.reclamar_retiro_calendar(600)'), trim('00000000-0000-0000-0000-0000012500a1'),
  'el enviador reclama sin contexto de negocio');
select is(pg_temp.como('enviador', '', 'select count(*) from public.reclamar_retiro_calendar(600)'), '0',
  'con el arriendo vigente nadie más lo toma');
create temp table r as select id from public.calendar_retiros;
grant select on r to enviador;
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-0000012500a1', 'select count(*) from public.eventos_retiro_calendar((select id from r), 1)'), '4',
  'quien tiene el reclamo lee los eventos');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-0000012500a2', 'select count(*) from public.eventos_retiro_calendar((select id from r), 1)'), '0',
  'con el contexto de otro negocio no se leen');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-0000012500a2', 'select public.marcar_evento_retirado((select id from r), 1, ''evento-futuro'')'),
  'false', 'otro negocio no marca');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-0000012500a1', 'select public.marcar_evento_retirado((select id from r), 0, ''evento-futuro'')'),
  'false', 'un reclamo viejo no marca');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-0000012500a1', 'select public.marcar_evento_retirado((select id from r), 1, ''evento-futuro'')'),
  'true', 'quien tiene el reclamo marca el borrado');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-0000012500a1', 'select public.retiro_calendar_permiso_en_uso((select id from r), 1)'),
  'false', 'sin otra conexión de la cuenta se puede revocar');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-0000012500a1', 'select public.reprogramar_retiro_calendar((select id from r), 1)'), 'true',
  'se reprograma');

-- Otro retiro pendiente de la misma cuenta, en otro negocio
insert into public.calendar_retiros (id, tenant_id, professional_id, cuenta, proximo_intento_at, vence_at)
values ('00000000-0000-0000-0000-0000012500e9', '00000000-0000-0000-0000-0000012500a2',
        '00000000-0000-0000-0000-0000012500b3', '00000000-0000-0000-0000-0000012500c1', now() + interval '1 hour',
        now() + interval '1 day');
insert into public.calendar_retiro_eventos (retiro_id, tenant_id, booking_id, event_id)
values ('00000000-0000-0000-0000-0000012500e9', '00000000-0000-0000-0000-0000012500a2',
        '00000000-0000-0000-0000-0000012500f5', 'evento-del-otro-retiro');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-0000012500a1', 'select public.retiro_calendar_permiso_en_uso((select id from r), 1)'),
  'true', 'otro retiro de la cuenta con eventos por borrar impide revocar');
delete from public.calendar_retiro_eventos where retiro_id = '00000000-0000-0000-0000-0000012500e9';
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-0000012500a1', 'select public.retiro_calendar_permiso_en_uso((select id from r), 1)'),
  'false', 'sin eventos por borrar ya no: de dos a la vez, uno revoca');
delete from public.calendar_retiros where id = '00000000-0000-0000-0000-0000012500e9';

-- Conexión nueva mientras el retiro sigue pendiente
insert into public.tenant_integrations (tenant_id, integration_type, professional_id)
values ('00000000-0000-0000-0000-0000012500a1', 'google_calendar', '00000000-0000-0000-0000-0000012500b1');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-0000012500a1', 'select public.retiro_calendar_permiso_en_uso((select id from r), 1)'),
  'true', 'con una conexión nueva no se revoca');
update public.bookings set google_calendar_event_id = replace('00000000-0000-0000-0000-0000012500f2', '-', '') where id = '00000000-0000-0000-0000-0000012500f2';
select ok(not exists (select 1 from public.calendar_retiro_eventos where event_id = replace('00000000-0000-0000-0000-0000012500f2', '-', '')),
  'el evento que escribe la conexión nueva sale del retiro');

-- Cierre
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-0000012500a2', 'select public.cerrar_retiro_calendar((select id from r), 1)'), '<null>',
  'otro negocio no cierra');
select is(pg_temp.como('enviador', '00000000-0000-0000-0000-0000012500a1', 'select public.cerrar_retiro_calendar((select id from r), 1)'), '2',
  'al cerrar devuelve de cuántos turnos pudo quedar un evento');
select results_eq($$select estado, eventos_sin_borrar from public.calendar_retiros$$,
  $$values ('vencido', 2)$$, 'queda registrado');
select is((select count(*) from vault.secrets where name = 'retiro-125-b1'), 0::bigint, 'el secret se borra al cerrar');
select is((select count(*) from public.tenant_integrations where professional_id = '00000000-0000-0000-0000-0000012500b1'), 1::bigint,
  'la conexión nueva no se toca');

-- Desactivar el perfil, y la purga del negocio
update public.professionals set is_active = false where id = '00000000-0000-0000-0000-0000012500b3';
select is((select count(*) from public.calendar_retiros where tenant_id = '00000000-0000-0000-0000-0000012500a2' and estado = 'pendiente'), 1::bigint,
  'desactivar el perfil también abre un retiro');
select is((select count(*) from vault.secrets where name = 'retiro-125-b3'), 1::bigint, 'con su secret');
update public.tenants set status = 'inactive' where id = '00000000-0000-0000-0000-0000012500a2';
update public.tenants set status = 'purging' where id = '00000000-0000-0000-0000-0000012500a2';
update public.tenants set status = 'purged' where id = '00000000-0000-0000-0000-0000012500a2';
select is((select count(*) from public.calendar_retiros where tenant_id = '00000000-0000-0000-0000-0000012500a2'), 0::bigint, 'la purga borra el retiro');
select is((select count(*) from vault.secrets where name = 'retiro-125-b3'), 0::bigint, 'y su secret');

select * from finish();
rollback;
