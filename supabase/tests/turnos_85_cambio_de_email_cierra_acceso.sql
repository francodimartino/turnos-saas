-- Cambiar el email de una ficha cierra el acceso de quien tenía el anterior: borra sus sesiones web, invalida los
-- códigos pendientes ligados a la ficha y quita el canal de email viejo. El email nuevo no entrega avisos hasta que
-- la persona lo verifique con un código. Cambiar otro campo, escribir el mismo email (aun con otras mayúsculas) o
-- pasar de nulo a un valor no tocan nada; la ficha de otro negocio u otra ficha del mismo negocio tampoco.
-- Se prueba con los roles reales (dashboard_service y web_reservas), sin superusuario.
begin;
select plan(24);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['bot_service', 'dashboard_service', 'web_reservas'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
  delete from vault.secrets where name = 'channel_user_hmac_key';
  perform vault.create_secret('clave-de-prueba-hmac', 'channel_user_hmac_key');
end
$$;

-- Ejecuta p_sql como p_rol con el tenant p_tenant; devuelve el resultado como texto o 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_tenant uuid, p_sql text) returns text
language plpgsql as $$
declare
  v_res text;
begin
  perform set_config('app.current_tenant_id', coalesce(p_tenant::text, ''), true);
  perform set_config('app.current_actor_id', '00000000-0000-0000-0000-0000000085f1', true);
  if p_rol is not null then
    execute format('set role %I', p_rol);
  end if;
  begin
    execute p_sql into v_res;
  exception when others then
    reset role;
    return 'err ' || sqlstate;
  end;
  reset role;
  return v_res;
end
$$;

-- Cuántas filas quedan de cada cosa para una ficha (como superusuario de la prueba: sin RLS).
create function pg_temp.sesiones(p_ficha uuid) returns bigint language sql as
  $$ select count(*) from public.sesiones_web where end_customer_id = p_ficha $$;
create function pg_temp.canales(p_ficha uuid, p_canal text) returns bigint language sql as
  $$ select count(*) from public.canales_cliente where end_customer_id = p_ficha and canal = p_canal $$;
create function pg_temp.codigos_vivos(p_ficha uuid) returns bigint language sql as
  $$ select count(*) from public.codigos_web where end_customer_id = p_ficha and usado_at is null $$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000085a1', 'A', 'email-cambio-a'),
  ('00000000-0000-0000-0000-0000000085b1', 'B', 'email-cambio-b');

-- 01 es la ficha que cambia de email; 02 es otra ficha del mismo negocio; 03 tiene Telegram verificado;
-- 04 es de otro negocio y tiene el MISMO email y estructura que la 01.
insert into public.end_customers (id, tenant_id, name, email) values
  ('00000000-0000-0000-0000-000000008501', '00000000-0000-0000-0000-0000000085a1', 'Uno', 'viejo@mail.com'),
  ('00000000-0000-0000-0000-000000008502', '00000000-0000-0000-0000-0000000085a1', 'Dos', 'otro@mail.com'),
  ('00000000-0000-0000-0000-000000008503', '00000000-0000-0000-0000-0000000085a1', 'Tres', 'tres@mail.com'),
  ('00000000-0000-0000-0000-000000008504', '00000000-0000-0000-0000-0000000085b1', 'Cuatro', 'viejo@mail.com'),
  ('00000000-0000-0000-0000-000000008505', '00000000-0000-0000-0000-0000000085a1', 'Cinco', null);

insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) values
  ('00000000-0000-0000-0000-0000000085a1', '00000000-0000-0000-0000-000000008501', 'email', 'viejo@mail.com', now()),
  ('00000000-0000-0000-0000-0000000085a1', '00000000-0000-0000-0000-000000008502', 'email', 'otro@mail.com', now()),
  ('00000000-0000-0000-0000-0000000085a1', '00000000-0000-0000-0000-000000008503', 'email', 'tres@mail.com', now()),
  ('00000000-0000-0000-0000-0000000085a1', '00000000-0000-0000-0000-000000008503', 'telegram', '85003', now()),
  ('00000000-0000-0000-0000-0000000085b1', '00000000-0000-0000-0000-000000008504', 'email', 'viejo@mail.com', now());

