-- La confirmación de un mensaje mandado a mano usa las claves de idempotencia del panel.
--
-- Qué cambia: `claves_idempotencia_panel.operacion` admite también 'envio'. Sin esto, repetir `POST /mensajes/envios`
-- (doble clic, reintento tras un corte) no tendría dónde reconocer que el envío ya se registró.
--
-- Migración no destructiva: solo amplía el CHECK; no toca datos ni permisos.
--
-- Volver atrás: borrar las filas con operacion = 'envio' y recrear el CHECK sin ese valor.

alter table public.claves_idempotencia_panel
  drop constraint claves_idempotencia_panel_operacion_check;
alter table public.claves_idempotencia_panel
  add constraint claves_idempotencia_panel_operacion_check
  check (operacion in ('pack', 'turno', 'servicio', 'profesional', 'cliente', 'invitacion', 'envio'));
