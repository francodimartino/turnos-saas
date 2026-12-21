-- Un pedido de código nace pendiente y solo vale cuando el envío del email salió bien.
-- Migración aditiva: una columna nullable y el privilegio de actualizarla.
--
-- Problema: el código nuevo valía desde que se confirmaba en la base, antes de enviarlo. Mientras el email se enviaba
-- (y para siempre, si el envío fallaba o el proceso se cortaba) el código anterior quedaba anulado y el pedido contaba
-- para el tope por email. Ahora:
--   * El pedido se inserta sin `activado_at` (pendiente). El canje solo considera códigos activados, así que el
--     anterior sigue valiendo.
--   * El servicio lo activa (`activado_at = now()`) después de un envío exitoso. Si el envío falla o se cancela, el
--     pendiente nunca se activa y no hace falta deshacer nada.
--   * El tope por email cuenta los activados y los pendientes de los últimos dos minutos (un envío en curso: sin eso,
--     pedidos simultáneos pasarían todos el tope). Un pendiente más viejo, o abandonado (`usado_at` puesto al fallar
--     el envío), no cuenta. Los topes por IP y el general siguen contando todo pedido.
--   * La poda de `codigos_web` (por `created_at`, una hora) borra también los pendientes: no hace falta cambiarla.
-- La web puede actualizar la columna, no insertarla: nadie crea un pedido ya activado.
--
-- Volver atrás: alter table public.codigos_web drop column activado_at;

alter table public.codigos_web add column activado_at timestamptz null;

-- Los pedidos que ya existían se enviaron con el orden anterior: quedan activados.
update public.codigos_web set activado_at = created_at where activado_at is null;

grant update (activado_at) on public.codigos_web to web_reservas;