insert into public.sesiones_web (tenant_id, end_customer_id, token_hash, expira_at) values
  ('00000000-0000-0000-0000-0000000085a1', '00000000-0000-0000-0000-000000008501', repeat('1', 64), now() + interval '20 days'),
  ('00000000-0000-0000-0000-0000000085a1', '00000000-0000-0000-0000-000000008501', repeat('2', 64), now() + interval '10 days'),
  ('00000000-0000-0000-0000-0000000085a1', '00000000-0000-0000-0000-000000008502', repeat('3', 64), now() + interval '20 days'),
  ('00000000-0000-0000-0000-0000000085a1', '00000000-0000-0000-0000-000000008503', repeat('4', 64), now() + interval '20 days'),
  ('00000000-0000-0000-0000-0000000085b1', '00000000-0000-0000-0000-000000008504', repeat('5', 64), now() + interval '20 days');

-- códigos pendientes: dos de la ficha 01 (pedidos para el email viejo), uno de la 02, uno de la 04
insert into public.codigos_web (tenant_id, email_hash, codigo_hash, expira_at, end_customer_id) values
  ('00000000-0000-0000-0000-0000000085a1', repeat('a', 64), repeat('b', 64), now() + interval '5 minutes', '00000000-0000-0000-0000-000000008501'),
  ('00000000-0000-0000-0000-0000000085a1', repeat('a', 64), repeat('c', 64), now() + interval '5 minutes', '00000000-0000-0000-0000-000000008501'),
  ('00000000-0000-0000-0000-0000000085a1', repeat('d', 64), repeat('e', 64), now() + interval '5 minutes', '00000000-0000-0000-0000-000000008502'),
  ('00000000-0000-0000-0000-0000000085b1', repeat('a', 64), repeat('f', 64), now() + interval '5 minutes', '00000000-0000-0000-0000-000000008504');

-- Estructura: la función es definer, sin acceso para los roles de aplicación; el trigger apunta a la columna email
select has_trigger('public', 'end_customers', 'cierra_acceso_al_cambiar_email', 'existe el trigger del cambio de email');  -- 1
select ok(not has_function_privilege('dashboard_service', 'public.cerrar_acceso_de_ficha_con_email_cambiado()', 'EXECUTE')
          and not has_function_privilege('bot_service', 'public.cerrar_acceso_de_ficha_con_email_cambiado()', 'EXECUTE')
          and not has_function_privilege('web_reservas', 'public.cerrar_acceso_de_ficha_con_email_cambiado()', 'EXECUTE'),
  'ningún rol de aplicación ejecuta la función del trigger');  -- 2
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000085a1', 'select count(*) from public.sesiones_web'),
  'err 42501', 'el panel no lee sesiones_web: el trigger actúa por definer');  -- 3

-- Nada se toca si no hay un cambio real
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000085a1',
  $q$with u as (update public.end_customers set name = 'Uno B' where id = '00000000-0000-0000-0000-000000008501' returning 1) select count(*)::text from u$q$),
  '1', 'cambiar el nombre actualiza la ficha');  -- 4
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000085a1',
  $q$with u as (update public.end_customers set email = 'viejo@mail.com' where id = '00000000-0000-0000-0000-000000008501' returning 1) select count(*)::text from u$q$),
  '1', 'escribir el mismo email actualiza la fila');  -- 5
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000085a1',
  $q$with u as (update public.end_customers set email = 'VIEJO@Mail.com' where id = '00000000-0000-0000-0000-000000008501' returning 1) select count(*)::text from u$q$),
  '1', 'cambiar solo mayúsculas actualiza la fila');  -- 6
select is(pg_temp.sesiones('00000000-0000-0000-0000-000000008501') || '/' || pg_temp.canales('00000000-0000-0000-0000-000000008501', 'email')
          || '/' || pg_temp.codigos_vivos('00000000-0000-0000-0000-000000008501'),
  '2/1/2', 'sin cambio real de email la ficha conserva sesiones, canal y códigos');  -- 7
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000085a1',
  $q$with u as (update public.end_customers set email = 'nuevo5@mail.com' where id = '00000000-0000-0000-0000-000000008505' returning 1) select count(*)::text from u$q$),
  '1', 'poner un email a una ficha sin email funciona');  -- 8

-- El cambio real, hecho por el panel
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000085a1',
  $q$with u as (update public.end_customers set email = 'nuevo@mail.com' where id = '00000000-0000-0000-0000-000000008501' returning 1) select count(*)::text from u$q$),
  '1', 'el panel cambia el email de la ficha');  -- 9
select is(pg_temp.sesiones('00000000-0000-0000-0000-000000008501'), 0::bigint, 'se cerraron todas las sesiones de la ficha');  -- 10
select is(pg_temp.canales('00000000-0000-0000-0000-000000008501', 'email'), 0::bigint,
  'el canal de email viejo ya no existe: ni el viejo ni el nuevo reciben avisos hasta verificarse');  -- 11
