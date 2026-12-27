-- El alta de un negocio valida el formato del slug en la base: salto de línea final, espacios, mayúsculas, guiones
-- mal puestos, Unicode y largo fuera de rango dan 22023; los reservados siguen dando 23514; un slug válido entra.
begin;
select plan(13);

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

select * from finish();
rollback;
