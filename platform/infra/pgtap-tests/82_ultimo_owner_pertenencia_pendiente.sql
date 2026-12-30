-- Invariante del último owner: una pertenencia sin aceptar (aceptada_at null) no cuenta como owner (§2.9).
begin;
select plan(8);

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000082a1', 'A', 'pendiente-owner-a');

-- El alta de un negocio (owner aceptado) y la de un owner sin aceptar no se traban.
select lives_ok(
  $$insert into public.tenant_users (id, tenant_id, is_owner, aceptada_at) values
      ('00000000-0000-0000-0000-0000000082b1', '00000000-0000-0000-0000-0000000082a1', true, now()),
      ('00000000-0000-0000-0000-0000000082b2', '00000000-0000-0000-0000-0000000082a1', true, null)$$,
  'el alta de owners, aceptados o no, no se traba');

select throws_ok(
  $$update public.tenant_users set is_owner = false where id = '00000000-0000-0000-0000-0000000082b1'$$,
  '23514', null, 'un owner sin aceptar no sirve de reemplazo al quitar is_owner');
select throws_ok(
  $$update public.tenant_users set is_active = false where id = '00000000-0000-0000-0000-0000000082b1'$$,
  '23514', null, 'ni al desactivar');
select throws_ok(
  $$delete from public.tenant_users where id = '00000000-0000-0000-0000-0000000082b1'$$,
  '23514', null, 'ni al borrar');

-- El owner sin aceptar no está protegido: no cuenta, así que sacarlo no deja al negocio sin nadie.
select lives_ok(
  $$update public.tenant_users set is_active = false where id = '00000000-0000-0000-0000-0000000082b2'$$,
  'un owner sin aceptar se puede desactivar');
update public.tenant_users set is_active = true where id = '00000000-0000-0000-0000-0000000082b2';

-- La aceptación no se traba, y recién ahí cuenta.
select lives_ok(
  $$update public.tenant_users set aceptada_at = now() where id = '00000000-0000-0000-0000-0000000082b2'$$,
  'aceptar una pertenencia de owner no se traba');
select lives_ok(
  $$update public.tenant_users set is_owner = false where id = '00000000-0000-0000-0000-0000000082b1'$$,
  'con el otro owner ya aceptado se puede quitar is_owner');
select throws_ok(
  $$update public.tenant_users set is_owner = false where id = '00000000-0000-0000-0000-0000000082b2'$$,
  '23514', null, 'el que aceptó pasó a ser el último');

select * from finish();
rollback;
