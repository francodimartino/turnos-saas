-- Unir fichas con el email de la columna y el canal de email verificado discordantes. Tras la unión la ficha queda con
-- una sola dirección: la del canal verificado (la columna se alinea a ese canal) o, sin canal verificado, la de la
-- principal (y si le falta, la de la absorbida). El descartado queda en la constancia (email_descartado). Se prueba
-- con la función interna y el contexto de tenant (ver turnos_74_unir_end_customers.sql) y con los roles reales en las
-- pruebas negativas y de aislamiento; la puerta pública con el session_user real y la concurrencia entre conexiones
-- distintas, en tests/integracion/test_unir_fichas_email.py.
begin;
select plan(51);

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

create function pg_temp.como(p_rol text, p_tenant uuid, p_sql text) returns text
language plpgsql as $$
declare
  v_res text;
begin
  perform set_config('app.current_tenant_id', coalesce(p_tenant::text, ''), true);
  perform set_config('app.current_actor_id', '00000000-0000-0000-0000-0000000088f1', true);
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

create function pg_temp.unir(p_tenant uuid, p_principal uuid, p_absorbida uuid) returns text
language sql as $$
  select pg_temp.como(null, p_tenant,
    format('select public.unir_end_customers_core(%L, %L, ''staff'', %L)::text', p_principal, p_absorbida,
           '00000000-0000-0000-0000-0000000088f1'::uuid))
$$;

-- email de la columna | canales de email verificados | identificador del verificado ('-' si no hay)
create function pg_temp.resumen(p_ficha uuid) returns text language sql as $$
  select coalesce((select email from public.end_customers where id = p_ficha), 'sin-email')
    || '|' || (select count(*) from public.canales_cliente where end_customer_id = p_ficha and canal = 'email' and verificado_at is not null)
    || '|' || coalesce((select identificador from public.canales_cliente
                         where end_customer_id = p_ficha and canal = 'email' and verificado_at is not null), '-')
$$;
create function pg_temp.canales_email(p_ficha uuid) returns bigint language sql as
  $$ select count(*) from public.canales_cliente where end_customer_id = p_ficha and canal = 'email' $$;
create function pg_temp.sesiones(p_ficha uuid) returns bigint language sql as
  $$ select count(*) from public.sesiones_web where end_customer_id = p_ficha $$;
create function pg_temp.codigos(p_ficha uuid) returns bigint language sql as
  $$ select count(*) from public.codigos_web where end_customer_id = p_ficha $$;
create function pg_temp.descartado(p_ficha uuid) returns text language sql as
  $$ select metadata ->> 'email_descartado' from public.audit_log where action = 'customers_merged' and entity_id = p_ficha $$;
-- a qué ficha lleva el login por código de un email (se busca por la columna, sin distinguir mayúsculas)
create function pg_temp.login(p_tenant uuid, p_email text) returns text language sql as
  $$ select coalesce((select id::text from public.end_customers where tenant_id = p_tenant and lower(email) = lower(p_email)), 'nadie') $$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000088a1', 'A', 'unir-email-a'),
  ('00000000-0000-0000-0000-0000000088b1', 'B', 'unir-email-b');

