-- Desconectar el Google Calendar a mano y borrar a un profesional anotan la revocación en la cola de retiros
-- (ARCHITECTURE.md §7.1), en la misma transacción que borra la conexión: si el proceso que atendió el pedido se
-- reinicia, la revocación no se pierde. La termina el enviador, que decide al ejecutarla si el permiso sigue en uso.
--
-- A diferencia de una baja, este retiro no borra eventos (`sin_eventos`): desconectar deja el calendario como está.
-- No recibe los eventos que se guarden después ni toma ni cierra las limpiezas pendientes del perfil.
--
-- No borra datos. Volver atrás: volver antes el código; borrar `desconectar_calendar_en_cola`, recrear las funciones y
-- los disparadores como en 20260103005750, 20260103005690, 20260103005720, y quitar la columna.

alter table public.calendar_retiros add column sin_eventos boolean not null default false;
-- El panel muestra el último retiro automático y tiene que saber cuál no lo es.
grant select (sin_eventos) on public.calendar_retiros to dashboard_service;

drop trigger calendar_retiros_toma_limpiezas on public.calendar_retiros;
create constraint trigger calendar_retiros_toma_limpiezas
  after insert on public.calendar_retiros
  deferrable initially deferred
  for each row when (not new.sin_eventos)
  execute function public.calendar_retiro_toma_limpiezas();

drop trigger calendar_retiros_cierra_limpiezas on public.calendar_retiros;
create trigger calendar_retiros_cierra_limpiezas
  after update of estado on public.calendar_retiros
  for each row when (old.estado = 'pendiente' and new.estado <> 'pendiente' and not new.sin_eventos)
  execute function public.calendar_retiro_toma_limpiezas();

-- Borra la conexión del negocio del contexto y deja su credencial en la cola. Devuelve el id que tenía la integración,
-- o nulo si no había.
create function public.desconectar_calendar_en_cola(p_professional_id uuid)
returns uuid
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_actor_id uuid := nullif(current_setting('app.current_actor_id', true), '')::uuid;
  v_id uuid;
  v_secret_id uuid;
  v_autor uuid;
  v_vinculada uuid;
  v_cuenta_google text;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;
  -- el mismo lock que toman el guardado y los retiros automáticos
  perform pg_catalog.pg_advisory_xact_lock(
    pg_catalog.hashtextextended('google_calendar:' || p_professional_id::text, 0));

  delete from public.tenant_integrations ti
   where ti.tenant_id = v_ctx
     and ti.integration_type = 'google_calendar'
     and ti.professional_id = p_professional_id
  returning ti.id, ti.secret_id, ti.conectada_por, ti.config ->> 'cuenta_google'
    into v_id, v_secret_id, v_autor, v_cuenta_google;
  if not found then
    return null;
  end if;

  if v_secret_id is not null then
    v_vinculada := (
      select u.auth_user_id
        from public.professionals p
        join public.tenant_users u on u.id = p.tenant_user_id and u.tenant_id = p.tenant_id
       where p.tenant_id = v_ctx and p.id = p_professional_id);
    -- Sin eventos que borrar no hay escrituras en vuelo que esperar: se atiende en la próxima pasada.
    insert into public.calendar_retiros
      (tenant_id, professional_id, cuenta, cuenta_vinculada, cuenta_google, secret_id, proximo_intento_at, vence_at,
       sin_eventos)
    values (v_ctx, p_professional_id, coalesce(v_autor, v_vinculada), v_vinculada, v_cuenta_google, v_secret_id,
            now(), now() + interval '24 hours', true);
  end if;

  perform public.audit_log_append(
    v_ctx, 'staff', v_actor_id, 'disconnect_google_calendar', 'tenant_integrations', v_id,
    jsonb_build_object('professional_id', p_professional_id));

  return v_id;
end
$$;

revoke all on function public.desconectar_calendar_en_cola(uuid) from public, anon, authenticated, service_role;
grant execute on function public.desconectar_calendar_en_cola(uuid) to dashboard_service;

-- Como en 20260103005750, sin sumar eventos a un retiro que no los borra.
create or replace function public.bookings_evento_tras_retiro()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  if exists (select 1 from public.tenant_integrations ti
              where ti.tenant_id = new.tenant_id and ti.professional_id = new.professional_id
                and ti.integration_type = 'google_calendar') then
    delete from public.calendar_retiro_eventos e
     using public.calendar_retiros r, public.tenant_integrations ti
     where r.id = e.retiro_id and r.tenant_id = new.tenant_id and r.professional_id = new.professional_id
       and ti.tenant_id = new.tenant_id and ti.professional_id = new.professional_id
       and ti.integration_type = 'google_calendar'
       -- El retiro de otra cuenta de Google conserva el evento: el de la conexión nueva es otro, en otro calendario.
       and (r.cuenta_google = ti.config ->> 'cuenta_google') is not false
       and e.tenant_id = new.tenant_id and e.event_id = new.google_calendar_event_id;
  elsif pg_catalog.lower(new.time_range) > now() then
    insert into public.calendar_retiro_eventos (retiro_id, tenant_id, booking_id, event_id)
    select r.id, r.tenant_id, new.id, new.google_calendar_event_id
      from public.calendar_retiros r
     where r.tenant_id = new.tenant_id and r.professional_id = new.professional_id and r.estado = 'pendiente'
       and not r.sin_eventos  -- desconectar a mano no borra eventos
     order by r.creado_at desc
     limit 1
    on conflict do nothing;
  end if;
  return null;
