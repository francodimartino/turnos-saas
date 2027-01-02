-- Meta-test de TODAS las funciones SECURITY DEFINER del esquema public (se recorren por pg_proc, no por una
-- lista de las que ya existen): cada una fija search_path vacio, no tiene EXECUTE para PUBLIC/anon/
-- authenticated/service_role y su EXECUTE coincide exactamente con el allowlist de abajo. Una funcion
-- SECURITY DEFINER nueva sin entrada en el allowlist hace fallar el test: quien la crea tiene que declarar
-- aca que roles de aplicacion pueden ejecutarla. Los default privileges de funciones del rol de migraciones
-- tampoco otorgan EXECUTE a nadie.
-- Sin excepciones al search_path: ninguna funcion SECURITY DEFINER necesita un search_path distinto de vacio.
begin;
select plan(14);

-- Registro de funciones SECURITY DEFINER esperadas (una entrada por nombre).
create temp table definer_esperadas (fn text primary key);
insert into definer_esperadas values
  ('custom_access_token_hook'), ('write_audit_log'), ('audit_log_append'), ('tenant_users_conocer_identidad'),
  ('resolve_inbound_tenant'), ('find_integration'), ('get_integration_secret'), ('get_integration_webhook_secret'),
  ('store_tenant_integration'), ('store_professional_integration'), ('delete_professional_integration'),
  ('pseudonymize_channel_user'), ('find_dormant_end_customer'), ('anonymize_end_customer'), ('contar_reservas_de_fichas_borradas'),
  ('record_notification_attempt'), ('consume_oauth_state_nonce'),
  ('list_tenants_due_for_purge'), ('begin_tenant_purge'), ('purge_tenant_data'), ('mark_tenant_purged'),
  ('prune_inbound_messages'), ('expire_pending_bookings'), ('prune_bot_sessions'), ('tenants_con_vencimientos'),
  ('calendar_scrub_targets'), ('get_tenant_staff_identity'),
  ('calendar_retiros_borrar_secret'), ('iniciar_retiro_calendar'), ('professionals_baja_retira_calendar'), ('tenant_users_baja_retira_calendar'), ('professionals_cambio_de_cuenta_retira_calendar'), ('retirar_calendar_sin_permiso'), ('tenant_users_sin_permiso_retira_calendar'), ('tenant_user_permissions_sin_permiso_retira_calendar'), ('bookings_evento_tras_retiro'), ('reclamar_retiro_calendar'), ('eventos_retiro_calendar'), ('marcar_evento_retirado'), ('retiro_calendar_permiso_en_uso'), ('reprogramar_retiro_calendar'), ('cerrar_retiro_calendar'), ('borrar_retiros_calendar_de_tenant_purgado'), ('calendar_conexiones_registrar'), ('verify_audit_chain'),
  ('release_expired_pending_overlaps'), ('list_calendar_scrubs_pending'), ('record_calendar_scrub_result'),
  ('unlink_platform_admin_accounts'), ('discard_calendar_scrub'), ('audit_chain_heads'),
  ('marcar_borrado_reaplicado'),
  ('enqueue_notification'), ('enqueue_notification_con_origen'), ('complete_notification_outbox'), ('claim_notification_outbox'),
  ('prune_notification_outbox'), ('resolve_outbox_delivery'), ('revert_expired_booking_changes'),
  ('avisos_negocio_destinatarios_email'), ('avisos_negocio_verificar_tenant'), ('avisos_negocio_exigir_destinatario'),
  ('reactivate_end_customer'), ('unir_end_customers'), ('confirmar_telefono_cliente'),
  ('borrar_sesiones_web_de_ficha_anonimizada'), ('cerrar_acceso_de_ficha_con_email_cambiado'),
  ('borrar_datos_web_de_tenant_purgado'), ('borrar_solicitudes_cambio_email_de_tenant_purgado'),
  ('vaciar_restos_de_tenant_purgado'),
  ('borrar_claves_idempotencia_panel_de_tenant_purgado'), ('borrar_claves_idempotencia_panel_de_ficha_anonimizada'),
  ('borrar_rechazos_de_ficha_anonimizada'),
  ('borrar_resultados_de_cambio_de_ficha_anonimizada'),
  ('podar_codigos_web_del_tenant'), ('podar_datos_web_vencidos'),
  ('borrar_lista_espera_de_ficha_anonimizada'), ('podar_lista_espera_vencida'),
  ('bookings_cuidar_enlaces'), ('borrar_enlaces_de_ficha_anonimizada'), ('podar_enlaces_turno_vencidos'),
  ('borrar_envios_de_ficha_anonimizada'), ('podar_envios_manuales_vencidos'),
  ('podar_pedidos_codigo_web_global'),
  ('podar_fallos_codigo_web_del_tenant'), ('borrar_fallos_codigo_web_de_tenant_purgado'),
  ('registrar_pedido_codigo_global'),
  ('podar_reservas_web_ip_del_tenant'), ('borrar_reservas_web_ip_de_tenant_purgado'),
  ('reclamar_clave_reserva_web'), ('borrar_claves_reserva_web_de_tenant_purgado'),
  ('tenants_validar_slug'), ('tenants_borrar_slugs_anteriores'), ('resolver_slug_tenant'), ('cambiar_slug_tenant'),
  ('outbox_destinatarios'), ('registrar_entrega_outbox'), ('registrar_entrega_reclamada'), ('encolar_aviso_negocio'),
  ('consultar_entregas_outbox'), ('cerrar_outbox_reclamado'), ('motivo_rechazo_outbox'),
  ('leer_turno_calendar'), ('guardar_evento_calendar'), ('registrar_fallo_calendar'), ('calendar_reclamo_vigente'), ('registrar_sobrante_calendar'), ('calendar_registrar_fallo'),
  ('calendar_turno_a_limpiar'), ('calendar_scrub_debe_limpiarse'), ('revoke_user_sessions'),
  ('listar_negocios_de_cuenta'), ('buscar_cuenta_por_email'), ('aceptar_pertenencia'),
  ('listar_invitaciones_de_cuenta'),
  ('cuenta_tiene_calendar_conectado'), ('descartar_solicitudes_cambio_email'),
  ('aceptar_pertenencias_al_confirmar_email'),
  ('reasignacion_de_outbox'),
  ('calendar_retiro_toma_limpiezas'), ('traspasos_de_hoy'),
  ('desconectar_calendar_en_cola'), ('calendar_cerrar_limpiados');

