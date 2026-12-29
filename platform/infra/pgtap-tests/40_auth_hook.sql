-- Auth Hook custom_access_token_hook (§3.4): claims tiene_negocio / is_owner / is_platform_admin / has_mfa. El token
-- es de la cuenta y no elige negocio (sin tenant_id), aunque la cuenta pertenezca a varios. Incluye los privilegios.
begin;
select plan(36);

insert into public.tenants (id, name, slug, status) values
  ('00000000-0000-0000-0000-0000000000a1', 'A', 'hook-a', 'active'),
  ('00000000-0000-0000-0000-0000000000b1', 'B', 'hook-b', 'active'),
  ('00000000-0000-0000-0000-0000000000d1', 'C', 'hook-c', 'suspended');
insert into auth.users (id) values
  ('00000000-0000-0000-0000-0000000000c1'),  -- owner activo en A, sin factor
  ('00000000-0000-0000-0000-0000000000c2'),  -- staff activo en A, factor verificado
  ('00000000-0000-0000-0000-0000000000c3'),  -- desactivada en A y en B (era owner en B), factor sin verificar
  ('00000000-0000-0000-0000-0000000000c4'),  -- Franco: platform_admin sin fila en tenant_users
  ('00000000-0000-0000-0000-0000000000c5'),  -- cuenta sin ninguna fila
  ('00000000-0000-0000-0000-0000000000c6'),  -- staff en A y owner en B, factor verificado
  ('00000000-0000-0000-0000-0000000000c7'),  -- owner en B sin aceptar
  ('00000000-0000-0000-0000-0000000000c8'),  -- owner solo de C, que está suspendido
  ('00000000-0000-0000-0000-0000000000c9');  -- staff aceptado en A y owner en B sin aceptar
insert into public.tenant_users (tenant_id, auth_user_id, is_owner, is_active, aceptada_at) values
  ('00000000-0000-0000-0000-0000000000a1', '00000000-0000-0000-0000-0000000000c1', true, true, now()),
  ('00000000-0000-0000-0000-0000000000a1', '00000000-0000-0000-0000-0000000000c2', false, true, now()),
  ('00000000-0000-0000-0000-0000000000a1', '00000000-0000-0000-0000-0000000000c3', false, false, now()),
  ('00000000-0000-0000-0000-0000000000b1', '00000000-0000-0000-0000-0000000000c3', true, false, now()),
  ('00000000-0000-0000-0000-0000000000a1', '00000000-0000-0000-0000-0000000000c6', false, true, now()),
  ('00000000-0000-0000-0000-0000000000b1', '00000000-0000-0000-0000-0000000000c6', true, true, now()),
  ('00000000-0000-0000-0000-0000000000b1', '00000000-0000-0000-0000-0000000000c7', true, true, null),
  ('00000000-0000-0000-0000-0000000000d1', '00000000-0000-0000-0000-0000000000c8', true, true, now()),
  ('00000000-0000-0000-0000-0000000000a1', '00000000-0000-0000-0000-0000000000c9', false, true, now()),
  ('00000000-0000-0000-0000-0000000000b1', '00000000-0000-0000-0000-0000000000c9', true, true, null);
insert into public.platform_admins (auth_user_id) values
  ('00000000-0000-0000-0000-0000000000c4');

insert into auth.mfa_factors (id, user_id, factor_type, status, created_at, updated_at) values
  ('00000000-0000-0000-0000-0000000000f2', '00000000-0000-0000-0000-0000000000c2', 'totp', 'verified', now(), now()),
  ('00000000-0000-0000-0000-0000000000f3', '00000000-0000-0000-0000-0000000000c3', 'totp', 'unverified', now(), now()),
  ('00000000-0000-0000-0000-0000000000f6', '00000000-0000-0000-0000-0000000000c6', 'totp', 'verified', now(), now());

create function pg_temp.hook(p_user uuid) returns jsonb language sql as $$
  select public.custom_access_token_hook(jsonb_build_object(
    'user_id', p_user,
    'claims', jsonb_build_object('sub', p_user, 'aud', 'authenticated', 'role', 'authenticated')))
