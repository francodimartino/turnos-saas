-- bookings.movimientos_cliente: columna del tope de movimientos de un turno. Existe, es smallint, no nula, nace en 0 y
-- un valor fuera de rango (negativo o absurdo) lo rechaza el check; los roles que mueven turnos pueden actualizarla.
begin;
select plan(8);

select has_column('public', 'bookings', 'movimientos_cliente', 'bookings tiene movimientos_cliente');
select col_type_is('public', 'bookings', 'movimientos_cliente', 'smallint', 'es smallint');
select col_not_null('public', 'bookings', 'movimientos_cliente', 'no admite nulos');
select col_default_is('public', 'bookings', 'movimientos_cliente', '0', 'nace en 0');
select is(
  (select pg_get_constraintdef(oid) from pg_constraint where conname = 'bookings_movimientos_cliente_rango'),
  'CHECK (((movimientos_cliente >= 0) AND (movimientos_cliente <= 1000)))',
  'el check acota el contador entre 0 y 1000'
);

select ok(has_column_privilege('web_reservas', 'public.bookings', 'movimientos_cliente', 'UPDATE'), 'web_reservas lo actualiza');
select ok(has_column_privilege('bot_service', 'public.bookings', 'movimientos_cliente', 'UPDATE'), 'bot_service lo actualiza');
select ok(has_column_privilege('dashboard_service', 'public.bookings', 'movimientos_cliente', 'UPDATE'), 'dashboard_service lo actualiza');

select * from finish();
rollback;