-- Allowlist de EXECUTE por rol de aplicacion.
-- Sin ningun EXECUTE (solo las alcanzan otras funciones o triggers): audit_log_append, pseudonymize_channel_user,
-- calendar_retiros_borrar_secret, iniciar_retiro_calendar, professionals_baja_retira_calendar,
-- tenant_users_baja_retira_calendar, professionals_cambio_de_cuenta_retira_calendar, retirar_calendar_sin_permiso,
-- tenant_users_sin_permiso_retira_calendar, tenant_user_permissions_sin_permiso_retira_calendar, bookings_evento_tras_retiro, calendar_retiro_toma_limpiezas, borrar_retiros_calendar_de_tenant_purgado, calendar_conexiones_registrar, borrar_sesiones_web_de_ficha_anonimizada, cerrar_acceso_de_ficha_con_email_cambiado,
-- borrar_datos_web_de_tenant_purgado, podar_fallos_codigo_web_del_tenant, borrar_fallos_codigo_web_de_tenant_purgado,
-- borrar_datos_web_de_tenant_purgado, podar_reservas_web_ip_del_tenant, borrar_reservas_web_ip_de_tenant_purgado,
-- borrar_claves_reserva_web_de_tenant_purgado, borrar_solicitudes_cambio_email_de_tenant_purgado,
-- vaciar_restos_de_tenant_purgado,
-- borrar_claves_idempotencia_panel_de_tenant_purgado, borrar_claves_idempotencia_panel_de_ficha_anonimizada,
-- borrar_lista_espera_de_ficha_anonimizada, bookings_cuidar_enlaces, borrar_enlaces_de_ficha_anonimizada,
-- borrar_envios_de_ficha_anonimizada, borrar_resultados_de_cambio_de_ficha_anonimizada,
-- podar_codigos_web_del_tenant, avisos_negocio_destinatarios_email, avisos_negocio_verificar_tenant,
-- avisos_negocio_exigir_destinatario, outbox_destinatarios (la usan resolve_outbox_delivery y registrar_entrega_outbox),
-- aceptar_pertenencias_al_confirmar_email (disparador sobre auth.users), tenant_users_conocer_identidad (disparador),
-- calendar_registrar_fallo (la usan registrar_fallo_calendar y claim_notification_outbox), calendar_turno_a_limpiar (la
-- regla de qué evento puede tener un nombre que ya no debe estar: la usan las funciones de Calendar).
create temp table esperado (fn text, rol text);
insert into esperado values
  ('reclamar_retiro_calendar', 'enviador'),
  ('eventos_retiro_calendar', 'enviador'),
  ('marcar_evento_retirado', 'enviador'),
  ('retiro_calendar_permiso_en_uso', 'enviador'),
  ('reprogramar_retiro_calendar', 'enviador'),
  ('cerrar_retiro_calendar', 'enviador'),
  ('custom_access_token_hook', 'supabase_auth_admin'),
  ('write_audit_log', 'bot_service'), ('write_audit_log', 'dashboard_service'),
  ('write_audit_log', 'platform_admin'), ('write_audit_log', 'purge_job'), ('write_audit_log', 'web_reservas'),
  ('resolve_inbound_tenant', 'bot_service'),
  ('find_integration', 'bot_service'), ('find_integration', 'dashboard_service'),
  ('find_integration', 'enviador'),
  ('get_integration_secret', 'bot_service'), ('get_integration_secret', 'dashboard_service'),
  ('get_integration_secret', 'purge_job'),
  ('get_integration_secret', 'enviador'),
  ('get_integration_webhook_secret', 'bot_service'),
  ('store_tenant_integration', 'platform_admin'),
  ('store_professional_integration', 'dashboard_service'),
  ('delete_professional_integration', 'dashboard_service'),
  ('find_dormant_end_customer', 'bot_service'),
  ('contar_reservas_de_fichas_borradas', 'bot_service'),
  ('anonymize_end_customer', 'bot_service'), ('anonymize_end_customer', 'dashboard_service'),
  ('anonymize_end_customer', 'web_reservas'),
  ('record_notification_attempt', 'bot_service'), ('record_notification_attempt', 'dashboard_service'),
  ('record_notification_attempt', 'enviador'),
  ('consume_oauth_state_nonce', 'dashboard_service'),
  ('list_tenants_due_for_purge', 'purge_job'), ('begin_tenant_purge', 'purge_job'),
  ('purge_tenant_data', 'purge_job'), ('mark_tenant_purged', 'purge_job'),
  ('marcar_borrado_reaplicado', 'purge_job'),
  ('prune_inbound_messages', 'purge_job'),
  ('expire_pending_bookings', 'scheduler_job'), ('prune_bot_sessions', 'scheduler_job'),
  ('tenants_con_vencimientos', 'scheduler_job'),
  ('calendar_scrub_targets', 'bot_service'), ('calendar_scrub_targets', 'dashboard_service'),
  ('calendar_scrub_targets', 'platform_admin'), ('calendar_scrub_targets', 'purge_job'),
  ('get_tenant_staff_identity', 'dashboard_service'), ('get_tenant_staff_identity', 'platform_admin'),
  ('verify_audit_chain', 'platform_admin'),
  ('release_expired_pending_overlaps', 'bot_service'), ('release_expired_pending_overlaps', 'dashboard_service'),
  ('release_expired_pending_overlaps', 'web_reservas'),
  ('list_calendar_scrubs_pending', 'purge_job'), ('list_calendar_scrubs_pending', 'platform_admin'), ('record_calendar_scrub_result', 'purge_job'),
  ('unlink_platform_admin_accounts', 'purge_job'),
  ('enqueue_notification', 'bot_service'), ('enqueue_notification', 'dashboard_service'),
  ('enqueue_notification', 'web_reservas'),
  ('enqueue_notification_con_origen', 'bot_service'), ('enqueue_notification_con_origen', 'dashboard_service'),
  ('enqueue_notification_con_origen', 'web_reservas'),
  ('complete_notification_outbox', 'bot_service'), ('complete_notification_outbox', 'dashboard_service'),
  ('complete_notification_outbox', 'enviador'), ('cerrar_outbox_reclamado', 'enviador'),
  ('claim_notification_outbox', 'enviador'),
  ('prune_notification_outbox', 'scheduler_job'),
  ('resolve_outbox_delivery', 'enviador'),
  ('registrar_entrega_outbox', 'enviador'), ('registrar_entrega_reclamada', 'enviador'),
  ('reasignacion_de_outbox', 'enviador'),
  ('traspasos_de_hoy', 'dashboard_service'),
  ('encolar_aviso_negocio', 'bot_service'), ('encolar_aviso_negocio', 'dashboard_service'),
  ('encolar_aviso_negocio', 'web_reservas'),
  ('consultar_entregas_outbox', 'enviador'),
  ('motivo_rechazo_outbox', 'enviador'),
  ('calendar_scrub_debe_limpiarse', 'purge_job'),
  ('revoke_user_sessions', 'platform_admin'),
  ('leer_turno_calendar', 'enviador'), ('guardar_evento_calendar', 'enviador'),
  ('registrar_fallo_calendar', 'enviador'), ('calendar_reclamo_vigente', 'enviador'), ('registrar_sobrante_calendar', 'enviador'),
  ('revert_expired_booking_changes', 'scheduler_job'),
  ('unir_end_customers', 'dashboard_service'),
  ('confirmar_telefono_cliente', 'dashboard_service'),
  ('discard_calendar_scrub', 'platform_admin'),
  ('reactivate_end_customer', 'bot_service'),
  ('audit_chain_heads', 'purge_job'), ('audit_chain_heads', 'platform_admin'),
  ('cambiar_slug_tenant', 'platform_admin'),
  ('resolver_slug_tenant', 'web_reservas'),
  ('listar_negocios_de_cuenta', 'dashboard_service'), ('aceptar_pertenencia', 'dashboard_service'),
  ('listar_invitaciones_de_cuenta', 'dashboard_service'),
  ('cuenta_tiene_calendar_conectado', 'dashboard_service'), ('descartar_solicitudes_cambio_email', 'dashboard_service'),
  ('desconectar_calendar_en_cola', 'dashboard_service'),
  ('calendar_cerrar_limpiados', 'bot_service'), ('calendar_cerrar_limpiados', 'dashboard_service'),
  ('calendar_cerrar_limpiados', 'purge_job'),
  ('buscar_cuenta_por_email', 'dashboard_service'), ('buscar_cuenta_por_email', 'platform_admin'),
  ('registrar_pedido_codigo_global', 'web_reservas'),
  ('reclamar_clave_reserva_web', 'web_reservas'),
  ('podar_datos_web_vencidos', 'scheduler_job'),
  ('podar_lista_espera_vencida', 'scheduler_job'),
  ('podar_enlaces_turno_vencidos', 'scheduler_job'),
  ('podar_envios_manuales_vencidos', 'scheduler_job'),
  ('podar_pedidos_codigo_web_global', 'scheduler_job');

