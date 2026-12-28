-- Una misma cuenta (mismo email, misma cuenta de Auth) puede ser staff de varios negocios, con perfil y permisos
-- separados en cada uno. Reemplaza la regla "una persona, un solo negocio" (ARCHITECTURE.md §2.7).
--
-- Cambios en public.tenant_users:
--   * se elimina unique (auth_user_id) y se agrega unique (tenant_id, auth_user_id): la misma cuenta puede aparecer
--     en negocios distintos, pero una sola vez en cada uno. Postgres trata los null como distintos: las filas sin
--     cuenta (owner invitado pendiente, cuenta purgada) siguen sin chocar entre sí.
--   * display_name (text null, 1 a 120 caracteres, sin caracteres de control): el nombre de la persona en ESE negocio.
--   * aceptada_at (timestamptz null): cuándo la cuenta aceptó la pertenencia; null = invitación pendiente de
--     aceptar. Las filas que ya existen quedan con aceptada_at = created_at (ya estaban activas).
--   * índice por auth_user_id: sostiene la búsqueda de las pertenencias de una cuenta (antes lo daba el unique).
--
-- El invariante del último owner ya se cuenta por negocio (tenant_users_proteger_ultimo_owner mira solo el
-- tenant_id de la fila): no cambia.
--
-- Grants por columna (alineados con el recorte de UPDATE de dashboard_service, que deja is_owner e is_active):
-- las columnas nuevas no tienen grant implícito (dashboard_service y platform_admin_readonly operan por columna).
-- dashboard_service lee, inserta y actualiza display_name y aceptada_at (el alta de personas del equipo y la
-- aceptación de la invitación pasan por él); NO se reabre UPDATE sobre auth_user_id, id, tenant_id ni created_at.
-- platform_admin_readonly no gana columnas nuevas; platform_admin conserva sus privilegios de tabla.
--
-- Cambio no destructivo: no se pierde ningún dato. Cómo volver atrás (solo mientras ninguna cuenta esté en dos
-- negocios; si la hay, hay que decidir antes a cuál se queda):
--   drop index public.tenant_users_auth_user_id_idx;
--   alter table public.tenant_users drop constraint tenant_users_tenant_id_auth_user_id_key;
--   alter table public.tenant_users add constraint tenant_users_auth_user_id_key unique (auth_user_id);
--   alter table public.tenant_users drop column display_name, drop column aceptada_at;

alter table public.tenant_users drop constraint tenant_users_auth_user_id_key;
alter table public.tenant_users
  add constraint tenant_users_tenant_id_auth_user_id_key unique (tenant_id, auth_user_id);

alter table public.tenant_users
  add column display_name text null,
  add column aceptada_at timestamptz null,
  add constraint tenant_users_display_name_check
    check (display_name is null or (char_length(display_name) between 1 and 120 and display_name !~ '[[:cntrl:]]'));

update public.tenant_users set aceptada_at = created_at where aceptada_at is null;

create index tenant_users_auth_user_id_idx on public.tenant_users (auth_user_id);

grant select (display_name, aceptada_at) on public.tenant_users to dashboard_service;
grant insert (display_name, aceptada_at) on public.tenant_users to dashboard_service;
grant update (display_name, aceptada_at) on public.tenant_users to dashboard_service;
