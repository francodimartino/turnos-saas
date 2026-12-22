-- FORCE ROW LEVEL SECURITY en todas las tablas de public con RLS, con excepciones documentadas para las funciones que
-- cruzan negocios a propósito (docs/force-rls.md: lista, motivo de cada función y tablas que abre cada capacidad).
--
-- Sin FORCE el dueño de las tablas (que es también el dueño de las funciones SECURITY DEFINER) ignora las policies: una
-- consulta sin filtro de negocio dentro de una función definer filtraría datos entre negocios sin que nada lo note. Con
-- FORCE el dueño queda sujeto a RLS:
--   * las funciones definer que operan dentro de un negocio siguen igual: exigen app.current_tenant_id y la policy
--     tenant_isolation (que no tiene `to`, vale para todos los roles) las limita a ese negocio;
--   * las que cruzan negocios a propósito declaran una capacidad con `set application_name = 'cruza_negocios:<capacidad>'`
--     (vale solo mientras corre la función y lo que ella llame; no se usa una variable personalizada porque Postgres exige
--     ser superusuario para fijarla en la configuración de una función), y cada tabla que esa capacidad necesita tiene una policy solo para
--     el dueño de la tabla que acepta esa capacidad. Es la salida menos amplia: no hay rol con BYPASSRLS, no se baja la
--     policy de los roles de la aplicación, y una función nueva sin la capacidad no ve ninguna fila (falla cerrada).
-- El pgTAP turnos_94 prueba todo con un dueño sin BYPASSRLS y falla si aparece una función con la capacidad que no está
-- en la lista; turnos_93 falla si una tabla con tenant_id queda sin FORCE.
--
-- No es destructiva: no borra ni modifica datos. Es idempotente.

do $$
declare
  r record;
  v_oid regprocedure;
  v_hallada boolean;
  v_dueno text;
  v_condicion text;
