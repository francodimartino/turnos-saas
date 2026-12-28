-- Migración de plataforma 1: estructura, roles de login, checks y datos semilla.
begin;
select plan(42);

select has_table('public', t, 'existe la tabla ' || t)
from unnest(array['tenants', 'tenant_users', 'permissions', 'tenant_user_permissions',
                  'platform_settings', 'platform_admins']) as t;

select is(
  (select count(*) from pg_roles
    where rolname in ('bot_service', 'dashboard_service', 'platform_admin',
                      'platform_admin_readonly', 'purge_job', 'scheduler_job', 'web_reservas', 'enviador')
      and rolcanlogin and not rolbypassrls and not rolsuper),
  8::bigint,
  'los 8 roles de login existen, con LOGIN, sin BYPASSRLS y sin superuser');

select is(
  (select value from public.platform_settings where key = 'tenant_deletion_grace_period_days'),
  '90'::jsonb,
  'platform_settings siembra tenant_deletion_grace_period_days = 90');

select is(
  (select array_agg(key order by key) from public.permissions),
  array['approve_bookings', 'delete_customers', 'edit_prices', 'manage_customers', 'manage_schedule',
        'manage_staff', 'view_bookings'],
  'el catálogo permissions tiene las 7 claves (view_reports fue retirado; incluye manage_customers, delete_customers, manage_schedule)');

select col_not_null('public', 'tenants', 'plan', 'tenants.plan es not null');
select col_not_null('public', 'tenants', 'status', 'tenants.status es not null');
select col_not_null('public', 'tenant_users', 'is_owner', 'tenant_users.is_owner es not null');
select col_not_null('public', 'tenant_users', 'is_active', 'tenant_users.is_active es not null');
select col_is_null('public', 'tenant_users', 'auth_user_id', 'tenant_users.auth_user_id es nullable');

select throws_ok(
  $$insert into public.tenants (name, slug, plan) values ('X', 'x-plan', 'enterprise')$$,
  '23514', null, 'tenants.plan rechaza valores fuera del check');
select throws_ok(
  $$insert into public.tenants (name, slug, status) values ('X', 'x-status', 'borrado')$$,
  '23514', null, 'tenants.status rechaza valores fuera del check');
select throws_ok(
  $$insert into public.tenants (name, slug, status) values ('X', 'x-null', null)$$,
  '23502', null, 'tenants.status rechaza NULL');
select throws_ok(
  $$insert into public.tenants (name, slug, plan) values ('X', 'x-plan-null', null)$$,
  '23502', null, 'tenants.plan rechaza NULL');
select throws_ok(
  $$insert into public.tenants (name, slug, status) values ('X', 'x-inactive', 'inactive')$$,
  '23514', null, 'un tenant inactive sin deactivated_at es rechazado');
select lives_ok(
  $$insert into public.tenants (name, slug, status, deactivated_at)
    values ('X', 'x-inactive-ok', 'inactive', now())$$,
  'un tenant inactive con deactivated_at es aceptado');
select throws_ok(
  $$insert into public.tenants (name, slug, settings) values ('X', 'x-settings-array', '[]')$$,
  '23514', null, 'tenants.settings debe ser un objeto JSON');

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000000a1', 'A', 'estructura-a'),
  ('00000000-0000-0000-0000-0000000000a2', 'B', 'estructura-b');
select throws_ok(
  $$insert into public.tenants (name, slug) values ('Otro', 'estructura-a')$$,
  '23505', null, 'tenants.slug es único');

insert into public.tenant_users (id, tenant_id) values
  ('00000000-0000-0000-0000-0000000000b1', '00000000-0000-0000-0000-0000000000a1');
select throws_ok(
  $$insert into public.tenant_users (tenant_id, is_owner) values (null, true)$$,
  '23502', null, 'tenant_users.tenant_id es obligatorio');
select throws_ok(
  $$insert into public.tenant_users (tenant_id, auth_user_id)
    values ('00000000-0000-0000-0000-0000000000a1', '00000000-0000-0000-0000-00000000dead')$$,
  '23503', null, 'tenant_users.auth_user_id referencia auth.users');

select lives_ok(
  $$insert into auth.users (id) values ('00000000-0000-0000-0000-0000000000c1')$$,
  'se puede crear una cuenta de prueba en auth.users');
insert into public.tenant_users (id, tenant_id, auth_user_id) values
  ('00000000-0000-0000-0000-0000000000b2', '00000000-0000-0000-0000-0000000000a1',
   '00000000-0000-0000-0000-0000000000c1');
