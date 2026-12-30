-- Dos cosas que son de la CUENTA y no de un negocio y que la RLS no deja resolver: `listar_negocios_de_cuenta` solo
-- devuelve las pertenencias vigentes, y acá hay que mirar TODAS (también las desactivadas, las pendientes y las de
-- negocios suspendidos), porque pueden volver. Van por funciones SECURITY DEFINER con la capacidad `resolucion`
-- (docs/force-rls.md):
--
--   * cuenta_tiene_calendar_conectado(): ¿algún profesional vinculado a la cuenta, en cualquiera de sus negocios, tiene
--     su Google Calendar conectado? El panel la consulta antes de revocar el permiso en Google, que es uno por cuenta de
--     Google y no por negocio.
--   * descartar_solicitudes_cambio_email(): borra las solicitudes de cambio de email sin usar de la cuenta en todos sus
--     negocios, antes de guardar la nueva. Toma un candado de transacción por cuenta: dos pedidos simultáneos desde
--     negocios distintos hacen fila y queda vigente solo la última.
--
-- Las dos toman la cuenta de app.current_actor_id (nunca de un parámetro) y fallan si no hay ninguna. No devuelven nada
-- de ningún negocio: un booleano o nada. La capacidad solo abre la lectura de las fichas de la cuenta; cada negocio se
-- lee y se escribe con su propio contexto, que limita la policy tenant_isolation, y el contexto queda como estaba.
--
-- No es destructiva: solo crea dos funciones. Cómo volver atrás:
--   drop function public.cuenta_tiene_calendar_conectado();
--   drop function public.descartar_solicitudes_cambio_email();

create function public.cuenta_tiene_calendar_conectado()
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
set application_name = 'cruza_negocios:resolucion'
as $$
declare
  v_actor uuid := nullif(current_setting('app.current_actor_id', true), '')::uuid;
  v_previo text := current_setting('app.current_tenant_id', true);
  v_ficha record;
  v_conectado boolean := false;
begin
  if v_actor is null then
    raise exception 'falta la cuenta en el contexto' using errcode = 'insufficient_privilege';
  end if;

  for v_ficha in
    select tu.id, tu.tenant_id from public.tenant_users tu where tu.auth_user_id = v_actor order by tu.tenant_id
  loop
    perform pg_catalog.set_config('app.current_tenant_id', v_ficha.tenant_id::text, true);
    select exists (
      select 1
        from public.professionals p
        join public.tenant_integrations i on i.tenant_id = p.tenant_id and i.professional_id = p.id
       where p.tenant_id = v_ficha.tenant_id
         and p.tenant_user_id = v_ficha.id
         and i.integration_type = 'google_calendar'
    ) into v_conectado;
    exit when v_conectado;
  end loop;

  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  return v_conectado;
end
$$;

revoke all on function public.cuenta_tiene_calendar_conectado() from public, anon, authenticated, service_role;
grant execute on function public.cuenta_tiene_calendar_conectado() to dashboard_service;

create function public.descartar_solicitudes_cambio_email()
returns void
language plpgsql
volatile
security definer
set search_path = ''
set application_name = 'cruza_negocios:resolucion'
as $$
declare
  v_actor uuid := nullif(current_setting('app.current_actor_id', true), '')::uuid;
  v_previo text := current_setting('app.current_tenant_id', true);
  v_ficha record;
begin
  if v_actor is null then
    raise exception 'falta la cuenta en el contexto' using errcode = 'insufficient_privilege';
  end if;
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('cambio_email:' || v_actor::text, 0));

  for v_ficha in
    select tu.id, tu.tenant_id from public.tenant_users tu where tu.auth_user_id = v_actor order by tu.tenant_id
  loop
    perform pg_catalog.set_config('app.current_tenant_id', v_ficha.tenant_id::text, true);
    delete from public.solicitudes_cambio_email s
     where s.tenant_id = v_ficha.tenant_id and s.tenant_user_id = v_ficha.id and s.usada_at is null;
  end loop;

  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
end
$$;

revoke all on function public.descartar_solicitudes_cambio_email() from public, anon, authenticated, service_role;
grant execute on function public.descartar_solicitudes_cambio_email() to dashboard_service;