$$;

-- Un solo negocio
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c1') -> 'claims' -> 'tiene_negocio',
  'true'::jsonb, 'owner activo: tiene_negocio = true');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c1') -> 'claims' -> 'is_owner',
  'true'::jsonb, 'owner activo: is_owner = true');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c1') -> 'claims' -> 'is_platform_admin',
  'false'::jsonb, 'owner activo: is_platform_admin = false');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c2') -> 'claims' -> 'tiene_negocio',
  'true'::jsonb, 'staff en un negocio: tiene_negocio = true');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c2') -> 'claims' -> 'is_owner',
  'false'::jsonb, 'staff en un negocio: is_owner = false');

-- La misma cuenta en dos negocios: owner en uno alcanza
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c6') -> 'claims' -> 'tiene_negocio',
  'true'::jsonb, 'staff en A y owner en B: tiene_negocio = true');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c6') -> 'claims' -> 'is_owner',
  'true'::jsonb, 'staff en A y owner en B: is_owner = true');

-- Desactivada en todos
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c3') -> 'claims' -> 'tiene_negocio',
  'false'::jsonb, 'desactivada en todos: tiene_negocio = false');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c3') -> 'claims' -> 'is_owner',
  'false'::jsonb, 'desactivada en todos: is_owner = false');

-- Sin aceptar no cuenta como acceso ni como owner
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c7') -> 'claims' -> 'tiene_negocio',
  'false'::jsonb, 'pertenencia sin aceptar: tiene_negocio = false');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c7') -> 'claims' -> 'is_owner',
  'false'::jsonb, 'pertenencia sin aceptar: is_owner = false');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c9') -> 'claims' -> 'tiene_negocio',
  'true'::jsonb, 'owner sin aceptar y staff aceptado: tiene_negocio = true');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c9') -> 'claims' -> 'is_owner',
  'false'::jsonb, 'owner sin aceptar y staff aceptado: is_owner = false');

-- Negocio no activo: no da acceso, pero el owner sigue exigiendo aal2
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c8') -> 'claims' -> 'tiene_negocio',
  'false'::jsonb, 'owner de un negocio suspendido: tiene_negocio = false');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c8') -> 'claims' -> 'is_owner',
  'true'::jsonb, 'owner de un negocio suspendido: is_owner = true');

-- Franco y la cuenta sin filas
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c4') -> 'claims' -> 'tiene_negocio',
  'false'::jsonb, 'Franco: tiene_negocio = false');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c4') -> 'claims' -> 'is_owner',
  'false'::jsonb, 'Franco: is_owner = false');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c4') -> 'claims' -> 'is_platform_admin',
  'true'::jsonb, 'Franco: is_platform_admin = true');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c5') -> 'claims' -> 'tiene_negocio',
  'false'::jsonb, 'cuenta sin filas: tiene_negocio = false');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c5') -> 'claims' -> 'is_owner',
  'false'::jsonb, 'cuenta sin filas: is_owner = false');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c5') -> 'claims' -> 'is_platform_admin',
  'false'::jsonb, 'cuenta sin filas: is_platform_admin = false');

-- En los 9 casos: los cuatro claims son booleanos (nunca NULL) y no hay tenant_id
select is_empty(
  $$select u, c from unnest(array[
      '00000000-0000-0000-0000-0000000000c1',
      '00000000-0000-0000-0000-0000000000c2',
      '00000000-0000-0000-0000-0000000000c3',
      '00000000-0000-0000-0000-0000000000c4',
      '00000000-0000-0000-0000-0000000000c5',
      '00000000-0000-0000-0000-0000000000c6',
      '00000000-0000-0000-0000-0000000000c7',
      '00000000-0000-0000-0000-0000000000c8',
      '00000000-0000-0000-0000-0000000000c9']::uuid[]) u
     cross join unnest(array['tiene_negocio', 'is_owner', 'is_platform_admin', 'has_mfa']) c
     where jsonb_typeof(pg_temp.hook(u) -> 'claims' -> c) is distinct from 'boolean'$$,
  'tiene_negocio, is_owner, is_platform_admin y has_mfa son booleanos en todos los casos');