-- la misma cuenta puede ser staff de varios negocios (decisión 2026-12-27; reemplaza §2.7) ...
select lives_ok(
  $$insert into public.tenant_users (tenant_id, auth_user_id)
    values ('00000000-0000-0000-0000-0000000000a2', '00000000-0000-0000-0000-0000000000c1')$$,
  'la misma cuenta se puede agregar a otro negocio');
-- ... pero una sola vez por negocio
select throws_ok(
  $$insert into public.tenant_users (tenant_id, auth_user_id)
    values ('00000000-0000-0000-0000-0000000000a2', '00000000-0000-0000-0000-0000000000c1')$$,
  '23505', null, 'unique (tenant_id, auth_user_id): la misma cuenta no se repite en un negocio');
select ok(
  not exists (
    select 1 from pg_constraint c
    where c.conrelid = 'public.tenant_users'::regclass and c.contype = 'u'
      and (select array_agg(a.attname::text) from pg_attribute a
            where a.attrelid = c.conrelid and a.attnum = any (c.conkey)) = array['auth_user_id']),
  'ya no hay unique sobre auth_user_id solo');
select ok(
  exists (
    select 1 from pg_constraint c
    where c.conrelid = 'public.tenant_users'::regclass and c.contype = 'u'
      and (select array_agg(a.attname::text order by a.attname) from pg_attribute a
            where a.attrelid = c.conrelid and a.attnum = any (c.conkey)) = array['auth_user_id', 'tenant_id']),
  'tenant_users tiene unique (tenant_id, auth_user_id)');
select ok(
  exists (
    select 1 from pg_index i
     where i.indrelid = 'public.tenant_users'::regclass
       and (select array_agg(a.attname::text) from pg_attribute a
             where a.attrelid = i.indrelid and a.attnum = any (i.indkey)) = array['auth_user_id']),
  'hay un índice por auth_user_id para buscar las pertenencias de una cuenta');

-- display_name y aceptada_at
select col_is_null('public', 'tenant_users', 'display_name', 'tenant_users.display_name admite null');
select col_is_null('public', 'tenant_users', 'aceptada_at', 'tenant_users.aceptada_at admite null');
select throws_ok(
  $$update public.tenant_users set display_name = '' where id = '00000000-0000-0000-0000-0000000000b2'$$,
  '23514', null, 'display_name no puede ser vacío');
select throws_ok(
  $$update public.tenant_users set display_name = repeat('x', 121) where id = '00000000-0000-0000-0000-0000000000b2'$$,
  '23514', null, 'display_name no puede superar 120 caracteres');
select throws_ok(
  $$update public.tenant_users set display_name = E'Ana\nPérez' where id = '00000000-0000-0000-0000-0000000000b2'$$,
  '23514', null, 'display_name no admite caracteres de control');
select lives_ok(
  $$update public.tenant_users set display_name = 'Ana Pérez', aceptada_at = now()
    where id = '00000000-0000-0000-0000-0000000000b2'$$,
  'display_name válido y aceptada_at se pueden guardar');

select ok(
  exists (
    select 1 from pg_constraint c
    where c.conrelid = 'public.tenant_users'::regclass and c.contype = 'u'
      and (select array_agg(a.attname::text order by a.attname) from pg_attribute a
            where a.attrelid = c.conrelid and a.attnum = any (c.conkey)) = array['id', 'tenant_id']),
  'tenant_users tiene unique (tenant_id, id) para las FKs compuestas');
select fk_ok('public', 'tenant_user_permissions', array['tenant_id', 'tenant_user_id'],
  'public', 'tenant_users', array['tenant_id', 'id'],
  'tenant_user_permissions referencia (tenant_id, id) de tenant_users');

-- purging (§2.2) y gracia mínima de 30 días forzada en la base
select lives_ok(
  $$insert into public.tenants (name, slug, status, deactivated_at)
    values ('X', 'x-purging-ok', 'purging', now() - interval '100 days')$$,
  'un tenant purging con deactivated_at es aceptado (el check de status admite purging)');
select throws_ok(
  $$insert into public.tenants (name, slug, status) values ('X', 'x-purging', 'purging')$$,
  '23514', null, 'un tenant purging sin deactivated_at es rechazado');
select throws_ok(
  $$update public.platform_settings set value = '29'::jsonb where key = 'tenant_deletion_grace_period_days'$$,
  '23514', null, 'la base rechaza una gracia menor a 30 días');
select lives_ok(
  $$update public.platform_settings set value = '30'::jsonb where key = 'tenant_deletion_grace_period_days'$$,
  'la base acepta una gracia de exactamente 30 días');

select * from finish();
rollback;
