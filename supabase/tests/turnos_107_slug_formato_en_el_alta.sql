-- El alta de un negocio valida el formato del slug en la base: salto de línea final, espacios, mayúsculas, guiones
-- mal puestos, Unicode y largo fuera de rango dan 22023; los reservados siguen dando 23514; un slug válido entra.
begin;
select plan(30);

select throws_ok($$ insert into public.tenants (name, slug) values ('M', E'admin\n') $$, '22023', null, 'salto de línea final');
select throws_ok($$ insert into public.tenants (name, slug) values ('M', E'mi-negocio\n') $$, '22023', null, 'salto de línea final en un slug libre');
select throws_ok($$ insert into public.tenants (name, slug) values ('M', 'mi negocio') $$, '22023', null, 'espacio');
select throws_ok($$ insert into public.tenants (name, slug) values ('M', 'Mi-Negocio') $$, '22023', null, 'mayúsculas');
select throws_ok($$ insert into public.tenants (name, slug) values ('M', 'mi_negocio') $$, '22023', null, 'guion bajo');
select throws_ok($$ insert into public.tenants (name, slug) values ('M', '-negocio') $$, '22023', null, 'guion inicial');
select throws_ok($$ insert into public.tenants (name, slug) values ('M', 'ne--gocio') $$, '22023', null, 'guion doble');
select throws_ok($$ insert into public.tenants (name, slug) values ('M', 'negocío') $$, '22023', null, 'Unicode');
select throws_ok($$ insert into public.tenants (name, slug) values ('M', '') $$, '22023', null, 'vacío');
select throws_ok($$ insert into public.tenants (name, slug) values ('M', repeat('a', 41)) $$, '22023', null, '41 caracteres');
select throws_ok($$ insert into public.tenants (name, slug) values ('M', 'a') $$, '22023', null, '1 caracter');
select throws_ok($$ insert into public.tenants (name, slug) values ('M', 'ab') $$, '22023', null, '2 caracteres');
select throws_ok($$ insert into public.tenants (name, slug) values ('M', 'admin') $$, '23514', null, 'un reservado sigue dando 23514');
select lives_ok($$ insert into public.tenants (name, slug) values ('M', repeat('a', 40)) $$, '40 caracteres entra');
select lives_ok($$ insert into public.tenants (name, slug) values ('M', 'abc') $$, '3 caracteres entra');
select lives_ok($$ insert into public.tenants (name, slug) values ('M', 'mi-negocio-107') $$, 'un slug válido entra');
select throws_ok($$ update public.tenants set slug = 'ab' where slug = 'abc' $$, '22023', null, 'el cambio de slug a 2 caracteres también se rechaza');

-- ---------------------------------------------------------------------------
-- La purga no se rompe: mark_tenant_purged agrega '-purged-AAAAMMDD' (16 caracteres) al slug
-- ---------------------------------------------------------------------------
-- El segundo negocio tiene un slug anterior a la regla (con salto de línea): se inserta sin disparar triggers.
insert into public.tenants (id, name, slug, status, deactivated_at) values
  ('00000000-0000-0000-0000-000000010701', 'Slug largo', repeat('b', 40), 'inactive', now() - interval '100 days');
set session_replication_role = replica;
insert into public.tenants (id, name, slug, status, deactivated_at) values
  ('00000000-0000-0000-0000-000000010702', 'Slug viejo', E'Slug_Viejo\n', 'inactive', now() - interval '100 days'),
  ('00000000-0000-0000-0000-000000010705', 'Slug corto', 'xy', 'inactive', now() - interval '100 days');
set session_replication_role = origin;

select lives_ok($$ select public.mark_tenant_purged('00000000-0000-0000-0000-000000010701') $$,
  'se purga un negocio con un slug de 40 caracteres');
select is((select status from public.tenants where id = '00000000-0000-0000-0000-000000010701'), 'purged',
  'el negocio con slug de 40 caracteres queda purged');
select is((select slug from public.tenants where id = '00000000-0000-0000-0000-000000010701') ~ '-purged-[0-9]{8}$', true,
  'y su slug lleva el sufijo de purga');
select lives_ok($$ select public.mark_tenant_purged('00000000-0000-0000-0000-000000010702') $$,
  'se purga un negocio con un slug de formato inválido anterior a la regla');
select is((select status from public.tenants where id = '00000000-0000-0000-0000-000000010702'), 'purged',
  'el negocio con slug viejo inválido queda purged');
select lives_ok($$ select public.mark_tenant_purged('00000000-0000-0000-0000-000000010705') $$,
  'se purga un negocio con un slug existente de 2 caracteres');
select is((select status from public.tenants where id = '00000000-0000-0000-0000-000000010705'), 'purged',
  'y queda purged');

-- ---------------------------------------------------------------------------
-- Normalización de los bot_id con ceros a la izquierda (la función que invoca la migración)
-- ---------------------------------------------------------------------------
insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-000000010703', 'Bot A', 'bot-107-a'),
  ('00000000-0000-0000-0000-000000010704', 'Bot B', 'bot-107-b');
insert into public.tenant_integrations (id, tenant_id, integration_type, config) values
  ('00000000-0000-0000-0000-000000010713', '00000000-0000-0000-0000-000000010703', 'telegram_bot', '{"bot_id": "0123456"}'),
  ('00000000-0000-0000-0000-000000010714', '00000000-0000-0000-0000-000000010704', 'telegram_bot', '{"bot_id": "777"}');
select is((select public.normalizar_bot_id_telegram()), 1, 'la normalización de la migración cambia una integración');
select is((select config ->> 'bot_id' from public.tenant_integrations where id = '00000000-0000-0000-0000-000000010713'),
  '123456', 'el bot_id con ceros a la izquierda queda sin ellos');
select is((select config ->> 'bot_id' from public.tenant_integrations where id = '00000000-0000-0000-0000-000000010714'),
  '777', 'el que no los tenía queda igual');

update public.tenant_integrations set config = '{"bot_id": "0777"}' where id = '00000000-0000-0000-0000-000000010713';
select throws_ok($$ select public.normalizar_bot_id_telegram() $$, '23505', null,
  'si dos quedarían con el mismo bot_id, falla con un mensaje claro y no cambia nada');
select is((select config ->> 'bot_id' from public.tenant_integrations where id = '00000000-0000-0000-0000-000000010713'),
  '0777', 'tras el fallo el bot_id sigue como estaba');
select is((select count(*) from public.tenant_integrations where config ->> 'bot_id' = '777'), 1::bigint,
  'y el otro tampoco se tocó');

select * from finish();
rollback;
