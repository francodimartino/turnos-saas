-- El trigger de slugs de tenants valida también el formato: minúsculas, números y guiones sueltos, de 3 a 40
-- caracteres. Hasta ahora el alta (INSERT) solo miraba los reservados y los slugs anteriores: un slug con salto de
-- línea final, espacios o mayúsculas llegaba a la base si la aplicación no lo frenaba. El cambio de slug ya lo validaba
-- la función cambiar_slug_tenant; ahora el alta tiene la misma regla en la base, con el mismo error (22023).
--
-- El `$` de Postgres es fin de cadena, no acepta un salto de línea final. La regla corre al dar de alta un negocio y
-- al cambiar su slug; no corre cuando el negocio pasa a `purged`: mark_tenant_purged le agrega '-purged-AAAAMMDD'
-- (16 caracteres) y un negocio con un slug de 25 a 40 caracteres, o con un slug anterior a esta regla, no podría
-- purgarse nunca. Los negocios que ya existen no se tocan. La lista de reservados no cambia.
--
-- Además normaliza los `bot_id` de Telegram ya guardados con ceros a la izquierda ('0123' y '123' son el mismo bot):
-- si al normalizar dos integraciones quedaran con el mismo bot_id, la migración falla con un mensaje claro y hay que
-- resolverlo a mano antes de reaplicarla.

create or replace function public.tenants_validar_slug()
returns trigger
language plpgsql
security definer
set search_path = ''
set application_name = 'cruza_negocios:plataforma'
as $$
begin
  if tg_op = 'UPDATE' and new.slug is not distinct from old.slug then
    return new;
  end if;

  if new.status is distinct from 'purged'
     and (new.slug is null or new.slug !~ '^[a-z0-9]+(-[a-z0-9]+)*$' or length(new.slug) not between 3 and 40) then
    raise exception 'slug inválido: minúsculas, números y guiones, de 3 a 40 caracteres'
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

-- ---------------------------------------------------------------------------
-- bot_id de Telegram sin ceros a la izquierda
-- ---------------------------------------------------------------------------
create function public.normalizar_bot_id_telegram()
returns integer
language plpgsql
set search_path = ''
as $$
declare
  v_repetido text;
  v_cambiadas integer;
begin
  select n.nuevo into v_repetido
    from (
      select regexp_replace(config ->> 'bot_id', '^0+(?=[0-9])', '') as nuevo
        from public.tenant_integrations
       where integration_type = 'telegram_bot' and config ? 'bot_id' and config ->> 'bot_id' ~ '^[0-9]+$'
    ) n
   group by n.nuevo
  having count(*) > 1
   limit 1;
  if found then
    raise exception 'dos integraciones de Telegram quedarían con el mismo bot_id (%) al quitar los ceros a la izquierda: resolvelo a mano antes de aplicar esta migración', v_repetido
      using errcode = 'unique_violation';
  end if;

  update public.tenant_integrations
     set config = jsonb_set(config, '{bot_id}', to_jsonb(regexp_replace(config ->> 'bot_id', '^0+(?=[0-9])', '')))
   where integration_type = 'telegram_bot' and config ? 'bot_id' and config ->> 'bot_id' ~ '^0+[0-9]+$';
  get diagnostics v_cambiadas = row_count;
  return v_cambiadas;
end
$$;

revoke all on function public.normalizar_bot_id_telegram() from public, anon, authenticated, service_role;

select public.normalizar_bot_id_telegram();
