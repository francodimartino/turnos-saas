-- end_customers.email_alias: el buzón de fondo con el que se cuentan los topes de reserva por persona. Misma regla que
-- el backend web: minúsculas, sin espacios, sin la +etiqueta en cualquier dominio y sin puntos solo en gmail.com
-- (googlemail.com cuenta como gmail.com). Es una columna generada: la mantiene la base al insertar y al actualizar el
-- email, con cualquier rol que escriba en end_customers y sin permisos de función; web_reservas la puede leer.
begin;
select plan(22);

do $$
declare v_rol text;
begin
  foreach v_rol in array array['web_reservas', 'dashboard_service', 'bot_service'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

-- Ejecuta p_sql (una consulta que devuelve un único texto) con el rol p_rol y el contexto de negocio p_ctx. Devuelve el
-- texto o 'err <sqlstate>'. Siempre vuelve al rol original.
create function pg_temp.como(p_rol text, p_ctx uuid, p_sql text) returns text
language plpgsql as $$
declare
  v_res text;
begin
  perform set_config('app.current_tenant_id', coalesce(p_ctx::text, ''), true);
  execute format('set role %I', p_rol);
  begin
    execute p_sql into v_res;
  exception when others then
    reset role;
    perform set_config('app.current_tenant_id', '', true);
    return 'err ' || sqlstate;
  end;
  reset role;
  perform set_config('app.current_tenant_id', '', true);
  return v_res;
end
$$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000108a1', 'A', 'alias-a'),
  ('00000000-0000-0000-0000-0000000108a2', 'B', 'alias-b');

-- Reglas, con el rol dueño: cada email y su buzón de fondo.
insert into public.end_customers (id, tenant_id, email) values
  ('00000000-0000-0000-0000-000000010801', '00000000-0000-0000-0000-0000000108a1', 'Ana.Perez@Gmail.com'),
  ('00000000-0000-0000-0000-000000010802', '00000000-0000-0000-0000-0000000108a1', 'ana.perez+1@gmail.com'),
  ('00000000-0000-0000-0000-000000010803', '00000000-0000-0000-0000-0000000108a1', 'a.n.a+x+y@googlemail.com'),
  ('00000000-0000-0000-0000-000000010804', '00000000-0000-0000-0000-0000000108a1', 'ana.perez@empresa.test'),
  ('00000000-0000-0000-0000-000000010805', '00000000-0000-0000-0000-0000000108a1', 'ana+1@empresa.test'),
  ('00000000-0000-0000-0000-000000010806', '00000000-0000-0000-0000-0000000108a1', ' ana @ Empresa.test '),
  ('00000000-0000-0000-0000-000000010807', '00000000-0000-0000-0000-0000000108a1', '+a@empresa.test'),
  ('00000000-0000-0000-0000-000000010808', '00000000-0000-0000-0000-0000000108a1', '..@gmail.com'),
  ('00000000-0000-0000-0000-000000010809', '00000000-0000-0000-0000-0000000108a1', 'sin-arroba'),
  ('00000000-0000-0000-0000-000000010810', '00000000-0000-0000-0000-0000000108a1', null);

select is((select email_alias from public.end_customers where id = '00000000-0000-0000-0000-000000010801'), 'anaperez@gmail.com', 'gmail: minúsculas y sin puntos');
select is((select email_alias from public.end_customers where id = '00000000-0000-0000-0000-000000010802'), 'anaperez@gmail.com', 'gmail: sin +etiqueta');
select is((select email_alias from public.end_customers where id = '00000000-0000-0000-0000-000000010803'), 'ana@gmail.com', 'googlemail cuenta como gmail.com');
select is((select email_alias from public.end_customers where id = '00000000-0000-0000-0000-000000010804'), 'ana.perez@empresa.test', 'otros dominios conservan los puntos');
select is((select email_alias from public.end_customers where id = '00000000-0000-0000-0000-000000010805'), 'ana@empresa.test', 'otros dominios: sin +etiqueta');
select is((select email_alias from public.end_customers where id = '00000000-0000-0000-0000-000000010806'), 'ana@empresa.test', 'sin espacios');
select is((select email_alias from public.end_customers where id = '00000000-0000-0000-0000-000000010807'), '+a@empresa.test', 'sin nombre tras descartar: se conserva el original');
select is((select email_alias from public.end_customers where id = '00000000-0000-0000-0000-000000010808'), '..@gmail.com', 'gmail sin nombre tras descartar: se conserva el original');
select is((select email_alias from public.end_customers where id = '00000000-0000-0000-0000-000000010809'), 'sin-arroba', 'sin arroba: el texto en minúsculas');
select is((select email_alias from public.end_customers where id = '00000000-0000-0000-0000-000000010810'), null, 'sin email, sin buzón');
select is((select email from public.end_customers where id = '00000000-0000-0000-0000-000000010802'), 'ana.perez+1@gmail.com', 'el email de la ficha no se toca');
select has_index('public', 'end_customers', 'end_customers_tenant_email_alias_idx', 'hay un índice por (negocio, buzón)');

-- Cada rol que escribe en end_customers inserta y actualiza sin permisos extra, y la columna se mantiene.
select is(
  pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000108a1',
    $$ with n as (insert into public.end_customers (id, tenant_id, email) values ('00000000-0000-0000-0000-000000010821', '00000000-0000-0000-0000-0000000108a1', 'Beto.Gomez+3@gmail.com') returning email_alias) select email_alias from n $$),
  'betogomez@gmail.com', 'web_reservas inserta y la columna se calcula');
