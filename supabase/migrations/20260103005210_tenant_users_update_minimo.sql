-- dashboard_service solo actualiza de public.tenant_users lo que el código usa: is_owner e is_active (alta y baja de
-- personas del equipo). Antes podía actualizar también auth_user_id, que le permitía, con su credencial o con una
-- inyección SQL, atarse como dueño de su propio negocio sin pasar por la invitación ni por el MFA de alta; y id,
-- tenant_id y created_at, que nunca se reescriben.
--
-- Solo se recorta un privilegio de UPDATE: no se toca ningún dato. INSERT y SELECT de dashboard_service no cambian
-- (el alta de personas inserta auth_user_id). El `select ... for update` sigue funcionando: exige UPDATE sobre al menos
-- una columna, y quedan dos. Los triggers de la tabla corren con los privilegios de su función y no dependen de este
-- grant.
revoke update on public.tenant_users from dashboard_service;
grant update (is_owner, is_active) on public.tenant_users to dashboard_service;