select is(pg_temp.codigos_vivos('00000000-0000-0000-0000-000000008501'), 0::bigint,
  'los códigos pendientes ligados a la ficha quedaron usados: no sirven para entrar con el email nuevo');  -- 12
select is((select count(*) from public.codigos_web
            where tenant_id = '00000000-0000-0000-0000-0000000085a1' and email_hash = repeat('n', 64) and usado_at is null
              and expira_at > now()), 0::bigint,
  'no hay código vigente para el hash del email nuevo');  -- 13
select is((select email from public.end_customers where id = '00000000-0000-0000-0000-000000008501'), 'nuevo@mail.com',
  'el email nuevo queda como dato de la ficha, sin canal verificado');  -- 14

-- Lo demás no se toca
select is(pg_temp.sesiones('00000000-0000-0000-0000-000000008502') || '/' || pg_temp.canales('00000000-0000-0000-0000-000000008502', 'email')
          || '/' || pg_temp.codigos_vivos('00000000-0000-0000-0000-000000008502'),
  '1/1/1', 'otra ficha del mismo negocio conserva sesiones, canal y códigos');  -- 15
select is(pg_temp.sesiones('00000000-0000-0000-0000-000000008504') || '/' || pg_temp.canales('00000000-0000-0000-0000-000000008504', 'email')
          || '/' || pg_temp.codigos_vivos('00000000-0000-0000-0000-000000008504'),
  '1/1/1', 'la ficha de otro negocio con el mismo email conserva todo');  -- 16

-- Aislamiento: otro negocio no puede cambiar el email de una ficha ajena (RLS), y nada cambia
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000085b1',
  $q$with u as (update public.end_customers set email = 'robado@mail.com' where id = '00000000-0000-0000-0000-000000008502' returning 1) select count(*)::text from u$q$),
  '0', 'el panel de otro negocio no actualiza la ficha');  -- 17
select is(pg_temp.sesiones('00000000-0000-0000-0000-000000008502') || '/' || pg_temp.canales('00000000-0000-0000-0000-000000008502', 'email'),
  '1/1', 'y la ficha ajena conserva sesión y canal');  -- 18

-- Telegram y demás canales sobreviven; solo se quita el email viejo
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000085a1',
  $q$with u as (update public.end_customers set email = null where id = '00000000-0000-0000-0000-000000008503' returning 1) select count(*)::text from u$q$),
  '1', 'el panel puede dejar el email en nulo');  -- 19
select is(pg_temp.canales('00000000-0000-0000-0000-000000008503', 'email') || '/' || pg_temp.canales('00000000-0000-0000-0000-000000008503', 'telegram')
          || '/' || pg_temp.sesiones('00000000-0000-0000-0000-000000008503'),
  '0/1/0', 'pasar a nulo quita el canal de email y las sesiones, y conserva Telegram');  -- 20

-- Concurrencia / repetición: repetir el cambio sobre una ficha ya cerrada no falla
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000085a1',
  $q$with u as (update public.end_customers set email = 'otro2@mail.com' where id = '00000000-0000-0000-0000-000000008501' returning 1) select count(*)::text from u$q$),
  '1', 'un segundo cambio sobre una ficha sin sesiones ni canal no falla');  -- 21

-- Anonimización y unión de fichas siguen funcionando
select is(pg_temp.como(null, '00000000-0000-0000-0000-0000000085a1',
  $q$select 'ok' from (select public.anonymize_end_customer_core('00000000-0000-0000-0000-000000008502', 'staff', '00000000-0000-0000-0000-0000000085f1')) x$q$),
  'ok', 'anonimizar una ficha con email sigue funcionando');  -- 22
select is(pg_temp.sesiones('00000000-0000-0000-0000-000000008502') || '/' || pg_temp.canales('00000000-0000-0000-0000-000000008502', 'email'),
  '0/0', 'la ficha anonimizada quedó sin sesiones ni canal');  -- 23
select is(pg_temp.como(null, '00000000-0000-0000-0000-0000000085a1',
  $q$select (public.unir_end_customers_core('00000000-0000-0000-0000-000000008505', '00000000-0000-0000-0000-000000008501', 'staff', '00000000-0000-0000-0000-0000000085f1')->>'canales')$q$),
  '0', 'unir dos fichas con email sigue funcionando');  -- 24

select * from finish();
rollback;