-- Vistas de deteccion sobre pg_proc: se usan sobre el esquema real y, mas abajo, sobre una funcion
-- de prueba mal hecha para comprobar que el meta-test realmente falla.
create temp view v_definer as
  select p.oid, p.proname, p.proowner, p.proconfig, p.proacl
    from pg_proc p
   where p.pronamespace = 'public'::regnamespace and p.prosecdef;

create temp view v_sin_registro as
  select d.proname from v_definer d
   where not exists (select 1 from definer_esperadas e where e.fn = d.proname);

create temp view v_sin_search_path as
  select d.proname from v_definer d
   where not exists (select 1 from unnest(coalesce(d.proconfig, '{}')) c
                      where c in ('search_path=""', 'search_path='));

-- EXECUTE efectivo por rol (el dueño de la función no cuenta)
create temp view v_acls as
  select d.proname as fn,
         case a.grantee when 0 then 'PUBLIC' else a.grantee::regrole::text end as rol
    from v_definer d
   cross join lateral aclexplode(coalesce(d.proacl, acldefault('f', d.proowner))) a
   where a.privilege_type = 'EXECUTE'
     and a.grantee <> d.proowner;

create temp view v_acl_sobrante as
  select fn, rol from v_acls except select fn, rol from esperado;

-- Cobertura: cada SECURITY DEFINER de public esta en el registro, y cada entrada del registro existe
select is_empty($$select proname from v_sin_registro$$,
  'toda funcion SECURITY DEFINER de public figura en el allowlist (una nueva sin entrada hace fallar este test)');