select is(
  pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000108a1',
    $$ with n as (update public.end_customers set email = 'beto.otro@gmail.com' where id = '00000000-0000-0000-0000-000000010821' returning email_alias) select email_alias from n $$),
  'betootro@gmail.com', 'web_reservas actualiza el email y la columna sigue');
select is(
  pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000108a1',
    $$ select email_alias from public.end_customers where id = '00000000-0000-0000-0000-000000010801' $$),
  'anaperez@gmail.com', 'web_reservas lee la columna');
select is(
  pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000108a1',
    $$ select count(*)::text from public.end_customers where tenant_id = '00000000-0000-0000-0000-0000000108a1' and email_alias = 'anaperez@gmail.com' $$),
  '2', 'web_reservas cuenta por buzón: dos fichas del mismo buzón');
select is(
  pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000108a1',
    $$ update public.end_customers set email_alias = 'x' where id = '00000000-0000-0000-0000-000000010801' returning 'ok' $$),
  'err 42501', 'nadie escribe la columna a mano (es generada)');
select is(
  pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000108a1',
    $$ with n as (insert into public.end_customers (id, tenant_id, email) values ('00000000-0000-0000-0000-000000010822', '00000000-0000-0000-0000-0000000108a1', 'Carla+9@Gmail.com') returning email_alias) select email_alias from n $$),
  'carla@gmail.com', 'dashboard_service inserta y la columna se calcula');
select is(
  pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000108a1',
    $$ with n as (update public.end_customers set email = 'c.arla@gmail.com' where id = '00000000-0000-0000-0000-000000010822' returning email_alias) select email_alias from n $$),
  'carla@gmail.com', 'dashboard_service actualiza el email y la columna sigue');
select is(
  pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000108a1',
    $$ select email_alias from public.end_customers where id = '00000000-0000-0000-0000-000000010822' $$),
  'carla@gmail.com', 'dashboard_service lee la columna');
select is(
  pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000108a1',
    $$ with n as (insert into public.end_customers (id, tenant_id, phone) values ('00000000-0000-0000-0000-000000010823', '00000000-0000-0000-0000-0000000108a1', '+5491155550000') returning id) select id::text from n $$),
  '00000000-0000-0000-0000-000000010823', 'bot_service inserta una ficha sin email (la columna queda nula)');
select is(
  pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000108a1',
    $$ with n as (update public.end_customers set name = 'Dora' where id = '00000000-0000-0000-0000-000000010823' returning name) select name from n $$),
  'Dora', 'bot_service actualiza la ficha');

select * from finish();
rollback;
