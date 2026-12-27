-- El alta de un negocio valida el formato del slug en la base: salto de línea final, espacios, mayúsculas, guiones
-- mal puestos, Unicode y largo fuera de rango dan 22023; los reservados siguen dando 23514; un slug válido entra.
begin;
select plan(24);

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
select throws_ok($$ insert into public.tenants (name, slug) values ('M', 'admin') $$, '23514', null, 'un reservado sigue dando 23514');
select lives_ok($$ insert into public.tenants (name, slug) values ('M', repeat('a', 40)) $$, '40 caracteres entra');
select lives_ok($$ insert into public.tenants (name, slug) values ('M', 'mi-negocio-107') $$, 'un slug válido entra');

-- ---------------------------------------------------------------------------
-- La purga no se rompe: mark_tenant_purged agrega '-purged-AAAAMMDD' (16 caracteres) al slug
-- ---------------------------------------------------------------------------
-- El segundo negocio tiene un slug anterior a la regla (con salto de línea): se inserta sin disparar triggers.
insert into public.tenants (id, name, slug, status, deactivated_at) values
  ('00000000-0000-0000-0000-000000010701', 'Slug largo', repeat('b', 40), 'inactive', now() - interval '100 days');
set session_replication_role = replica;
insert into public.tenants (id, name, slug, status, deactivated_at) values
  ('00000000-0000-0000-0000-000000010702', 'Slug viejo', E'Slug_Viejo\n', 'inactive', now() - interval '100 days');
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

-- ---------------------------------------------------------------------------
-- Normalización de los bot_id con ceros a la izquierda (el mismo SQL que la migración)
-- ---------------------------------------------------------------------------
create function pg_temp.normalizar_bot_id() returns void language plpgsql as $$
declare
  v_repetido text;
begin
  select n.nuevo into v_repetido
    from (
      select regexp_replace(config ->> 'bot_id', '^0+(?=[0-9])', '') as nuevo
        from public.tenant_integrations
       where integration_type = 'telegram_bot' and config ? 'bot_id' and config ->> 'bot_id' ~ '^[0-9]+$'
    ) n
   group by n.nuevo
  having count(*) > 1
   limit 1;
  if found then
    raise exception 'dos integraciones de Telegram quedarían con el mismo bot_id (%)', v_repetido
      using errcode = 'unique_violation';
  end if;
  update public.tenant_integrations
     set config = jsonb_set(config, '{bot_id}', to_jsonb(regexp_replace(config ->> 'bot_id', '^0+(?=[0-9])', '')))
   where integration_type = 'telegram_bot' and config ? 'bot_id' and config ->> 'bot_id' ~ '^0+[0-9]+$';
end
$$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-000000010703', 'Bot A', 'bot-107-a'),
  ('00000000-0000-0000-0000-000000010704', 'Bot B', 'bot-107-b');
insert into public.tenant_integrations (id, tenant_id, integration_type, config) values
  ('00000000-0000-0000-0000-000000010713', '00000000-0000-0000-0000-000000010703', 'telegram_bot', '{"bot_id": "0123456"}'),
  ('00000000-0000-0000-0000-000000010714', '00000000-0000-0000-0000-000000010704', 'telegram_bot', '{"bot_id": "777"}');
select lives_ok($$ select pg_temp.normalizar_bot_id() $$, 'la normalización corre');
select is((select config ->> 'bot_id' from public.tenant_integrations where id = '00000000-0000-0000-0000-000000010713'),
  '123456', 'el bot_id con ceros a la izquierda queda sin ellos');
select is((select config ->> 'bot_id' from public.tenant_integrations where id = '00000000-0000-0000-0000-000000010714'),
  '777', 'el que no los tenía queda igual');

update public.tenant_integrations set config = '{"bot_id": "0777"}' where id = '00000000-0000-0000-0000-000000010713';
select throws_ok($$ select pg_temp.normalizar_bot_id() $$, '23505', null,
  'si dos quedarían con el mismo bot_id, falla con un mensaje claro y no cambia nada');
select is((select config ->> 'bot_id' from public.tenant_integrations where id = '00000000-0000-0000-0000-000000010713'),
  '0777', 'tras el fallo el bot_id sigue como estaba');
select is((select count(*) from public.tenant_integrations where config ->> 'bot_id' = '777'), 1::bigint,
  'y el otro tampoco se tocó');

select * from finish();
rollback;