insert into public.end_customers (id, tenant_id, name, email) values
  ('00000000-0000-0000-0000-000000008801', '00000000-0000-0000-0000-0000000088a1', 'P1', 'p1@mail.com'),
  ('00000000-0000-0000-0000-000000008802', '00000000-0000-0000-0000-0000000088a1', 'A1', 'a1@mail.com'),
  ('00000000-0000-0000-0000-000000008803', '00000000-0000-0000-0000-0000000088a1', 'P2', 'p2@mail.com'),
  ('00000000-0000-0000-0000-000000008804', '00000000-0000-0000-0000-0000000088a1', 'A2', 'a2@mail.com'),
  ('00000000-0000-0000-0000-000000008805', '00000000-0000-0000-0000-0000000088a1', 'P3', 'p3@mail.com'),
  ('00000000-0000-0000-0000-000000008806', '00000000-0000-0000-0000-0000000088a1', 'A3', 'a3@mail.com'),
  ('00000000-0000-0000-0000-000000008807', '00000000-0000-0000-0000-0000000088a1', 'P4', null),
  ('00000000-0000-0000-0000-000000008808', '00000000-0000-0000-0000-0000000088a1', 'A4', 'a4@mail.com'),
  ('00000000-0000-0000-0000-000000008809', '00000000-0000-0000-0000-0000000088a1', 'P5', 'm5@mail.com'),
  ('00000000-0000-0000-0000-000000008810', '00000000-0000-0000-0000-0000000088a1', 'A5', null),
  ('00000000-0000-0000-0000-000000008811', '00000000-0000-0000-0000-0000000088a1', 'P6', 'p6@mail.com'),
  ('00000000-0000-0000-0000-000000008812', '00000000-0000-0000-0000-0000000088a1', 'A6', 'a6@mail.com'),
  ('00000000-0000-0000-0000-000000008813', '00000000-0000-0000-0000-0000000088a1', 'P7', null),
  ('00000000-0000-0000-0000-000000008814', '00000000-0000-0000-0000-0000000088a1', 'A7', null),
  ('00000000-0000-0000-0000-000000008815', '00000000-0000-0000-0000-0000000088a1', 'P8', 'p8@mail.com'),
  ('00000000-0000-0000-0000-000000008816', '00000000-0000-0000-0000-0000000088a1', 'A8', 'a8@mail.com'),
  ('00000000-0000-0000-0000-000000008817', '00000000-0000-0000-0000-0000000088a1', 'P9', 'p9@mail.com'),
  ('00000000-0000-0000-0000-000000008818', '00000000-0000-0000-0000-0000000088a1', 'A9', null),
  ('00000000-0000-0000-0000-000000008819', '00000000-0000-0000-0000-0000000088a1', 'Tercera', 'x9@mail.com'),
  ('00000000-0000-0000-0000-000000008820', '00000000-0000-0000-0000-0000000088a1', 'P10', 'p10@mail.com'),
  ('00000000-0000-0000-0000-000000008821', '00000000-0000-0000-0000-0000000088a1', 'A10', 'a10@mail.com'),
  ('00000000-0000-0000-0000-000000008822', '00000000-0000-0000-0000-0000000088a1', 'P11', 'p11@mail.com'),
  ('00000000-0000-0000-0000-000000008831', '00000000-0000-0000-0000-0000000088b1', 'Otro negocio', 'a2@mail.com');

insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) values
  ('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008804', 'email', 'a2@mail.com', now()),
  ('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008805', 'email', 'p3@mail.com', now()),
  ('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008807', 'email', 'p4@mail.com', now()),
  ('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008810', 'email', 'm5@mail.com', now()),
  ('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008811', 'email', 'p6@mail.com', now()),
  ('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008812', 'email', 'a6@mail.com', now()),
  ('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008815', 'email', 'p8@mail.com', null),
  ('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008816', 'email', 'a8@mail.com', now()),
  ('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008818', 'email', 'x9@mail.com', now()),
  ('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008820', 'email', 'p10@mail.com', now()),
  ('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008821', 'email', 'a10@mail.com', null),
  ('00000000-0000-0000-0000-0000000088b1', '00000000-0000-0000-0000-000000008831', 'email', 'a2@mail.com', now());

insert into public.sesiones_web (tenant_id, end_customer_id, token_hash, expira_at) values
  ('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008803', repeat('1', 64), now() + interval '5 days'),
  ('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008804', repeat('2', 64), now() + interval '5 days'),
  ('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008805', repeat('3', 64), now() + interval '5 days'),
  ('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008806', repeat('4', 64), now() + interval '5 days'),
  ('00000000-0000-0000-0000-0000000088b1', '00000000-0000-0000-0000-000000008831', repeat('5', 64), now() + interval '5 days');
insert into public.codigos_web (tenant_id, end_customer_id, email_hash, codigo_hash, expira_at) values
  ('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008804', repeat('a', 64), repeat('b', 64), now() + interval '5 minutes'),
  ('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008806', repeat('c', 64), repeat('d', 64), now() + interval '5 minutes');