select is_empty(
  $$select fn from definer_esperadas except select proname from v_definer$$,
  'toda entrada del allowlist existe y es SECURITY DEFINER');
select is_empty(
  $$select proname from v_definer group by proname having count(*) > 1$$,
  'ninguna funcion SECURITY DEFINER tiene sobrecargas que escapen al meta-test');

select is_empty($$select proname from v_sin_search_path$$,
  'toda funcion SECURITY DEFINER fija search_path vacio');

-- EXECUTE real vs allowlist, en ambos sentidos
select is_empty($$select fn, rol from v_acl_sobrante$$,
  'ninguna SECURITY DEFINER tiene EXECUTE fuera del allowlist (ni PUBLIC/anon/authenticated/service_role)');
select is_empty(
  $$select fn, rol from esperado except select fn, rol from v_acls$$,
  'cada rol del allowlist tiene el EXECUTE que le corresponde');

-- El meta-test detecta lo malo: una funcion de prueba sin search_path, con EXECUTE a PUBLIC y sin entrada en el
-- allowlist (se revierte con el rollback final).
create function public.zz_meta_test_funcion_mala() returns int
  language sql security definer as 'select 1';
grant execute on function public.zz_meta_test_funcion_mala() to public;

select isnt_empty($$select proname from v_sin_registro where proname = 'zz_meta_test_funcion_mala'$$,
  'detecta una SECURITY DEFINER sin entrada en el allowlist');
