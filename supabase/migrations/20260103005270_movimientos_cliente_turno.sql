-- bookings: cuántas veces el cliente movió su turno (tope de movimientos, ARCHITECTURE.md §2.12).
--
-- Mover un turno propio en modo directo avisa al negocio y al cliente y sincroniza el calendario: sin un tope, un
-- cliente puede moverlo de ida y vuelta sin límite. La capa de dominio cuenta cada movimiento que hizo (directo o
-- pedido a aprobación) en esta columna: 3 por turno y 10 por cliente sumando sus turnos vigentes.
--
-- Migración no destructiva y sin reescritura de datos pesada: una columna con default constante. Los grants de la tabla
-- ya cubren el UPDATE de todas las columnas para los roles que mueven turnos (web_reservas, bot_service,
-- dashboard_service): no hace falta ninguno nuevo.

alter table public.bookings
  add column if not exists movimientos_cliente smallint not null default 0;

alter table public.bookings
  add constraint bookings_movimientos_cliente_rango check (movimientos_cliente between 0 and 1000);

comment on column public.bookings.movimientos_cliente is
  'Veces que el cliente movió este turno (directo o pedido a aprobación). Lo suma turnos_dominio.cambios.';
