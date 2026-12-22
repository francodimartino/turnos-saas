-- end_customers: estructura sin el canal viejo, unicidad del canal en canales_cliente e índices (§2.3, §2.10).
begin;
select plan(11);

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000000a1', 'A', 'ec-a'),
  ('00000000-0000-0000-0000-0000000000a2', 'B', 'ec-b');

-- el canal vive solo en canales_cliente; la ficha conserva el pseudónimo del recontacto
select hasnt_column('public', 'end_customers', 'channel', 'end_customers ya no tiene la columna del canal');  -- 1
select hasnt_column('public', 'end_customers', 'channel_user_id',  -- 2
  'end_customers ya no tiene la columna del identificador del canal');
select has_column('public', 'end_customers', 'channel_user_hash', 'end_customers conserva el pseudónimo');  -- 3
select has_index('public', 'end_customers', 'end_customers_tenant_hash_idx',  -- 4
  'el pseudónimo se busca por (tenant_id, channel_user_hash)');

select lives_ok(  -- 5
  $$insert into public.end_customers (tenant_id, channel_user_hash, deleted_at)
    values ('00000000-0000-0000-0000-0000000000a1', 'hash', now())$$,
  'una ficha anonimizada con pseudónimo es válida');
select lives_ok(  -- 6
  $$insert into public.end_customers (tenant_id, phone, name)
    values ('00000000-0000-0000-0000-0000000000a1', '+5491100000001', 'Manual 1'),
           ('00000000-0000-0000-0000-0000000000a1', '+5491100000002', 'Manual 2')$$,
  'dos altas manuales no chocan');

-- la unicidad (tenant, canal, identificador) es la de canales_cliente
insert into public.end_customers (id, tenant_id)
values ('00000000-0000-0000-0000-0000000000c1', '00000000-0000-0000-0000-0000000000a1'),
       ('00000000-0000-0000-0000-0000000000c2', '00000000-0000-0000-0000-0000000000a2');
insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at)
values ('00000000-0000-0000-0000-0000000000a1', '00000000-0000-0000-0000-0000000000c1', 'telegram', 'u1', now());
select throws_ok(  -- 7
  $$insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at)
    values ('00000000-0000-0000-0000-0000000000a1', '00000000-0000-0000-0000-0000000000c1', 'telegram', 'u1', now())$$,
  '23505', null, 'no se repite (tenant, canal, identificador)');
select lives_ok(  -- 8
  $$insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at)
    values ('00000000-0000-0000-0000-0000000000a2', '00000000-0000-0000-0000-0000000000c2', 'telegram', 'u1', now())$$,
  'la misma persona puede ser cliente de otro tenant (fila independiente)');

select lives_ok(  -- 9
  $$insert into public.end_customers (tenant_id, phone, name, extra_data, deleted_at)
    values ('00000000-0000-0000-0000-0000000000a1', null, null, '{}', now())$$,
  'phone y name son nullable (anonymize_end_customer los pone en null)');
select throws_ok(  -- 10
  $$insert into public.end_customers (tenant_id, extra_data)
    values ('00000000-0000-0000-0000-0000000000a1', '[]')$$,
  '23514', null, 'extra_data debe ser un objeto JSON');
select is(  -- 11
  (select count(*)::int from pg_constraint
    where conrelid = 'public.end_customers'::regclass and pg_get_constraintdef(oid) ~ '\mchannel\M'),
  0, 'ninguna restricción de end_customers nombra el canal viejo');

select * from finish();
rollback;
