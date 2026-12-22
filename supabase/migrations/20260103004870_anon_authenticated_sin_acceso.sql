-- anon y authenticated (los roles de la API de datos de Supabase) no tienen ningún privilegio sobre public.
-- Supabase les otorga USAGE sobre el esquema, y PUBLIC tiene USAGE por defecto sobre el esquema y EXECUTE sobre las
-- funciones creadas antes de que se revocaran los privilegios por defecto (funciones de disparador de las primeras
-- migraciones). Esta migración cierra esas vías. No es destructiva: solo quita accesos que ninguna parte de la app
-- usa (los servicios entran con sus propios roles, que tienen sus grants explícitos).
-- El pgTAP turnos_92 verifica el resultado y falla si un objeto nuevo reabre el acceso.

-- Esquema: sin USAGE para PUBLIC ni para los roles de la API. Los roles que sí necesitan resolver los objetos de
-- public lo reciben explícito (los de la migración de plataforma y supabase_auth_admin ya lo tienen).
revoke all on schema public from public, anon, authenticated;
grant usage on schema public to web_reservas, enviador, service_role;

-- Tablas, secuencias y funciones: ningún privilegio para PUBLIC, anon ni authenticated (idempotente; los grants
-- explícitos a los roles de la app no se tocan).
revoke all on all tables in schema public from public, anon, authenticated;
revoke all on all sequences in schema public from public, anon, authenticated;
revoke all on all functions in schema public from public, anon, authenticated;

-- Privilegios por defecto del rol que corre las migraciones: nada nuevo nace con acceso para ellos.
alter default privileges in schema public revoke all on tables from public, anon, authenticated;
alter default privileges in schema public revoke all on sequences from public, anon, authenticated;
alter default privileges in schema public revoke all on functions from public, anon, authenticated;
