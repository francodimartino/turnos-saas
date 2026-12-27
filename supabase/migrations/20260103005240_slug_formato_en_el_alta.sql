-- El trigger de slugs de tenants valida también el formato: minúsculas, números y guiones sueltos, hasta 40
-- caracteres. Hasta ahora el alta (INSERT) solo miraba los reservados y los slugs anteriores: un slug con salto de
-- línea final, espacios o mayúsculas llegaba a la base si la aplicación no lo frenaba. El cambio de slug ya lo validaba
-- la función cambiar_slug_tenant; ahora el alta tiene la misma regla en la base, con el mismo error (22023).
--
-- El `$` de Postgres es fin de cadena, no acepta un salto de línea final. Los negocios que ya existen no se tocan: la
-- regla corre solo al dar de alta un negocio o al cambiar su slug. La lista de reservados no cambia.

create or replace function public.tenants_validar_slug()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  if tg_op = 'UPDATE' and new.slug is not distinct from old.slug then
    return new;
  end if;

  if new.slug is null or new.slug !~ '^[a-z0-9]+(-[a-z0-9]+)*$' or length(new.slug) > 40 then
    raise exception 'slug inválido: minúsculas, números y guiones, hasta 40 caracteres'
      using errcode = 'invalid_parameter_value';
  end if;

  if public.slug_reservado(new.slug) then
    raise exception 'slug reservado: %', new.slug using errcode = 'check_violation';
  end if;

  perform pg_advisory_xact_lock(hashtextextended('slug:' || new.slug, 0));

  if exists (
    select 1 from public.slugs_anteriores s
     where s.slug = new.slug and s.vigente_hasta > now() and s.tenant_id is distinct from new.id
  ) then
    raise exception 'slug en uso como enlace anterior de otro negocio: %', new.slug
      using errcode = 'unique_violation';
  end if;

  return new;
end
$$;

revoke all on function public.tenants_validar_slug() from public, anon, authenticated, service_role;
