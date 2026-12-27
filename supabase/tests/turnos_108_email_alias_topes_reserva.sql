-- public.email_alias: el buzón de fondo con el que se cuentan los topes de reserva por persona. Misma regla que el
-- backend web: minúsculas, sin espacios, sin la +etiqueta en cualquier dominio y sin puntos solo en gmail.com
-- (googlemail.com cuenta como gmail.com).
begin;
select plan(13);

select is(public.email_alias('Ana.Perez@Gmail.com'), 'anaperez@gmail.com', 'gmail: minúsculas y sin puntos');
select is(public.email_alias('ana.perez+1@gmail.com'), 'anaperez@gmail.com', 'gmail: sin +etiqueta');
select is(public.email_alias('a.n.a+x+y@googlemail.com'), 'ana@gmail.com', 'googlemail cuenta como gmail.com');
select is(public.email_alias('ana.perez@empresa.test'), 'ana.perez@empresa.test', 'otros dominios conservan los puntos');
select is(public.email_alias('ana+1@empresa.test'), 'ana@empresa.test', 'otros dominios: sin +etiqueta');
select is(public.email_alias(' ana @ Empresa.test '), 'ana@empresa.test', 'sin espacios');
select is(public.email_alias('+a@empresa.test'), '+a@empresa.test', 'sin nombre tras descartar: se conserva el original');
select is(public.email_alias('..@gmail.com'), '..@gmail.com', 'gmail sin nombre tras descartar: se conserva el original');
select is(public.email_alias('sin-arroba'), 'sin-arroba', 'sin arroba: el texto en minúsculas');
select is(public.email_alias(null), null, 'nulo da nulo');
select is(
  public.email_alias('ana.perez@gmail.com'), public.email_alias('anaperez+9@googlemail.com'), 'dos alias dan el mismo buzón'
);
select isnt(public.email_alias('ana@gmail.com'), public.email_alias('beto@gmail.com'), 'otro buzón da otro valor');
select has_index('public', 'end_customers', 'end_customers_tenant_email_alias_idx', 'hay un índice por (negocio, buzón)');

select * from finish();
rollback;
