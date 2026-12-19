-- Ultimo uso de las integraciones de Google Calendar.
--
-- Un permiso que nadie usa hace meses es una puerta abierta sin motivo: el panel de plataforma avisa de las
-- integraciones de Calendar sin uso hace mas de 90 dias para que se las pueda revisar y revocar.
--
-- Cambios (no destructivos: una columna con default y un create or replace):
--   * tenant_integrations.last_used_at  (timestamptz, not null, default now()): cuando se leyo por ultima vez la
--     credencial de la integracion. Las filas existentes arrancan con la fecha de esta migracion: el reloj de los
--     90 dias empieza ahi, no se inventa un uso anterior.
--   * get_integration_secret registra el uso al entregar la credencial de una integracion google_calendar, como
--     mucho una vez por dia (la lectura de cada token renovado no escribe cada vez) y solo si la integracion es del
--     tenant del contexto (el chequeo de aislamiento ocurre antes). Deja de ser `stable`: ahora escribe.
--   * platform_admin_readonly puede leer last_used_at (la columna no es sensible); sigue sin ver secret_id ni
--     config. platform_admin ya lee la tabla completa.

alter table public.tenant_integrations
  add column last_used_at timestamptz not null default now();

grant select (last_used_at) on public.tenant_integrations to platform_admin_readonly;

create or replace function public.get_integration_secret(p_integration_id uuid)
returns text
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_tenant_id uuid;
  v_secret_id uuid;
  v_tipo text;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;

  select ti.tenant_id, ti.secret_id, ti.integration_type
    into v_tenant_id, v_secret_id, v_tipo
    from public.tenant_integrations ti
   where ti.id = p_integration_id;

  if not found or v_tenant_id <> v_ctx then
    raise exception 'integración inexistente o de otro tenant' using errcode = 'insufficient_privilege';
  end if;

  if v_secret_id is null then
    return null;
  end if;

  if v_tipo = 'google_calendar' then
    update public.tenant_integrations ti
       set last_used_at = now()
     where ti.id = p_integration_id
       and ti.tenant_id = v_ctx
       and ti.last_used_at < now() - interval '1 day';
  end if;

  return (select ds.decrypted_secret from vault.decrypted_secrets ds where ds.id = v_secret_id);
end
$$;