-- 1) ninguna con canal verificado: queda el de la principal
select is(pg_temp.unir('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008801', '00000000-0000-0000-0000-000000008802') like '{%', true, 'unión: ninguna verificada');  -- 1
select is(pg_temp.resumen('00000000-0000-0000-0000-000000008801'), 'p1@mail.com|0|-', 'ninguna verificada: queda el email de la principal');  -- 2
select is(pg_temp.descartado('00000000-0000-0000-0000-000000008801'), 'true', 'ninguna verificada: el email de la absorbida queda como descartado');  -- 3
select is(pg_temp.login('00000000-0000-0000-0000-0000000088a1', 'a1@mail.com'), 'nadie', 'ninguna verificada: el email descartado ya no lleva a ninguna ficha');  -- 4

-- 2) solo la absorbida aporta un canal verificado distinto del email de la principal: la columna se alinea al canal
select is(pg_temp.unir('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008803', '00000000-0000-0000-0000-000000008804') like '{%', true, 'unión: la absorbida verificada');  -- 5
select is(pg_temp.resumen('00000000-0000-0000-0000-000000008803'), 'a2@mail.com|1|a2@mail.com', 'la columna se alinea al canal verificado de la absorbida');  -- 6
select is(pg_temp.descartado('00000000-0000-0000-0000-000000008803'), 'true', 'el email no verificado de la principal queda como descartado');  -- 7
select is(pg_temp.login('00000000-0000-0000-0000-0000000088a1', 'p2@mail.com') || '/' || (pg_temp.login('00000000-0000-0000-0000-0000000088a1', 'A2@mail.com') = '00000000-0000-0000-0000-000000008803'), 'nadie/true',  -- 8
  'el login por código lleva a la misma dirección que los avisos: la verificada');
select is(pg_temp.sesiones('00000000-0000-0000-0000-000000008803') || '/' || pg_temp.sesiones('00000000-0000-0000-0000-000000008804'), '0/0',  -- 9
  'cambió el email de la principal: se cierran sus sesiones; las de la absorbida también');
select is(pg_temp.codigos('00000000-0000-0000-0000-000000008804'), 0::bigint, 'los códigos de la absorbida se borran');  -- 10

-- 3) solo la principal tiene canal verificado: conserva su email
select is(pg_temp.unir('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008805', '00000000-0000-0000-0000-000000008806') like '{%', true, 'unión: la principal verificada');  -- 11
select is(pg_temp.resumen('00000000-0000-0000-0000-000000008805'), 'p3@mail.com|1|p3@mail.com', 'la principal verificada conserva su email y su canal');  -- 12
select is(pg_temp.descartado('00000000-0000-0000-0000-000000008805'), 'true', 'el email de la absorbida queda como descartado');  -- 13
select is(pg_temp.sesiones('00000000-0000-0000-0000-000000008805') || '/' || pg_temp.sesiones('00000000-0000-0000-0000-000000008806') || '/' || pg_temp.codigos('00000000-0000-0000-0000-000000008806'), '1/0/0',  -- 14
  'la sesión de la principal sigue (su email no cambió) y las sesiones y códigos de la absorbida se limpian');

-- 4) la principal sin email en la columna pero con canal verificado: la columna toma el del canal, no el de la absorbida
select is(pg_temp.unir('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008807', '00000000-0000-0000-0000-000000008808') like '{%', true, 'unión: columna vacía con canal verificado');  -- 15
select is(pg_temp.resumen('00000000-0000-0000-0000-000000008807'), 'p4@mail.com|1|p4@mail.com'::text, 'la columna vacía toma el email del canal verificado');  -- 16
select is(pg_temp.descartado('00000000-0000-0000-0000-000000008807'), 'true', 'el email de la absorbida queda como descartado');  -- 17

-- 5) el canal verificado de la absorbida es el mismo email de la columna de la principal: no se descarta nada
select is(pg_temp.unir('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008809', '00000000-0000-0000-0000-000000008810') like '{%', true, 'unión: mismo email');  -- 18
select is(pg_temp.resumen('00000000-0000-0000-0000-000000008809'), 'm5@mail.com|1|m5@mail.com', 'mismo email: queda una sola dirección, verificada');  -- 19
select is(pg_temp.descartado('00000000-0000-0000-0000-000000008809'), 'false', 'mismo email: no hay nada descartado');  -- 20

