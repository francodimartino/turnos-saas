-- end_customers: bot_service y dashboard_service pasan de INSERT/UPDATE de tabla completa a grants por columna.
--
-- Ninguna de las dos apps escribe la aceptación de la política de privacidad (politica_version,
-- politica_aceptada_at), el borrado lógico (deleted_at), el pseudónimo (channel_user_hash), la fecha de alta ni el id:
-- eso lo hacen la web (por su propio rol) y las funciones SECURITY DEFINER (anonimizar, reactivar, unir), que corren
-- como su dueño y no dependen de estos grants. Lo que sí escribe cada app, según su código:
--   bot_service        INSERT (tenant_id, phone) y UPDATE (name, phone)           -- apps/bot, identidad
--   dashboard_service  INSERT (tenant_id, phone, name, extra_data, email) y UPDATE (phone, name, extra_data, email)
-- El SELECT de tabla completa no cambia (RLS sigue aislando por negocio). Migración no destructiva para los datos: solo
-- quita privilegios; si una app intentara escribir una columna que pierde el grant, fallaría con permiso denegado.

revoke insert, update on public.end_customers from bot_service;
revoke insert, update on public.end_customers from dashboard_service;

grant insert (tenant_id, phone) on public.end_customers to bot_service;
grant update (name, phone) on public.end_customers to bot_service;

grant insert (tenant_id, phone, name, extra_data, email) on public.end_customers to dashboard_service;
grant update (phone, name, extra_data, email) on public.end_customers to dashboard_service;
