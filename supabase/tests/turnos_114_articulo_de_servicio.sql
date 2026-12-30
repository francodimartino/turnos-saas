-- Artículo de cada servicio (un, una, unos o unas) para escribir su nombre en una frase. Cubre la columna (not null,
-- 'un' por defecto), su CHECK, el aislamiento entre negocios con los roles del panel y de la web, y que anon y
-- authenticated no la alcanzan. Es solo un dato para mostrar: ningún permiso nuevo.
begin;
select plan(19);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['bot_service', 'dashboard_service', 'web_reservas'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

-- Ejecuta p_sql (una consulta o escritura que devuelve un único texto) con el rol p_rol y el contexto de negocio p_ctx
-- (nulo = sin contexto). Devuelve el texto, '<nada>' si no tocó filas o 'err <sqlstate>'. Siempre vuelve al rol.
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
  return coalesce(v_res, '<nada>');
end
$$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000113a1', 'A', 'articulo-a'),
  ('00000000-0000-0000-0000-0000000113a2', 'B', 'articulo-b');
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  ('00000000-0000-0000-0000-0000000113b1', '00000000-0000-0000-0000-0000000113a1', 'Corte', 30, 100),
  ('00000000-0000-0000-0000-0000000113b2', '00000000-0000-0000-0000-0000000113a2', 'Corte', 30, 100);

select col_not_null('public', 'services', 'article', 'services.article es obligatoria');
select col_has_default('public', 'services', 'article', 'services.article tiene valor por defecto');
select is(
  (select article from public.services where id = '00000000-0000-0000-0000-0000000113b1'),
  'un', 'sin decir nada, el artículo es un');
select lives_ok(
  $$update public.services set article = 'una' where id = '00000000-0000-0000-0000-0000000113b1'$$,
  'el artículo una se acepta');
select lives_ok(
  $$update public.services set article = 'unos' where id = '00000000-0000-0000-0000-0000000113b1'$$,
  'el artículo unos se acepta');
select lives_ok(
  $$update public.services set article = 'unas' where id = '00000000-0000-0000-0000-0000000113b1'$$,
  'el artículo unas se acepta');
select lives_ok(
  $$update public.services set article = 'un' where id = '00000000-0000-0000-0000-0000000113b1'$$,
  'el artículo un se acepta');
select throws_ok(
  $$update public.services set article = 'la' where id = '00000000-0000-0000-0000-0000000113b1'$$,
  '23514', null, 'otro valor lo rechaza el check');
select throws_ok(
  $$update public.services set article = null where id = '00000000-0000-0000-0000-0000000113b1'$$,
  '23502', null, 'null no se acepta');
update public.services set article = 'un' where id = '00000000-0000-0000-0000-0000000113b1';
update public.services set article = 'unas' where id = '00000000-0000-0000-0000-0000000113b2';

select is(
  pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000113a1',
    $$update public.services set article = 'una' where id = '00000000-0000-0000-0000-0000000113b1'
      returning article$$),
  'una', 'el panel cambia el artículo de un servicio de su negocio');
select is(
  pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000113a1',
    $$update public.services set article = 'unos' where id = '00000000-0000-0000-0000-0000000113b2'
      returning article$$),
  '<nada>', 'el panel no cambia el de otro negocio');
select is(
  (select article from public.services where id = '00000000-0000-0000-0000-0000000113b2'),
  'unas', 'el servicio ajeno queda como estaba');
select is(
  pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000113a1',
    $$select string_agg(article, ',') from public.services$$),
  'una', 'el panel lee solo el artículo de su negocio');
select is(
  pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000113a2',
    $$select string_agg(article, ',') from public.services$$),
  'unas', 'la web lee solo el artículo del negocio del contexto');
select is(
  pg_temp.como('web_reservas', null, $$select string_agg(article, ',') from public.services$$),
  '<nada>', 'sin contexto de negocio la web no lee ningún artículo');
select is(
  pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000113a1',
    $$update public.services set article = 'unos' returning article$$),
  'err 42501', 'la web no puede cambiar el artículo');
select is(
  pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000113a1',
    $$update public.services set article = 'unos' returning article$$),
  'err 42501', 'el bot no puede cambiar el artículo');
select ok(
  not has_column_privilege('anon', 'public.services', 'article', 'select'),
  'anon no lee el artículo');
select ok(
  not has_column_privilege('authenticated', 'public.services', 'article', 'select'),
  'authenticated no lee el artículo');

select * from finish();
rollback;