select is_empty(
  $$select u from unnest(array[
      '00000000-0000-0000-0000-0000000000c1',
      '00000000-0000-0000-0000-0000000000c2',
      '00000000-0000-0000-0000-0000000000c3',
      '00000000-0000-0000-0000-0000000000c4',
      '00000000-0000-0000-0000-0000000000c5',
      '00000000-0000-0000-0000-0000000000c6',
      '00000000-0000-0000-0000-0000000000c7',
      '00000000-0000-0000-0000-0000000000c8',
      '00000000-0000-0000-0000-0000000000c9']::uuid[]) u
     where pg_temp.hook(u) -> 'claims' ? 'tenant_id'$$,
  'el hook no emite tenant_id en ningún caso');
select ok(not (public.custom_access_token_hook(jsonb_build_object(
    'user_id', '00000000-0000-0000-0000-0000000000c1',
    'claims', jsonb_build_object('tenant_id', '00000000-0000-0000-0000-0000000000a1'))) -> 'claims' ? 'tenant_id'),
  'un tenant_id que venga en el evento se descarta');

-- Conserva los claims que ya traía el evento
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c1') -> 'claims' ->> 'aud',
  'authenticated', 'el hook conserva los claims originales del token');

-- has_mfa: solo un factor verificado cuenta
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c2') -> 'claims' -> 'has_mfa',
  'true'::jsonb, 'factor verificado: has_mfa = true');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c6') -> 'claims' -> 'has_mfa',
  'true'::jsonb, 'factor verificado en dos negocios: has_mfa = true');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c3') -> 'claims' -> 'has_mfa',
  'false'::jsonb, 'factor sin verificar: has_mfa = false');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c1') -> 'claims' -> 'has_mfa',
  'false'::jsonb, 'owner sin factor: has_mfa = false');
select is(pg_temp.hook('00000000-0000-0000-0000-0000000000c5') -> 'claims' -> 'has_mfa',
  'false'::jsonb, 'cuenta sin filas: has_mfa = false');

-- Definición: SECURITY DEFINER con search_path fijo
select ok((select p.prosecdef from pg_proc p where p.oid = 'public.custom_access_token_hook(jsonb)'::regprocedure),
  'custom_access_token_hook es SECURITY DEFINER');
select ok((select exists (select 1 from unnest(p.proconfig) c where c like 'search_path=%')
             from pg_proc p where p.oid = 'public.custom_access_token_hook(jsonb)'::regprocedure),
  'custom_access_token_hook fija search_path');

-- EXECUTE solo para supabase_auth_admin
select ok(has_function_privilege('supabase_auth_admin', 'public.custom_access_token_hook(jsonb)', 'execute'),
  'supabase_auth_admin puede ejecutar el hook');
select is_empty(
  $$select r from unnest(array['anon', 'authenticated', 'service_role', 'bot_service', 'dashboard_service',
                               'platform_admin', 'platform_admin_readonly', 'purge_job', 'scheduler_job']) r
     where has_function_privilege(r, 'public.custom_access_token_hook(jsonb)', 'execute')$$,
  'ningún otro rol (anon/authenticated/service_role/roles de aplicación) ejecuta el hook');
select is_empty(
  $$select 1 from pg_proc p cross join lateral aclexplode(p.proacl) a
     where p.oid = 'public.custom_access_token_hook(jsonb)'::regprocedure and a.grantee = 0$$,
  'PUBLIC no tiene EXECUTE sobre el hook');
select ok(has_schema_privilege('supabase_auth_admin', 'public', 'usage'),
  'supabase_auth_admin tiene USAGE sobre el schema public (necesario para invocar el hook)');

select * from finish();
rollback;