begin
  -- 1. FORCE en toda tabla de public con RLS
  for r in
    select c.oid::regclass::text as tabla
      from pg_class c
     where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p') and c.relrowsecurity
  loop
    execute format('alter table %s force row level security', r.tabla);
  end loop;

  -- 2. Funciones que cruzan negocios: cada una declara su capacidad (se aplica a todas las sobrecargas definer)
  for r in
    select * from (values
      ('list_tenants_due_for_purge', 'purga'),
      ('begin_tenant_purge', 'purga'),
      ('purge_tenant_data', 'purga'),
      ('mark_tenant_purged', 'purga'),
      ('unlink_platform_admin_accounts', 'purga'),
      ('borrar_claves_reserva_web_de_tenant_purgado', 'purga'),
      ('borrar_datos_web_de_tenant_purgado', 'purga'),
      ('borrar_fallos_codigo_web_de_tenant_purgado', 'purga'),
      ('borrar_reservas_web_ip_de_tenant_purgado', 'purga'),
      ('prune_inbound_messages', 'purga'),
      ('prune_bot_sessions', 'purga'),
      ('prune_notification_outbox', 'purga'),
      ('podar_datos_web_vencidos', 'purga'),
      ('list_calendar_scrubs_pending', 'purga'),
      ('record_calendar_scrub_result', 'purga'),
      ('calendar_scrub_targets', 'purga'),
      ('calendar_scrub_debe_limpiarse', 'purga'),
      ('expire_pending_bookings', 'vencimiento'),
      ('revert_expired_booking_changes', 'vencimiento'),
      ('tenants_con_vencimientos', 'vencimiento'),
      ('consume_oauth_state_nonce', 'purga'),
      ('claim_notification_outbox', 'outbox'),
      ('custom_access_token_hook', 'resolucion'),
      ('resolve_inbound_tenant', 'resolucion'),
      ('resolver_slug_tenant', 'resolucion'),
      ('registrar_pedido_codigo_global', 'resolucion'),
      ('store_tenant_integration', 'plataforma'),
      ('cambiar_slug_tenant', 'plataforma'),
      ('discard_calendar_scrub', 'plataforma'),
      ('audit_chain_heads', 'plataforma'),
      ('verify_audit_chain', 'plataforma'),
      ('tenants_validar_slug', 'plataforma'),
      ('tenants_borrar_slugs_anteriores', 'plataforma')
    ) as v(fn, cap)
  loop
    v_hallada := false;
    for v_oid in
      select p.oid::regprocedure
        from pg_proc p
       where p.pronamespace = 'public'::regnamespace and p.proname = r.fn and p.prosecdef
    loop
      execute format('alter function %s set application_name = %L', v_oid, 'cruza_negocios:' || r.cap);
      v_hallada := true;
    end loop;
    if not v_hallada then
      raise exception 'no existe la función SECURITY DEFINER public.%', r.fn;
    end if;
  end loop;

  -- 3. Policies de cruce, solo para el dueño de cada tabla y solo para las capacidades que la tocan
  for r in
    select * from (values
      ('audit_log', array['purga', 'vencimiento', 'outbox', 'plataforma'], array[]::text[]),
      ('avisos_negocio_config', array['purga'], array[]::text[]),
      ('booking_packs', array['purga', 'vencimiento'], array[]::text[]),
      ('bookings', array['purga', 'vencimiento', 'outbox', 'plataforma'], array[]::text[]),
      ('bot_sessions', array['purga'], array[]::text[]),
      ('canales_cliente', array['purga', 'vencimiento'], array[]::text[]),
      ('claves_reserva_web', array['purga'], array[]::text[]),
      ('codigos_web', array['purga'], array[]::text[]),
      ('end_customers', array['purga', 'vencimiento', 'outbox'], array[]::text[]),
      ('fallos_codigo_web', array['purga'], array[]::text[]),
      ('inbound_messages', array['purga'], array[]::text[]),
      ('notification_outbox', array['purga', 'vencimiento', 'outbox'], array[]::text[]),
      ('notifications_log', array['purga'], array[]::text[]),
      ('oauth_state_nonces', array['purga'], array[]::text[]),
      ('payments', array['purga'], array[]::text[]),
      ('pedidos_codigo_web_global', array['resolucion'], array[]::text[]),
      ('platform_admins', array['purga'], array['resolucion']),
      ('platform_settings', array['purga'], array[]::text[]),
      ('professionals', array['purga', 'vencimiento'], array[]::text[]),
      ('reservas_web_ip', array['purga'], array[]::text[]),
      ('sesiones_web', array['purga'], array[]::text[]),
      ('slugs_anteriores', array['purga', 'plataforma'], array['resolucion']),
      ('tenant_integrations', array['purga', 'outbox', 'plataforma'], array['resolucion']),
      ('tenant_user_permissions', array['purga'], array[]::text[]),
      ('tenant_users', array['purga'], array['resolucion']),
      ('tenants', array['purga', 'vencimiento', 'plataforma'], array['resolucion'])
    ) as v(tabla, caps, lectura)
  loop
    v_dueno := format('pg_has_role(current_user, (select c.relowner from pg_class c where c.oid = %L::regclass), ''USAGE'')',
                      'public.' || r.tabla);
    execute format('drop policy if exists dueno_cruza_negocios on public.%I', r.tabla);
    execute format('drop policy if exists dueno_resolucion on public.%I', r.tabla);
    if cardinality(r.caps) > 0 then
      v_condicion := format('%s and current_setting(''application_name'', true) = any (%L::text[])',
                         v_dueno, (select array_agg('cruza_negocios:' || c) from unnest(r.caps) c));
      execute format('create policy dueno_cruza_negocios on public.%I using (%s) with check (%s)',
                     r.tabla, v_condicion, v_condicion);
    end if;
    if cardinality(r.lectura) > 0 then
      v_condicion := format('%s and current_setting(''application_name'', true) = any (%L::text[])',
                         v_dueno, (select array_agg('cruza_negocios:' || c) from unnest(r.lectura) c));
      execute format('create policy dueno_resolucion on public.%I for select using (%s)', r.tabla, v_condicion);
    end if;
  end loop;
end
$$;