select isnt_empty($$select proname from v_sin_search_path where proname = 'zz_meta_test_funcion_mala'$$,
  'detecta una SECURITY DEFINER sin search_path');
select isnt_empty(
  $$select fn from v_acl_sobrante where fn = 'zz_meta_test_funcion_mala' and rol = 'PUBLIC'$$,
  'detecta una SECURITY DEFINER con EXECUTE a PUBLIC');

-- default privileges de funciones del rol de migraciones: nada para PUBLIC ni los roles de Supabase
select is_empty(
  $$select d.defaclrole::regrole, r.rolname
      from pg_default_acl d
     cross join lateral aclexplode(d.defaclacl) a
      left join pg_roles r on r.oid = a.grantee
     where d.defaclobjtype = 'f'
       and d.defaclrole = (select relowner from pg_class where oid = 'public.tenants'::regclass)
       and d.defaclnamespace in (0, 'public'::regnamespace)
       and (a.grantee = 0 or r.rolname in ('anon', 'authenticated', 'service_role'))$$,
  'los default privileges de funciones del rol de migraciones no otorgan EXECUTE a PUBLIC/anon/authenticated/service_role');

-- scheduler_job solo ejecuta lo que usa el job de vencimiento: no lee secretos de Vault ni consume el outbox
select ok(not has_function_privilege('scheduler_job', 'public.get_integration_secret(uuid)', 'execute')
          and not has_function_privilege('scheduler_job', 'public.find_integration(text, uuid)', 'execute')
          and not has_function_privilege('scheduler_job', 'public.claim_notification_outbox(integer, integer, integer)', 'execute'),
  'scheduler_job no puede ejecutar get_integration_secret, find_integration ni claim_notification_outbox');
select is(
  (select string_agg(fn, ',' order by fn) from v_acls where rol = 'scheduler_job'),
  'expire_pending_bookings,podar_datos_web_vencidos,podar_enlaces_turno_vencidos,podar_envios_manuales_vencidos,podar_lista_espera_vencida,podar_pedidos_codigo_web_global,prune_bot_sessions,prune_notification_outbox,revert_expired_booking_changes,tenants_con_vencimientos',
  'scheduler_job ejecuta exactamente las funciones del job de vencimiento');
-- purge_job conserva get_integration_secret; platform_admin ya no lo ejecuta ni anonimiza clientes
select ok(has_function_privilege('purge_job', 'public.get_integration_secret(uuid)', 'execute')
          and not has_function_privilege('platform_admin', 'public.get_integration_secret(uuid)', 'execute')
          and not has_function_privilege('platform_admin', 'public.anonymize_end_customer(uuid)', 'execute'),
  'purge_job conserva get_integration_secret; platform_admin pierde get_integration_secret y anonymize_end_customer');

-- ninguna funcion trigger de public es ejecutable por PUBLIC/anon/authenticated/service_role
select is_empty(
  $$select p.proname from pg_proc p
     cross join unnest(array['anon', 'authenticated', 'service_role']) r
     where p.pronamespace = 'public'::regnamespace and p.prorettype = 'trigger'::regtype
       and has_function_privilege(r, p.oid, 'execute')
     union all
     select p.proname from pg_proc p
      cross join lateral aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
      where p.pronamespace = 'public'::regnamespace and p.prorettype = 'trigger'::regtype and a.grantee = 0$$,
  'las funciones trigger de public no tienen EXECUTE para PUBLIC, anon, authenticated ni service_role');

select * from finish();
rollback;
