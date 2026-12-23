-- Anticipación máxima de reserva (settings.booking_max_advance_days): entero 1..365, opcional (sin la clave rige el
-- default del dominio, que no se guarda). El trigger tenants_validar_settings rechaza con 23514 todo lo demás y sigue
-- validando las otras claves. Aislamiento entre dos negocios con los roles reales (dashboard_service y bot_service).
begin;
select plan(32);

select lives_ok($$ insert into public.tenants (id, name, slug, settings) values ('c0000000-0000-0000-0000-0000000b0101', 'M', 'mb101', '{"booking_max_advance_days": 1}') $$, 'booking_max_advance_days 1: válido');
select lives_ok($$ insert into public.tenants (id, name, slug, settings) values ('c0000000-0000-0000-0000-0000000b0102', 'M', 'mb102', '{"booking_max_advance_days": 90}') $$, 'booking_max_advance_days 90: válido');
select lives_ok($$ insert into public.tenants (id, name, slug, settings) values ('c0000000-0000-0000-0000-0000000b0103', 'M', 'mb103', '{"booking_max_advance_days": 365}') $$, 'booking_max_advance_days 365: válido');
select throws_ok($$ insert into public.tenants (id, name, slug, settings) values ('c0000000-0000-0000-0000-0000000b0104', 'M', 'mb104', '{"booking_max_advance_days": 0}') $$, '23514', null, 'booking_max_advance_days 0: rechazado');
select throws_ok($$ insert into public.tenants (id, name, slug, settings) values ('c0000000-0000-0000-0000-0000000b0105', 'M', 'mb105', '{"booking_max_advance_days": 366}') $$, '23514', null, 'booking_max_advance_days 366: rechazado');
select throws_ok($$ insert into public.tenants (id, name, slug, settings) values ('c0000000-0000-0000-0000-0000000b0106', 'M', 'mb106', '{"booking_max_advance_days": -1}') $$, '23514', null, 'booking_max_advance_days -1: rechazado');
select throws_ok($$ insert into public.tenants (id, name, slug, settings) values ('c0000000-0000-0000-0000-0000000b0107', 'M', 'mb107', '{"booking_max_advance_days": 1000}') $$, '23514', null, 'booking_max_advance_days 1000: rechazado');
select throws_ok($$ insert into public.tenants (id, name, slug, settings) values ('c0000000-0000-0000-0000-0000000b0108', 'M', 'mb108', '{"booking_max_advance_days": 30.5}') $$, '23514', null, 'booking_max_advance_days 30.5: rechazado');
select throws_ok($$ insert into public.tenants (id, name, slug, settings) values ('c0000000-0000-0000-0000-0000000b0109', 'M', 'mb109', '{"booking_max_advance_days": "90"}') $$, '23514', null, 'booking_max_advance_days 90: rechazado');
select throws_ok($$ insert into public.tenants (id, name, slug, settings) values ('c0000000-0000-0000-0000-0000000b0110', 'M', 'mb110', '{"booking_max_advance_days": null}') $$, '23514', null, 'booking_max_advance_days null: rechazado');
select throws_ok($$ insert into public.tenants (id, name, slug, settings) values ('c0000000-0000-0000-0000-0000000b0111', 'M', 'mb111', '{"booking_max_advance_days": true}') $$, '23514', null, 'booking_max_advance_days true: rechazado');
select throws_ok($$ insert into public.tenants (id, name, slug, settings) values ('c0000000-0000-0000-0000-0000000b0112', 'M', 'mb112', '{"booking_max_advance_days": [90]}') $$, '23514', null, 'booking_max_advance_days [90]: rechazado');
select throws_ok($$ insert into public.tenants (id, name, slug, settings) values ('c0000000-0000-0000-0000-0000000b0113', 'M', 'mb113', '{"booking_max_advance_days": {}}') $$, '23514', null, 'booking_max_advance_days {}: rechazado');
select lives_ok($$ insert into public.tenants (id, name, slug, settings) values ('c0000000-0000-0000-0000-0000000b0114', 'M', 'mb114', '{"booking_max_advance_days": 90.0}') $$, 'booking_max_advance_days 90.0: válido');
insert into public.tenants (id, name, slug, settings) values ('c0000000-0000-0000-0000-0000000b0200', 'M', 'mb200', '{"cancelacion_plazo_horas": 12}');
select throws_ok($$ update public.tenants set settings = settings || '{"booking_max_advance_days": 0}' where id = 'c0000000-0000-0000-0000-0000000b0200' $$, '23514', null, 'el UPDATE con 0 se rechaza');
select lives_ok($$ update public.tenants set settings = settings || '{"booking_max_advance_days": 120}' where id = 'c0000000-0000-0000-0000-0000000b0200' $$, 'el UPDATE con 120 se acepta');
select is((select settings from public.tenants where id = 'c0000000-0000-0000-0000-0000000b0200'), '{"cancelacion_plazo_horas": 12, "booking_max_advance_days": 120}'::jsonb, 'el UPDATE conserva las otras claves');
select throws_ok($$ update public.tenants set settings = settings || '{"booking_min_notice_minutes": 5000}' where id = 'c0000000-0000-0000-0000-0000000b0200' $$, '23514', null, 'las demás claves siguen validándose igual');
select lives_ok($$ insert into public.tenants (id, name, slug, settings) values ('c0000000-0000-0000-0000-0000000b0201', 'M', 'mb201', '{}') $$, 'sin la clave el negocio es válido');
select is((select settings from public.tenants where id = 'c0000000-0000-0000-0000-0000000b0201'), '{}'::jsonb, 'sin la clave no se guarda ningún default');