-- 6) las dos con canal verificado distinto: se rechaza (409 canal_en_conflicto) y no se toca nada
select is(pg_temp.unir('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008811', '00000000-0000-0000-0000-000000008812'), 'err UF003', 'dos emails verificados distintos: conflicto');  -- 21
select is(pg_temp.resumen('00000000-0000-0000-0000-000000008811') || '/' || pg_temp.resumen('00000000-0000-0000-0000-000000008812'),  -- 22
  'p6@mail.com|1|p6@mail.com/a6@mail.com|1|a6@mail.com', 'el conflicto no cambió ninguna de las dos fichas');
select is((select deleted_at is null from public.end_customers where id = '00000000-0000-0000-0000-000000008812'), true, 'el conflicto no anonimizó la absorbida');  -- 23

-- 7) sin email en ninguna
select is(pg_temp.unir('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008813', '00000000-0000-0000-0000-000000008814') like '{%', true, 'unión: sin email');  -- 24
select is(pg_temp.resumen('00000000-0000-0000-0000-000000008813') || '/' || pg_temp.descartado('00000000-0000-0000-0000-000000008813'), 'sin-email|0|-/false', 'sin email en ninguna: sigue sin email y no se descarta nada');  -- 25

-- 8) email declarado sin verificar en la principal y verificado distinto en la absorbida: gana el verificado y no queda el declarado
select is(pg_temp.unir('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008815', '00000000-0000-0000-0000-000000008816') like '{%', true, 'unión: declarado contra verificado');  -- 26
select is(pg_temp.resumen('00000000-0000-0000-0000-000000008815') || '/' || pg_temp.canales_email('00000000-0000-0000-0000-000000008815'), 'a8@mail.com|1|a8@mail.com/1',  -- 27
  'el email declarado sin verificar no sobrevive junto al verificado');

-- 9) el email del canal verificado ya es la columna de una tercera ficha: error de dominio y nada cambia
select is(pg_temp.unir('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008817', '00000000-0000-0000-0000-000000008818'), 'err UF003', 'el email verificado choca con otra ficha: conflicto de dominio, no un error de base');  -- 28
select is(pg_temp.resumen('00000000-0000-0000-0000-000000008817') || '/' || (select deleted_at is null from public.end_customers where id = '00000000-0000-0000-0000-000000008818') || '/' || pg_temp.canales_email('00000000-0000-0000-0000-000000008818'),  -- 29
  'p9@mail.com|0|-/true/1', 'el choque no movió canales ni anonimizó la absorbida');

-- 10) principal verificada y absorbida con email declarado sin verificar: gana la principal y el declarado no queda
select is(pg_temp.unir('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008820', '00000000-0000-0000-0000-000000008821') like '{%', true, 'unión: verificada contra declarado');  -- 30
select is(pg_temp.resumen('00000000-0000-0000-0000-000000008820') || '/' || pg_temp.canales_email('00000000-0000-0000-0000-000000008820'), 'p10@mail.com|1|p10@mail.com/1', 'el declarado de la absorbida no queda como canal');  -- 31

-- Bordes: mismas fichas, anonimizadas, inexistentes
select is(pg_temp.unir('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008822', '00000000-0000-0000-0000-000000008822'), 'err UF004', 'una ficha consigo misma');  -- 32
select is(pg_temp.unir('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008822', '00000000-0000-0000-0000-000000008802'), 'err UF002', 'la absorbida ya anonimizada (unida antes)');  -- 33
select is(pg_temp.unir('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008822', '00000000-0000-0000-0000-0000000088ff'), 'err UF001', 'una ficha inexistente');  -- 34
select is(pg_temp.unir('00000000-0000-0000-0000-0000000088a1', null, '00000000-0000-0000-0000-000000008822'), 'err UF001', 'un id nulo');  -- 35
select is(pg_temp.unir('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008803', '00000000-0000-0000-0000-000000008804'), 'err UF002', 'repetir la unión ya hecha es un conflicto de dominio');  -- 36
select is(pg_temp.resumen('00000000-0000-0000-0000-000000008803'), 'a2@mail.com|1|a2@mail.com', 'repetir la unión no cambia el resultado');  -- 37

