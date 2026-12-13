-- El job de vencimiento (rol scheduler_job) solo vence turnos, revierte cambios de horario vencidos y poda sesiones del
-- bot y filas viejas del outbox: el envío del outbox es del servicio enviador (rol enviador). El rol pierde el
-- EXECUTE de las funciones que ningún código suyo llama; en particular get_integration_secret, que lee de Vault los
-- tokens de los bots, y las del ciclo de envío del outbox.
--
-- Migración aditiva: solo revoca EXECUTE a scheduler_job. No borra funciones, tablas ni datos y no toca a otros roles.
-- scheduler_job conserva expire_pending_bookings, revert_expired_booking_changes, prune_bot_sessions y
-- prune_notification_outbox. reclamar_avisos_telegram queda sin ningún rol que la ejecute (se conserva la función).

revoke execute on function public.find_integration(text, uuid) from scheduler_job;
revoke execute on function public.get_integration_secret(uuid) from scheduler_job;
revoke execute on function public.record_notification_attempt(uuid, text, text, text, integer, text, uuid)
  from scheduler_job;
revoke execute on function public.enqueue_notification(uuid, text, text, jsonb, integer) from scheduler_job;
revoke execute on function public.complete_notification_outbox(uuid, text, text, integer) from scheduler_job;
revoke execute on function public.claim_notification_outbox(integer, integer, integer) from scheduler_job;
revoke execute on function public.resolve_outbox_delivery(uuid) from scheduler_job;
revoke execute on function public.registrar_entrega_outbox(uuid, text, text, text) from scheduler_job;
revoke execute on function public.encolar_aviso_negocio(text, jsonb, integer) from scheduler_job;
revoke execute on function public.reclamar_avisos_telegram(integer, integer, integer) from scheduler_job;