end
$$;

-- Como en 20260103005750, sin revocar si el mismo perfil volvió a conectar después de desconectar a mano.
create or replace function public.retiro_calendar_permiso_en_uso(p_id uuid, p_intentos integer)
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
set application_name = 'cruza_negocios:resolucion'
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_retiro public.calendar_retiros;
  v_cuentas uuid[];
  v_ficha record;
  v_usa boolean;
begin
  select r.* into v_retiro from public.calendar_retiros r
   where r.id = p_id and r.intentos = p_intentos and r.tenant_id = v_ctx;
  if not found then
    return true;  -- sin reclamo no se revoca
  end if;
  -- Quien conectó y la cuenta del perfil: el permiso puede ser de cualquiera de las dos.
  v_cuentas := pg_catalog.array_remove(array[v_retiro.cuenta, v_retiro.cuenta_vinculada], null);
  -- Deciden las cuentas. Solo sin ninguna conocida, una conexión del mismo perfil impide revocar.
  v_usa := pg_catalog.cardinality(v_cuentas) = 0
    and exists (select 1 from public.tenant_integrations ti
                 where ti.tenant_id = v_ctx and ti.professional_id = v_retiro.professional_id
                   and ti.integration_type = 'google_calendar');
  -- Tras desconectar a mano, el mismo perfil pudo volver a conectar antes de este intento: sin saber que es otra cuenta
  -- de Google, revocar anularía el permiso recién dado.
  if not v_usa and v_retiro.sin_eventos then
    v_usa := exists (select 1 from public.tenant_integrations ti
                      where ti.tenant_id = v_ctx and ti.professional_id = v_retiro.professional_id
                        and ti.integration_type = 'google_calendar'
                        and (v_retiro.cuenta_google = ti.config ->> 'cuenta_google') is not false);
  end if;
  -- Otro retiro de la cuenta impide revocar solo mientras le queden eventos por borrar: así, con dos a la vez, el
  -- último en terminar de borrar revoca.
  if not v_usa then
    for v_ficha in
      select r.id, r.tenant_id from public.calendar_retiros r
       where (r.cuenta_google = v_retiro.cuenta_google
              or ((r.cuenta_google = v_retiro.cuenta_google) is null
                  and (r.cuenta = any (v_cuentas) or r.cuenta_vinculada = any (v_cuentas))))
         and r.id <> p_id and r.estado = 'pendiente'
    loop
      perform pg_catalog.set_config('app.current_tenant_id', v_ficha.tenant_id::text, true);
      v_usa := exists (select 1 from public.calendar_retiro_eventos e
                        where e.retiro_id = v_ficha.id and e.tenant_id = v_ficha.tenant_id);
      exit when v_usa;
    end loop;
    perform pg_catalog.set_config('app.current_tenant_id', v_ctx::text, true);
  end if;
  if not v_usa then
    -- La misma cuenta de Google puede haberla conectado otra cuenta del panel, en cualquier negocio: revocar le cortaría
    -- la conexión. Solo se devuelve sí o no.
    v_usa := exists (select 1 from public.tenant_integrations i
                      where i.integration_type = 'google_calendar'
                        and i.config ->> 'cuenta_google' = v_retiro.cuenta_google);
  end if;
  if not v_usa then
    for v_ficha in
      select tu.id, tu.tenant_id, tu.auth_user_id from public.tenant_users tu
       where tu.auth_user_id = any (v_cuentas) order by tu.tenant_id
    loop
      perform pg_catalog.set_config('app.current_tenant_id', v_ficha.tenant_id::text, true);
      v_usa := exists (select 1 from public.tenant_integrations i
                         left join public.professionals p on p.tenant_id = i.tenant_id and p.id = i.professional_id
                        where i.tenant_id = v_ficha.tenant_id and i.integration_type = 'google_calendar'
                          -- Una conexión de otra cuenta de Google conocida no usa este permiso.
                          and (v_retiro.cuenta_google = i.config ->> 'cuenta_google') is not false
                          and (i.conectada_por = v_ficha.auth_user_id or p.tenant_user_id = v_ficha.id));
      exit when v_usa;
    end loop;
    perform pg_catalog.set_config('app.current_tenant_id', v_ctx::text, true);
  end if;
  return v_usa;
end
$$;
