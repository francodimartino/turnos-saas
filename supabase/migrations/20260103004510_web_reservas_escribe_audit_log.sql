-- La web de reservas deja constancia en audit_log de lo que escribe (códigos de acceso, fichas, sesiones).
-- Migración aditiva: solo otorga un privilegio.
--
-- write_audit_log deriva el tipo de actor de session_user (audit_actor_type('web_reservas') = 'web', ver
-- 20260103004480) y el tenant del contexto de la transacción (app.current_tenant_id): un rol que no sea de la
-- plataforma no puede escribir en el audit_log de otro negocio ni sin contexto. La web nunca recibe INSERT sobre
-- audit_log ni EXECUTE de audit_log_append: la única vía es esta función.

grant execute on function public.write_audit_log(text, text, uuid, jsonb, uuid) to web_reservas;
