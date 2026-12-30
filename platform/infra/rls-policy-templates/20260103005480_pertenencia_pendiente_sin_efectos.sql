-- Invariante del último owner (parte de plataforma): una pertenencia sin aceptar no se protege ni cuenta.
create or replace function public.tenant_users_proteger_ultimo_owner()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if not (old.is_owner and old.is_active and old.aceptada_at is not null) then
    -- no era un owner activo: nada que proteger
    if tg_op = 'DELETE' then
      return old;
    end if;
    return new;
  end if;

  if tg_op = 'UPDATE'
     and new.is_owner and new.is_active and new.tenant_id = old.tenant_id then
    return new;
  end if;

  -- serializa cambios concurrentes sobre los owners del mismo tenant
  perform pg_advisory_xact_lock(hashtextextended('tenant_owners:' || old.tenant_id::text, 0));

  if not exists (
    select 1
    from public.tenant_users tu
    where tu.tenant_id = old.tenant_id
      and tu.id <> old.id
      and tu.is_owner
      and tu.is_active
      and tu.aceptada_at is not null
  ) then
    raise exception 'No se puede eliminar, desactivar ni quitar is_owner al último owner activo del tenant %', old.tenant_id
      using errcode = 'check_violation';
  end if;

  if tg_op = 'DELETE' then
    return old;
  end if;
  return new;
end
$$;