-- Aislamiento entre negocios
select is(pg_temp.unir('00000000-0000-0000-0000-0000000088a1', '00000000-0000-0000-0000-000000008822', '00000000-0000-0000-0000-000000008831'), 'err UF001', 'una absorbida de otro negocio es indistinguible de una inexistente');  -- 38
select is(pg_temp.unir('00000000-0000-0000-0000-0000000088b1', '00000000-0000-0000-0000-000000008831', '00000000-0000-0000-0000-000000008822'), 'err UF001', 'desde el otro negocio tampoco se ve la ficha');  -- 39
select is(pg_temp.resumen('00000000-0000-0000-0000-000000008831') || '/' || pg_temp.sesiones('00000000-0000-0000-0000-000000008831'), 'a2@mail.com|1|a2@mail.com/1',  -- 40
  'la ficha del otro negocio no se tocó, aunque tiene el mismo email que otra del primero');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000088b1',  -- 41
  $q$select count(*)::text from public.end_customers where id = '00000000-0000-0000-0000-000000008822'$q$), '0', 'dashboard_service del otro negocio no ve la ficha');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000088b1',  -- 42
  $q$with u as (update public.canales_cliente set verificado_at = null where end_customer_id = '00000000-0000-0000-0000-000000008803' returning 1) select count(*)::text from u$q$), '0',
  'dashboard_service del otro negocio no modifica los canales de la unión');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000088b1',  -- 43
  $q$select count(*)::text from public.canales_cliente where end_customer_id = '00000000-0000-0000-0000-000000008803'$q$), '0', 'dashboard_service del otro negocio no ve los canales');

-- Pruebas negativas por rol: solo dashboard_service ejecuta la puerta pública y nadie la interna
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000088a1',  -- 44
  $q$select public.unir_end_customers('00000000-0000-0000-0000-000000008822', '00000000-0000-0000-0000-000000008831')::text$q$), 'err 42501', 'bot_service no une fichas');
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000088a1',  -- 45
  $q$select public.unir_end_customers('00000000-0000-0000-0000-000000008822', '00000000-0000-0000-0000-000000008831')::text$q$), 'err 42501', 'web_reservas no une fichas');
select is(pg_temp.como('anon', '00000000-0000-0000-0000-0000000088a1',  -- 46
  $q$select public.unir_end_customers('00000000-0000-0000-0000-000000008822', '00000000-0000-0000-0000-000000008831')::text$q$), 'err 42501', 'anon no une fichas');
select is(pg_temp.como('authenticated', '00000000-0000-0000-0000-0000000088a1',  -- 47
  $q$select public.unir_end_customers('00000000-0000-0000-0000-000000008822', '00000000-0000-0000-0000-000000008831')::text$q$), 'err 42501', 'authenticated no une fichas');
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000088a1',  -- 48
  $q$select public.unir_end_customers_core('00000000-0000-0000-0000-000000008822', '00000000-0000-0000-0000-000000008831', 'staff', null)::text$q$), 'err 42501', 'la función interna no la ejecuta ni dashboard_service');
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000088a1',  -- 49
  $q$select public.unir_end_customers_core('00000000-0000-0000-0000-000000008822', '00000000-0000-0000-0000-000000008831', 'bot', null)::text$q$), 'err 42501', 'ni bot_service');
select is(pg_temp.unir(null, '00000000-0000-0000-0000-000000008822', '00000000-0000-0000-0000-000000008803'), 'err 42501', 'sin contexto de negocio se rechaza');  -- 50

-- Los permisos de ejecución no cambiaron
select is((select count(*)::int from pg_proc p join pg_namespace n on n.oid = p.pronamespace
            where n.nspname = 'public' and p.proname in ('unir_end_customers', 'unir_end_customers_core')
              and (has_function_privilege('bot_service', p.oid, 'execute') or has_function_privilege('web_reservas', p.oid, 'execute')
                   or has_function_privilege('authenticated', p.oid, 'execute')
                   or (p.proname = 'unir_end_customers_core' and has_function_privilege('dashboard_service', p.oid, 'execute'))
                   or (p.proname = 'unir_end_customers' and not has_function_privilege('dashboard_service', p.oid, 'execute')))), 0,  -- 51
  'los permisos de ejecución no cambiaron');

select * from finish();
rollback;
