-- Cancelar un turno con un cambio de horario pendiente: decisión documentada.
--
-- Decisión: un turno cancelado o completado no puede tener un cambio de horario pendiente, y esto lo garantiza la base,
-- no cada backend. Dos mecanismos que ya existen y se conservan sin cambios:
--   1. El trigger bookings_transiciones_estado (BEFORE UPDATE OF status, función bookings_validar_transicion_estado,
--      versión de 20260103003800_cambio_horario_pendiente.sql) deja en null starts_at_propuesto, ends_at_propuesto y
--      cambio_pendiente_expira_at cuando el turno sale de 'confirmed'. Corre en la misma sentencia que la cancelación y
--      antes de los checks y del trigger bookings_validar_cambio_pendiente, así que la cancelación nunca choca con
--      bookings_cambio_pendiente_solo_confirmado.
--   2. El constraint bookings_cambio_pendiente_solo_confirmado impide que vuelvan a convivir: un turno que no está
--      'confirmed' no puede traer propuesta (23514), venga de donde venga el UPDATE (incluidos los que no pasan por el
--      trigger).
-- Por qué no hace falta limpiar a mano en cada backend (bot, web, panel): los tres cancelan con un UPDATE de status y
-- el trigger descarta la propuesta. Por qué no hace falta un constraint nuevo: el vigente ya cubre todo estado distinto
-- de 'confirmed'.
--
-- Avisos de vencimiento (decisión de que el vencimiento cancela y avisa cuando el original ya pasó,
-- 20260103004830_cambio_vencido_original_pasado.sql): no se duplican. revert_expired_booking_changes solo toma turnos
-- 'confirmed' con cambio vencido, bajo `for update`. Un turno cancelado antes (a mano) ya no tiene propuesta y el job no
-- lo ve: ni aviso de vencimiento ni auditoría. Si el job corre primero, la cancelación posterior es una transición
-- normal de un turno confirmado y el segundo pedido de cancelar el mismo turno no cambia nada (cancelado a cancelado no es una transición).
--
-- Esta migración no cambia datos, tablas ni funciones: deja la decisión escrita en el catálogo, donde la ve quien
-- revise el trigger o el constraint. No toca privilegios ni la lista de funciones que cruzan negocios. No destructiva.

comment on trigger bookings_transiciones_estado on public.bookings is
  'Valida la transición de estado; al salir de pending o de confirmed limpia vencimiento y cambio de horario pendiente en la misma sentencia (cancelar descarta el cambio).';

comment on constraint bookings_cambio_pendiente_solo_confirmado on public.bookings is
  'Un turno que no está confirmado no puede tener un cambio de horario pendiente: cancelar o completar lo descarta (trigger bookings_transiciones_estado) y este constraint impide que vuelvan a convivir.';
