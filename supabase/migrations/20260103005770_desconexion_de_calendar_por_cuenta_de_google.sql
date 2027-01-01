-- La desconexión a mano de un Google Calendar no revoca el permiso que otra persona del negocio está usando con la misma
-- cuenta de Google (ARCHITECTURE.md §7.1).
--
-- Revocar en Google anula el permiso entero de la cuenta de Google, así que dos cuentas del panel con el mismo Google lo
-- comparten. El panel no puede leer `config`: estas dos funciones le dan la cuenta de Google de una conexión y le
-- contestan si queda otra que la use, las dos solo dentro del negocio del contexto. Es la pregunta que el retiro
-- automático ya hace en `retiro_calendar_permiso_en_uso`.
--
-- No es destructiva. Volver atrás: volver antes el código del dashboard y borrar las dos funciones.

create function public.calendar_cuenta_google_de(p_professional_id uuid)
returns text
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;
  return (select i.config ->> 'cuenta_google'
            from public.tenant_integrations i
           where i.tenant_id = v_ctx and i.integration_type = 'google_calendar'
             and i.professional_id = p_professional_id);
end
$$;

-- Usa el permiso una conexión de esa cuenta de Google o un retiro pendiente que todavía tenga eventos por borrar.
create function public.calendar_cuenta_google_en_uso(p_cuenta_google text)
returns boolean
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;
  return exists (select 1 from public.tenant_integrations i
                  where i.tenant_id = v_ctx and i.integration_type = 'google_calendar'
                    and i.config ->> 'cuenta_google' = p_cuenta_google)
      or exists (select 1 from public.calendar_retiros r
                  where r.tenant_id = v_ctx and r.cuenta_google = p_cuenta_google and r.estado = 'pendiente'
                    and exists (select 1 from public.calendar_retiro_eventos e
                                 where e.retiro_id = r.id and e.tenant_id = v_ctx));
end
$$;

revoke all on function public.calendar_cuenta_google_de(uuid), public.calendar_cuenta_google_en_uso(text)
  from public, anon, authenticated, service_role;
grant execute on function public.calendar_cuenta_google_de(uuid), public.calendar_cuenta_google_en_uso(text)
  to dashboard_service;
