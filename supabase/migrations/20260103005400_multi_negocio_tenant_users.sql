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
-- Grants por columna: dashboard_service y platform_admin_readonly operan por columna, así que las columnas nuevas no
-- tienen ningún grant hasta que se den. dashboard_service lee, inserta y actualiza display_name y aceptada_at (el alta
-- de personas del equipo y la aceptación de la invitación pasan por él). platform_admin_readonly no gana columnas
-- nuevas; platform_admin conserva sus privilegios de tabla. Esta migración NO toca el UPDATE sobre el resto de las
-- columnas: lo recorta la migración 20260103005210 (is_owner e is_active). Con esa en main, el UPDATE de
-- dashboard_service sobre tenant_users queda en aceptada_at, display_name, is_active e is_owner, y nunca sobre
-- auth_user_id, tenant_id, id ni created_at.
--
-- Rechazo transitorio en la aplicación: hasta que existan la aceptación de la invitación y el hook multi-negocio, el
-- alta de staff y de owner sigue rechazando una cuenta que ya tiene una fila en otro negocio (antes lo hacía el
-- unique). Como la RLS impide ver las filas de otros negocios, la consulta va por cuenta_tiene_otro_negocio (definer,
-- capacidad `resolucion`, solo lectura): además toma un lock de transacción por cuenta, para que dos altas
-- simultáneas de la misma cuenta en negocios distintos no pasen las dos. Se retira junto con ese rechazo.
--
-- Cambio no destructivo: no se pierde ningún dato. Cómo volver atrás (solo mientras ninguna cuenta esté en dos
-- negocios; si la hay, hay que decidir antes a cuál se queda):
--   drop index public.tenant_users_auth_user_id_idx;
--   alter table public.tenant_users drop constraint tenant_users_tenant_id_auth_user_id_key;
--   alter table public.tenant_users add constraint tenant_users_auth_user_id_key unique (auth_user_id);
--   alter table public.tenant_users drop column display_name, drop column aceptada_at;
--   drop function public.cuenta_tiene_otro_negocio(uuid, uuid);

alter table public.tenant_users drop constraint tenant_users_auth_user_id_key;
alter table public.tenant_users
  add constraint tenant_users_tenant_id_auth_user_id_key unique (tenant_id, auth_user_id);

alter table public.tenant_users
  add column display_name text null,
  add column aceptada_at timestamptz null,
  add constraint tenant_users_display_name_check
    check (display_name is null or (char_length(display_name) between 1 and 120 and display_name !~ '[[:cntrl:]]'));

-- Relleno de las filas existentes: toca todos los negocios sin contexto, así que corre con la capacidad `purga` del
-- dueño de la tabla (docs/force-rls.md) y la suelta al terminar. El trigger del último owner no se dispara: solo
-- escucha is_owner, is_active y tenant_id.
select set_config('application_name', 'cruza_negocios:purga', true);
update public.tenant_users set aceptada_at = created_at where aceptada_at is null;
select set_config('application_name', '', true);

create index tenant_users_auth_user_id_idx on public.tenant_users (auth_user_id);

grant select (display_name, aceptada_at) on public.tenant_users to dashboard_service;
grant insert (display_name, aceptada_at) on public.tenant_users to dashboard_service;
grant update (display_name, aceptada_at) on public.tenant_users to dashboard_service;

-- ¿La cuenta ya tiene una fila en un negocio distinto de p_tenant_id? Cruza negocios a propósito (lectura de
-- tenant_users sin contexto, capacidad `resolucion`) y toma un lock de transacción por cuenta (se suelta al terminar
-- la transacción que da el alta). No revela a quien llama en qué negocio está: solo un booleano.
create function public.cuenta_tiene_otro_negocio(p_auth_user_id uuid, p_tenant_id uuid)
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
set application_name = 'cruza_negocios:resolucion'
as $$
begin
  if p_auth_user_id is null or p_tenant_id is null then
    raise exception 'p_auth_user_id y p_tenant_id son obligatorios' using errcode = 'null_value_not_allowed';
  end if;
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('cuenta_staff:' || p_auth_user_id::text, 0));
  return exists (
    select 1 from public.tenant_users tu
    where tu.auth_user_id = p_auth_user_id and tu.tenant_id <> p_tenant_id
  );
end
$$;

revoke all on function public.cuenta_tiene_otro_negocio(uuid, uuid) from public, anon, authenticated, service_role;
grant execute on function public.cuenta_tiene_otro_negocio(uuid, uuid) to dashboard_service, platform_admin;