-- Aislamiento con roles reales.
do $$
declare v_rol text;
begin
  foreach v_rol in array array['bot_service', 'dashboard_service'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;
insert into public.tenants (id, name, slug, settings) values
  ('00000000-0000-0000-0000-00000000b1a1', 'A', 'mb-a', '{"booking_max_advance_days": 30}'),
  ('00000000-0000-0000-0000-00000000b1a2', 'B', 'mb-b', '{"booking_max_advance_days": 200}');
create function pg_temp.como(p_rol text, p_tenant text, p_sql text) returns text language plpgsql as $f$
declare v_n bigint;
begin
  execute format('set role %I', p_rol);
  perform set_config('app.current_tenant_id', coalesce(p_tenant, ''), true);
  begin
    execute p_sql;
    get diagnostics v_n = row_count;
    reset role;
    return 'ok ' || v_n;
  exception when others then
    reset role;
    return 'err ' || sqlstate;
  end;
end
$f$;
create function pg_temp.leer(p_rol text, p_tenant text) returns text language plpgsql as $f$
declare v_r text;
begin
  execute format('set role %I', p_rol);
  perform set_config('app.current_tenant_id', coalesce(p_tenant, ''), true);
  select string_agg(settings ->> 'booking_max_advance_days', ',' order by id) into v_r
    from public.tenants where id in ('00000000-0000-0000-0000-00000000b1a1', '00000000-0000-0000-0000-00000000b1a2');
  reset role;
  return coalesce(v_r, 'nada');
end
$f$;
select is(pg_temp.leer('dashboard_service', '00000000-0000-0000-0000-00000000b1a1'), '30', 'dashboard_service con contexto A ve solo lo de A');
select is(pg_temp.leer('dashboard_service', '00000000-0000-0000-0000-00000000b1a2'), '200', 'dashboard_service con contexto B ve solo lo de B');
select is(pg_temp.leer('dashboard_service', null), 'nada', 'dashboard_service sin contexto no ve nada');
select is(pg_temp.leer('bot_service', '00000000-0000-0000-0000-00000000b1a1'), '30', 'bot_service con contexto A ve solo lo de A');
select is(pg_temp.leer('bot_service', null), 'nada', 'bot_service sin contexto no ve nada');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-00000000b1a1', $$ update public.tenants set settings = settings || '{"booking_max_advance_days": 45}' where id = '00000000-0000-0000-0000-00000000b1a1' $$), 'ok 1', 'dashboard_service modifica lo de su negocio');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-00000000b1a1', $$ update public.tenants set settings = settings || '{"booking_max_advance_days": 45}' where id = '00000000-0000-0000-0000-00000000b1a2' $$), 'ok 0', 'dashboard_service no modifica lo de otro negocio');
select is(pg_temp.como('dashboard_service', null, $$ update public.tenants set settings = settings || '{"booking_max_advance_days": 45}' where id in ('00000000-0000-0000-0000-00000000b1a1', '00000000-0000-0000-0000-00000000b1a2') $$), 'ok 0', 'dashboard_service sin contexto no modifica nada');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-00000000b1a1', $$ update public.tenants set settings = settings || '{"booking_max_advance_days": 999}' where id = '00000000-0000-0000-0000-00000000b1a1' $$), 'err 23514', 'dashboard_service con un valor fuera de rango recibe check_violation');
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-00000000b1a1', $$ update public.tenants set settings = settings || '{"booking_max_advance_days": 45}' where id = '00000000-0000-0000-0000-00000000b1a1' $$), 'err 42501', 'bot_service no puede modificar settings');
select is((select settings ->> 'booking_max_advance_days' from public.tenants where id = '00000000-0000-0000-0000-00000000b1a2'), '200', 'lo de B quedó intacto');
select is((select settings ->> 'booking_max_advance_days' from public.tenants where id = '00000000-0000-0000-0000-00000000b1a1'), '45', 'lo de A quedó con el valor de su dueño');
select * from finish();
rollback;
