-- FORCE ROW LEVEL SECURITY en las tablas con datos de negocios.
--
-- Con FORCE, el dueño de la tabla (el rol de las migraciones y de las funciones SECURITY DEFINER) queda sujeto a las
-- policies igual que cualquier rol. Las funciones que cruzan negocios a propósito (purga, vencimiento, reclamo del
-- outbox, resolución por identificador y operaciones de plataforma) lo declaran con `set application_name = 'cruza_negocios:<capacidad>'`
-- en su definición, y cada tabla tiene una policy solo para su dueño que acepta esa capacidad. Lista, motivos y tablas:
-- docs/force-rls.md; este archivo repite la lista y un test de Python verifica que las dos coincidan.
--
-- Qué prueba:
--   1. toda tabla de public con RLS tiene FORCE;
--   2. la lista de excepciones es exactamente la que hay en la base (una función con la capacidad que no está en la
--      lista, o una policy de cruce fuera de lo esperado, falla), con fixtures que prueban que la regla detecta;
--   3. el dueño de las tablas queda sujeto a RLS: se reasignan las tablas y las funciones a un rol propio sin BYPASSRLS
--      (el dueño real puede tener BYPASSRLS según la plataforma, y entonces FORCE no se notaría), y se verifica que sin
--      capacidad no ve nada, que con su contexto de negocio ve solo lo suyo y que cada capacidad abre solo sus tablas;
--   4. los flujos reales de vencimiento, outbox, poda y resolución de slug siguen funcionando con ese dueño;
--   5. aislamiento entre dos negocios con los roles reales de la app, con las tablas ya en manos de ese dueño.
begin;
select plan(73);

select diag('dueño de las tablas: ' || r.rolname || ' (superuser=' || r.rolsuper || ', bypassrls=' || r.rolbypassrls || ')')
  from pg_roles r where r.oid = (select relowner from pg_class where oid = 'public.tenants'::regclass);

-- ---------------------------------------------------------------------------
-- 1. Toda tabla con RLS tiene FORCE
-- ---------------------------------------------------------------------------
select is_empty(
  $$select c.relname from pg_class c
     where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p')
       and c.relrowsecurity and not c.relforcerowsecurity$$,
  'toda tabla de public con RLS tiene FORCE ROW LEVEL SECURITY');  -- 1

-- ---------------------------------------------------------------------------
-- 2. La lista de excepciones coincide con la base
-- ---------------------------------------------------------------------------
create temp table excepciones (fn text primary key, cap text not null, motivo text not null check (length(trim(motivo)) > 0));
insert into excepciones values
  ('list_tenants_due_for_purge', 'purga', 'Lista los negocios inactivos con la gracia vencida: recorre todos los negocios.'),
  ('begin_tenant_purge', 'purga', 'Pasa un negocio a purging sin contexto de negocio: el job no entra a ninguno.'),
  ('purge_tenant_data', 'purga', 'Anonimiza y borra los datos de un negocio entero, con el negocio como parámetro y sin contexto.'),
  ('mark_tenant_purged', 'purga', 'Cierra la purga de un negocio (estado y cuentas) sin contexto.'),
  ('unlink_platform_admin_accounts', 'purga', 'Desvincula del negocio en purga las cuentas de plataforma y las que están en otros negocios: los lee todos.'),
  ('borrar_claves_reserva_web_de_tenant_purgado', 'purga', 'Disparador al purgar: borra las claves de reserva web del negocio.'),
  ('borrar_datos_web_de_tenant_purgado', 'purga', 'Disparador al purgar: borra sesiones y códigos de la web del negocio.'),
  ('borrar_fallos_codigo_web_de_tenant_purgado', 'purga', 'Disparador al purgar: borra los fallos de código del negocio.'),
  ('borrar_reservas_web_ip_de_tenant_purgado', 'purga', 'Disparador al purgar: borra los topes por IP del negocio.'),
  ('prune_inbound_messages', 'purga', 'Poda por antigüedad los mensajes entrantes de todos los negocios.'),
  ('prune_bot_sessions', 'purga', 'Poda por antigüedad las sesiones del bot de todos los negocios.'),
  ('prune_notification_outbox', 'purga', 'Poda por antigüedad el outbox de todos los negocios.'),
  ('podar_datos_web_vencidos', 'purga', 'Poda por antigüedad los datos temporales de la web de todos los negocios.'),
  ('podar_lista_espera_vencida', 'purga', 'Poda por antigüedad los pedidos de lista de espera y los avisos de hueco de todos los negocios.'),
  ('podar_enlaces_turno_vencidos', 'purga', 'Poda por antigüedad los enlaces de turno y las confirmaciones de asistencia de todos los negocios.'),
  ('podar_envios_manuales_vencidos', 'purga', 'Poda por antigüedad el registro de envíos manuales de todos los negocios.'),
  ('podar_pedidos_codigo_web_global', 'resolucion', 'Poda por antigüedad el tope general de pedidos de código: tabla sin negocio.'),
  ('list_calendar_scrubs_pending', 'purga', 'Lista las limpiezas de Calendar pendientes de todos los negocios.'),
  ('record_calendar_scrub_result', 'purga', 'Registra el resultado de una limpieza de Calendar de un negocio sin contexto.'),
  ('calendar_scrub_targets', 'purga', 'Eventos de Calendar a limpiar de un negocio en purga, sin contexto.'),
  ('calendar_scrub_debe_limpiarse', 'purga', 'Decide qué hacer con un evento a limpiar y, si su id está vigente en otra persona, cambia el del turno.'),
  ('expire_pending_bookings', 'vencimiento', 'Vence los turnos pendientes de un negocio que el job elige sin contexto.'),
  ('revert_expired_booking_changes', 'vencimiento', 'Revierte los cambios de horario vencidos de un negocio que el job elige sin contexto.'),
  ('tenants_con_vencimientos', 'vencimiento', 'Lista los negocios con turnos por vencer: recorre todos los negocios.'),
  ('consume_oauth_state_nonce', 'purga', 'Poda los nonces vencidos de todos los negocios además de registrar el del negocio en curso.'),
  ('claim_notification_outbox', 'outbox', 'El enviador reclama avisos de todos los negocios; el negocio sale de cada fila.'),
  ('custom_access_token_hook', 'resolucion', 'Resuelve el negocio de una cuenta de Auth antes de que exista contexto.'),
  ('resolve_inbound_tenant', 'resolucion', 'Resuelve el negocio de un mensaje entrante por un identificador no secreto.'),
  ('resolver_slug_tenant', 'resolucion', 'Resuelve el negocio de la web pública por su slug, sin contexto.'),
  ('listar_negocios_de_cuenta', 'resolucion', 'Lista los negocios de la cuenta del actor: una cuenta puede estar en varios y no hay contexto elegido.'),
  ('buscar_cuenta_por_email', 'resolucion', 'Resuelve la cuenta de Auth de un email, sin contexto de negocio.'),
  ('aceptar_pertenencia', 'resolucion', 'Resuelve el negocio de una invitación de la cuenta del actor, de su fila o sin cuenta a su email; la escritura va con el contexto de ese negocio.'),
  ('aceptar_pertenencias_al_confirmar_email', 'resolucion', 'Disparador al confirmar el email: cuenta las pertenencias de la cuenta y las invitaciones a su email de los negocios no dados de baja y, si hay una sola, pendiente y de su fila, la acepta con el contexto de su negocio.'),
  ('listar_invitaciones_de_cuenta', 'resolucion', 'Lista las invitaciones pendientes de la cuenta del actor, que pueden ser de varios negocios.'),
  ('registrar_pedido_codigo_global', 'resolucion', 'Tope global por email: tabla sin negocio.'),
  ('cuenta_tiene_calendar_conectado', 'resolucion', 'Dice si la cuenta del actor tiene un Calendar conectado en alguno de sus negocios, en cualquier estado; solo un booleano.'),
  ('descartar_solicitudes_cambio_email', 'resolucion', 'Borra las solicitudes de cambio de email pendientes de la cuenta del actor; cada borrado va con el contexto de su negocio.'),
  ('store_tenant_integration', 'plataforma', 'Plataforma carga la integración de un negocio puntual sin contexto.'),
  ('reclamar_retiro_calendar', 'outbox', 'El enviador reclama retiros de Calendar de todos los negocios; el negocio sale de cada fila.'),
  ('retiro_calendar_permiso_en_uso', 'resolucion', 'Dice si otra conexión de la misma cuenta, en cualquier negocio, impide revocar; solo un booleano.'),
  ('borrar_retiros_calendar_de_tenant_purgado', 'purga', 'Disparador al purgar: borra los retiros de Calendar del negocio y sus secrets.'),
  ('cambiar_slug_tenant', 'plataforma', 'Plataforma cambia el slug de un negocio puntual sin contexto.'),
  ('discard_calendar_scrub', 'plataforma', 'Plataforma descarta una limpieza de Calendar de un negocio puntual.'),
  ('audit_chain_heads', 'plataforma', 'Cabezas de la cadena de auditoría de todos los negocios.'),
  ('verify_audit_chain', 'plataforma', 'Verifica la cadena de auditoría de un negocio sin contexto.'),
  ('tenants_validar_slug', 'plataforma', 'Disparador: el slug nuevo no puede ser un enlace anterior de otro negocio.'),
  ('tenants_borrar_slugs_anteriores', 'plataforma', 'Disparador: borra los enlaces anteriores de un negocio al reasignar su slug.');

-- Tablas con policy de cruce para el dueño: capacidades de lectura y escritura, y capacidades de solo lectura.
create temp table cruce (tabla text primary key, caps text[] not null, lectura text[] not null);
insert into cruce values
  ('audit_log', array['purga', 'vencimiento', 'outbox', 'plataforma'], '{}'),
  ('avisos_hueco', array['purga'], '{}'),
  ('avisos_negocio_config', array['purga'], '{}'),
  ('booking_packs', array['purga', 'vencimiento'], '{}'),
  ('bookings', array['purga', 'vencimiento', 'outbox', 'plataforma'], '{}'),
  ('bot_sessions', array['purga'], '{}'),
  ('calendar_conexiones', array['purga'], '{}'),
  ('calendar_retiros', array['outbox', 'resolucion', 'purga'], '{}'),
  ('canales_cliente', array['purga', 'vencimiento'], '{}'),
  ('claves_idempotencia_panel', array['purga'], '{}'),
  ('claves_reserva_web', array['purga'], '{}'),
  ('codigos_web', array['purga'], '{}'),
  ('confirmaciones_turno', array['purga'], '{}'),
  ('end_customers', array['purga', 'vencimiento', 'outbox'], '{}'),
  ('enlaces_turno', array['purga'], '{}'),
  ('envios_manuales', array['purga'], '{}'),
  ('fallos_codigo_web', array['purga'], '{}'),
  ('inbound_messages', array['purga'], '{}'),
  ('lista_espera', array['purga'], '{}'),
  ('notification_outbox', array['purga', 'vencimiento', 'outbox'], '{}'),
  ('notifications_log', array['purga'], '{}'),
  ('oauth_state_nonces', array['purga'], '{}'),
  ('payments', array['purga'], '{}'),
  ('pedidos_codigo_web_global', array['resolucion'], '{}'),
  ('platform_admins', array['purga'], array['resolucion']),
  ('platform_settings', array['purga'], '{}'),
  ('professionals', array['purga', 'vencimiento'], '{}'),
  ('reservas_web_ip', array['purga'], '{}'),
  ('sesiones_web', array['purga'], '{}'),
  ('slugs_anteriores', array['purga', 'plataforma'], array['resolucion']),
  ('solicitudes_cambio_email', array['purga'], '{}'),
  ('tenant_integrations', array['purga', 'outbox', 'plataforma'], array['resolucion']),
  ('tenant_user_permissions', array['purga'], '{}'),
  ('tenant_users', array['purga'], array['resolucion']),
  ('tenants', array['purga', 'vencimiento', 'plataforma'], array['resolucion']);

-- Funciones que declaran la capacidad (en su configuración o fijándola en el cuerpo) y no están en la lista.
create temp view funciones_con_capacidad_sin_lista as
  select p.proname::text as fn
    from pg_proc p
   where p.pronamespace = 'public'::regnamespace
     and (exists (select 1 from unnest(coalesce(p.proconfig, '{}'::text[])) c where c like 'application_name=cruza_negocios:%')
          or p.prosrc ~* 'cruza_negocios')
     and not exists (
       select 1 from excepciones e
        where e.fn = p.proname
          and coalesce(p.proconfig, '{}'::text[]) @> array['application_name=cruza_negocios:' || e.cap]);

create temp view excepciones_sin_funcion as
  select e.fn from excepciones e
   where not exists (
     select 1 from pg_proc p
      where p.pronamespace = 'public'::regnamespace and p.proname = e.fn and p.prosecdef
        and coalesce(p.proconfig, '{}'::text[]) @> array['application_name=cruza_negocios:' || e.cap]);

select is_empty($$select fn from funciones_con_capacidad_sin_lista$$,
  'toda función que cruza negocios está en la lista de excepciones, con su capacidad');  -- 2
select is_empty($$select fn from excepciones_sin_funcion$$,
  'toda excepción de la lista existe como SECURITY DEFINER con su capacidad declarada');  -- 3
select is_empty(
  $$select p.proname from pg_proc p
     where p.pronamespace = 'public'::regnamespace
       and exists (select 1 from unnest(coalesce(p.proconfig, '{}'::text[])) c where c like 'application_name=cruza_negocios:%')
       and not p.prosecdef$$,
  'las funciones con capacidad son SECURITY DEFINER (en una función común la capacidad no tendría quién la use)');  -- 4

-- Policies de cruce: exactamente las tablas y capacidades esperadas, siempre atadas al dueño de la tabla.
create temp view policies_de_cruce as
  select c.tabla, p.polname::text as policy, p.polcmd::text as cmd, pg_get_expr(p.polqual, p.polrelid) as qual,
         pg_get_expr(p.polwithcheck, p.polrelid) as chequeo
    from pg_policy p
    join pg_class t on t.oid = p.polrelid
    join cruce c on c.tabla = t.relname
   where t.relnamespace = 'public'::regnamespace;

select is_empty(
  $$select t.relname, p.polname
      from pg_policy p join pg_class t on t.oid = p.polrelid
     where t.relnamespace = 'public'::regnamespace
       and (pg_get_expr(p.polqual, p.polrelid) ~ 'cruza_negocios' or pg_get_expr(p.polwithcheck, p.polrelid) ~ 'cruza_negocios')
       and not (p.polname = 'dueno_cruza_negocios' and p.polcmd = '*'
                or p.polname = 'dueno_resolucion' and p.polcmd = 'r')$$,
  'ninguna otra policy menciona la capacidad');  -- 5
select is_empty(
  $$select tabla from (
      select c.tabla, c.caps, c.lectura,
             (select pg_get_expr(p.polqual, p.polrelid) from pg_policy p
               where p.polrelid = ('public.' || c.tabla)::regclass and p.polname = 'dueno_cruza_negocios') as q,
             (select pg_get_expr(p.polqual, p.polrelid) from pg_policy p
               where p.polrelid = ('public.' || c.tabla)::regclass and p.polname = 'dueno_resolucion') as ql
        from cruce c) x
    cross join unnest(array['purga', 'vencimiento', 'outbox', 'resolucion', 'plataforma']) cap
    where (cap = any (x.caps)) <> coalesce(x.q ~ ('[{,]cruza_negocios:' || cap || '[,}]'), false)
       or (cap = any (x.lectura)) <> coalesce(x.ql ~ ('[{,]cruza_negocios:' || cap || '[,}]'), false)$$,
  'cada tabla tiene policy de cruce solo para sus capacidades (escritura y lectura)');  -- 6
select is_empty(
  $$select tabla from policies_de_cruce
     where policy in ('dueno_cruza_negocios', 'dueno_resolucion')
       and (qual !~ 'pg_has_role' or (cmd = '*' and chequeo is distinct from qual))$$,
  'las policies de cruce exigen ser el dueño de la tabla, y la de escritura aplica el mismo chequeo a lo que se escribe');  -- 7
select is_empty(
  $$select t.relname from pg_class t
     where t.relnamespace = 'public'::regnamespace and t.relkind in ('r', 'p')
       and exists (select 1 from pg_policy p where p.polrelid = t.oid and p.polname in ('dueno_cruza_negocios', 'dueno_resolucion'))
       and not exists (select 1 from cruce c where c.tabla = t.relname)$$,
  'no hay policy de cruce en tablas fuera de la lista');  -- 8

-- Fixtures: una función con la capacidad que no está en la lista se detecta; una común no.
create function public.zz_cruza_en_config() returns integer language sql security definer set search_path = ''
  set application_name = 'cruza_negocios:purga' as $$ select 1 $$;
select is((select string_agg(fn, ',') from funciones_con_capacidad_sin_lista), 'zz_cruza_en_config',
  'una función con la capacidad en su configuración que no está en la lista se detecta');  -- 9
drop function public.zz_cruza_en_config();
create function public.zz_cruza_en_cuerpo() returns integer language plpgsql security definer set search_path = ''
  as $$ begin perform set_config('application_name', 'cruza_negocios:purga', true); return 1; end $$;
select is((select string_agg(fn, ',') from funciones_con_capacidad_sin_lista), 'zz_cruza_en_cuerpo',
  'una función que fija la capacidad en su cuerpo también se detecta');  -- 10
drop function public.zz_cruza_en_cuerpo();
create function public.zz_comun() returns integer language sql security definer set search_path = '' as $$ select 1 $$;
select is_empty($$select fn from funciones_con_capacidad_sin_lista$$,
  'una función definer común no se reporta, y sin las de prueba la lista vuelve a coincidir');  -- 11
drop function public.zz_comun();

-- Auditoría por catálogo: toda función SECURITY DEFINER de public que no está en la lista de excepciones tiene que leer
-- el negocio del contexto (`app.current_tenant_id`) o figurar acá con el motivo por el que no cruza negocios. Una función
-- definer nueva que recorre negocios sin declarar la capacidad (como pasó con la poda de nonces) falla este chequeo.
create temp table definer_sin_cruce (fn text primary key, motivo text not null check (length(trim(motivo)) > 0));
insert into definer_sin_cruce values
  ('anonymize_end_customer', 'Delega en el núcleo, que exige el contexto del negocio; el cruce de la purga entra por purge_tenant_data.'),
  ('audit_log_append', 'Inserta con el negocio que recibe como parámetro; la llaman funciones con contexto o de la lista.'),
  ('avisos_negocio_destinatarios_email', 'Auxiliar de los disparadores de avisos: opera sobre el negocio de la fila.'),
  ('avisos_negocio_exigir_destinatario', 'Disparador de avisos: opera sobre el negocio de la fila.'),
  ('avisos_negocio_verificar_tenant', 'Auxiliar de los disparadores de avisos: opera sobre el negocio de la fila.'),
  ('borrar_sesiones_web_de_ficha_anonimizada', 'Disparador sobre una ficha: borra las sesiones de esa ficha y de su negocio.'),
  ('borrar_claves_idempotencia_panel_de_ficha_anonimizada', 'Disparador sobre una ficha: borra las claves de idempotencia del panel que la mencionan, en su negocio.'),
  ('borrar_rechazos_de_ficha_anonimizada', 'Disparador sobre una ficha: borra los motivos de rechazo de sus turnos, en su negocio.'),
  ('borrar_resultados_de_cambio_de_ficha_anonimizada', 'Disparador sobre una ficha: borra el resultado de los pedidos de cambio de sus turnos, en su negocio.'),
  ('desconectar_calendar_en_cola', 'Borra la conexión y anota su retiro en el negocio del contexto, que exige.'),
  ('calendar_registrar_fallo', 'La llaman el reclamo del outbox (de la lista) y la función de Calendar con contexto.'),
  ('calendar_turno_a_limpiar', 'Lee un turno de un negocio dado; la llaman funciones con contexto o de la lista.'),
  ('calendar_cerrar_limpiados', 'Cierra limpiezas de un negocio: el del contexto o, para la tarea de purga, uno que está por purgarse.'),
  ('cerrar_acceso_de_ficha_con_email_cambiado', 'Disparador sobre una ficha: cierra el acceso de esa ficha y de su negocio.'),
  ('outbox_destinatarios', 'La llaman funciones del outbox que exigen el contexto del negocio.'),
  ('podar_codigos_web_del_tenant', 'Disparador: poda por el negocio de la fila insertada.'),
  ('podar_fallos_codigo_web_del_tenant', 'Disparador: poda por el negocio de la fila insertada.'),
  ('podar_reservas_web_ip_del_tenant', 'Disparador: poda por el negocio de la fila insertada.'),
  ('calendar_retiros_borrar_secret', 'Disparador al borrar un retiro: borra el secret de esa fila.'),
  ('professionals_baja_retira_calendar', 'Disparador sobre un profesional: retira la conexión de esa fila en su negocio.'),
  ('professionals_cambio_de_cuenta_retira_calendar', 'Disparador sobre un profesional: lee cuentas y retira la conexión solo en su negocio.'),
  ('tenant_users_sin_permiso_retira_calendar', 'Disparador sobre una pertenencia: retira las conexiones de esa cuenta solo en su negocio.'),
  ('tenant_user_permissions_sin_permiso_retira_calendar', 'Disparador sobre un permiso: retira las conexiones de esa cuenta solo en el negocio de la fila.'),
  ('bookings_evento_tras_retiro', 'Disparador sobre un turno: toca solo el retiro y la conexión de su negocio.'),
  ('tenant_users_conocer_identidad', 'Disparador sobre una pertenencia: lee de Auth solo la cuenta de esa fila y la guarda en ella.'),
  ('pseudonymize_channel_user', 'No lee tablas de negocios: solo calcula un hash con la clave de Vault.'),
  ('revoke_user_sessions', 'Cierra las sesiones de una sola cuenta de owner (schema auth): no recorre negocios.'),
  ('unir_end_customers', 'Delega en el núcleo, que exige el contexto del negocio.');

create temp view definer_sin_declarar as
  select p.proname::text as fn
    from pg_proc p
   where p.pronamespace = 'public'::regnamespace and p.prosecdef
     and not exists (select 1 from excepciones e where e.fn = p.proname)
     and not exists (select 1 from definer_sin_cruce d where d.fn = p.proname)
     and p.prosrc !~* 'current_tenant_id';

select is_empty($$select fn from definer_sin_declarar$$,
  'toda función SECURITY DEFINER lee el contexto de negocio, está en la lista de excepciones o en la de las que no cruzan');  -- +1
select is_empty(
  $$select d.fn from definer_sin_cruce d
     where not exists (select 1 from pg_proc p where p.pronamespace = 'public'::regnamespace and p.proname = d.fn and p.prosecdef)
        or exists (select 1 from excepciones e where e.fn = d.fn)$$,
  'las funciones que no cruzan existen, son definer y no están además en la lista de excepciones');  -- +2
create function public.zz_cruza_sin_declarar() returns bigint language sql security definer set search_path = ''
  as $$ select count(*) from public.tenants $$;
select is((select string_agg(fn, ',') from definer_sin_declarar), 'zz_cruza_sin_declarar',
  'una función definer nueva que recorre negocios sin declararlo se detecta');  -- +3
drop function public.zz_cruza_sin_declarar();
create function public.zz_con_contexto() returns bigint language sql security definer set search_path = ''
  as $$ select count(*) from public.tenants where id = nullif(current_setting('app.current_tenant_id', true), '')::uuid $$;
select is_empty($$select fn from definer_sin_declarar$$, 'una función que lee el contexto de negocio no se reporta');  -- +4
drop function public.zz_con_contexto();

-- ---------------------------------------------------------------------------
-- 3. Datos de dos negocios (se cargan antes de cambiar de dueño)
-- ---------------------------------------------------------------------------
do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['scheduler_job', 'bot_service', 'dashboard_service', 'web_reservas', 'enviador', 'purge_job'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-000000009411', 'A', 'fuerza-a'),
  ('00000000-0000-0000-0000-000000009412', 'B', 'fuerza-b');
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-000000009421', '00000000-0000-0000-0000-000000009411', 'PA'),
  ('00000000-0000-0000-0000-000000009422', '00000000-0000-0000-0000-000000009412', 'PB');
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  ('00000000-0000-0000-0000-000000009431', '00000000-0000-0000-0000-000000009411', 'Corte', 30, 100),
  ('00000000-0000-0000-0000-000000009432', '00000000-0000-0000-0000-000000009412', 'Corte', 30, 100);
insert into public.end_customers (id, tenant_id, name) values
  ('00000000-0000-0000-0000-000000009441', '00000000-0000-0000-0000-000000009411', 'Ana'),
  ('00000000-0000-0000-0000-000000009442', '00000000-0000-0000-0000-000000009412', 'Beto');
insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) values
  ('00000000-0000-0000-0000-000000009411', '00000000-0000-0000-0000-000000009441', 'telegram', 'fa1', now()),
  ('00000000-0000-0000-0000-000000009412', '00000000-0000-0000-0000-000000009442', 'telegram', 'fb1', now());
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status, pending_expires_at) values
  ('00000000-0000-0000-0000-000000009451', '00000000-0000-0000-0000-000000009411', '00000000-0000-0000-0000-000000009441',
   '00000000-0000-0000-0000-000000009431', '00000000-0000-0000-0000-000000009421',
   tstzrange('2031-03-01 10:00+00', '2031-03-01 10:30+00'), 'pending', now() - interval '1 minute'),
  ('00000000-0000-0000-0000-000000009452', '00000000-0000-0000-0000-000000009412', '00000000-0000-0000-0000-000000009442',
   '00000000-0000-0000-0000-000000009432', '00000000-0000-0000-0000-000000009422',
   tstzrange('2031-03-02 10:00+00', '2031-03-02 10:30+00'), 'pending', now() - interval '1 minute');
insert into public.end_customers (id, tenant_id, name, phone) values
  ('00000000-0000-0000-0000-000000009443', '00000000-0000-0000-0000-000000009411', 'Sin canal', '+5491100009443');
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status) values
  ('00000000-0000-0000-0000-000000009453', '00000000-0000-0000-0000-000000009411', '00000000-0000-0000-0000-000000009441',
   '00000000-0000-0000-0000-000000009431', '00000000-0000-0000-0000-000000009421',
   tstzrange('2031-04-01 10:00+00', '2031-04-01 10:30+00'), 'confirmed');
update public.bookings
   set starts_at_propuesto = '2031-04-02 10:00+00', ends_at_propuesto = '2031-04-02 10:30+00',
       cambio_pendiente_expira_at = now() - interval '1 minute'
 where id = '00000000-0000-0000-0000-000000009453';
insert into public.tenants (id, name, slug, status, deactivated_at) values
  ('00000000-0000-0000-0000-000000009413', 'C', 'fuerza-c', 'inactive', now() - interval '100 days');
insert into public.end_customers (id, tenant_id, name, phone) values
  ('00000000-0000-0000-0000-000000009444', '00000000-0000-0000-0000-000000009413', 'Cliente C', '+5491100009444');
insert into public.oauth_state_nonces (tenant_id, nonce, expires_at) values
  ('00000000-0000-0000-0000-000000009412', 'n-vencido-b', now() - interval '1 hour');
insert into public.bot_sessions (tenant_id, channel, channel_user_id, updated_at) values
  ('00000000-0000-0000-0000-000000009411', 'telegram', 'fuerza-vieja-a', now() - interval '3 days'),
  ('00000000-0000-0000-0000-000000009412', 'telegram', 'fuerza-vieja-b', now() - interval '3 days');

-- Una cuenta con una pertenencia aceptada en A y otra pendiente en B (funciones de cuenta)
insert into auth.users (id, email) values ('00000000-0000-0000-0000-0000000094c1', 'fuerza-cuenta@ejemplo.invalid');
insert into public.tenant_users (id, tenant_id, auth_user_id, aceptada_at) values
  ('00000000-0000-0000-0000-0000000094b1', '00000000-0000-0000-0000-000000009411', '00000000-0000-0000-0000-0000000094c1', now()),
  ('00000000-0000-0000-0000-0000000094b2', '00000000-0000-0000-0000-000000009412', '00000000-0000-0000-0000-0000000094c1', null);

create temp table dueno_original as
  select relowner::regrole::text as rol from pg_class where oid = 'public.tenants'::regclass;

-- ---------------------------------------------------------------------------
-- 4. El dueño de las tablas y de las funciones pasa a un rol propio sin BYPASSRLS
-- ---------------------------------------------------------------------------
create role zz_dueno nologin nobypassrls;
grant zz_dueno to current_user with inherit true, set true;
grant usage, create on schema public to zz_dueno;

-- La purga completa borra secretos de Vault (vault.secrets): el rol de prueba necesita ese privilegio. Si la plataforma no
-- deja a quien corre las migraciones concederlo, la purga completa no se puede ejercer con el dueño de prueba y se
-- prueba solo lo que no depende de Vault (lista de negocios vencidos y paso a purging); el resto queda cubierto con el
-- dueño real en turnos_46 y en los tests de integración. Las tablas que toca la capacidad de purga se verifican
-- estáticamente contra la lista (tests de lista y de policies de arriba).
create temp table vault_concedido (ok boolean);
do $$
begin
  grant usage on schema vault to zz_dueno;
  grant select, delete on vault.secrets to zz_dueno;
  insert into vault_concedido values (true);
exception when others then
  insert into vault_concedido values (false);
end
$$;

create function pg_temp.cambiar_dueno(p_rol text) returns void language plpgsql as $$
declare
  r record;
begin
  for r in
    select c.oid::regclass::text as obj, c.relkind
      from pg_class c
     where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p', 'v', 'm', 'S')
       and (c.relkind <> 'S' or not exists (
         select 1 from pg_depend d
          where d.objid = c.oid and d.classid = 'pg_class'::regclass and d.deptype in ('a', 'i')))
  loop
    execute format('alter %s %s owner to %I',
      case r.relkind when 'S' then 'sequence' when 'v' then 'view' when 'm' then 'materialized view' else 'table' end,
      r.obj, p_rol);
  end loop;
  for r in
    select p.oid::regprocedure::text as f
      from pg_proc p
     where p.pronamespace = 'public'::regnamespace and p.prokind in ('f', 'p')
       -- Lee auth.users, que el rol de prueba no puede leer, y no cruza negocios: solo toca la fila que la dispara
       and p.proname <> 'tenant_users_conocer_identidad'
       and not exists (select 1 from pg_depend d
                        where d.objid = p.oid and d.classid = 'pg_proc'::regclass and d.deptype = 'e')
  loop
    execute format('alter function %s owner to %I', r.f, p_rol);
  end loop;
end
$$;

-- Ejecuta p_sql como p_rol con el negocio p_ctx ('' = sin contexto) y la capacidad p_marca ('' = ninguna; se fija en
-- application_name, que es donde la declaran las funciones). Postgres no deja a un rol sin superusuario fijar en la
-- configuración de una función una variable personalizada (`app.*`), y application_name es de uso libre.
-- Devuelve 'ok <filas>' o 'err <sqlstate>'. Siempre vuelve al rol original y limpia las dos variables.
create function pg_temp.como(p_rol text, p_ctx text, p_marca text, p_sql text) returns text
language plpgsql as $$
declare
  v_filas bigint;
begin
  perform set_config('app.current_tenant_id', coalesce(p_ctx, ''), true);
  perform set_config('application_name', case when coalesce(p_marca, '') = '' then '' else 'cruza_negocios:' || p_marca end, true);
  execute format('set role %I', p_rol);
  begin
    execute p_sql;
    get diagnostics v_filas = row_count;
    reset role;
    perform set_config('app.current_tenant_id', '', true);
    perform set_config('application_name', '', true);
    return 'ok ' || v_filas;
  exception when others then
    reset role;
    perform set_config('app.current_tenant_id', '', true);
    perform set_config('application_name', '', true);
    return 'err ' || sqlstate;
  end;
end
$$;

-- Igual, pero devuelve el único valor de texto de p_sql (o 'err <sqlstate>').
create function pg_temp.como_valor(p_rol text, p_sql text) returns text
language plpgsql as $$
declare
  v_res text;
begin
  perform set_config('app.current_tenant_id', '', true);
  execute format('set role %I', p_rol);
  begin
    execute p_sql into v_res;
  exception when others then
    reset role;
    return 'err ' || sqlstate;
  end;
  reset role;
  return v_res;
end
$$;

select pg_temp.cambiar_dueno('zz_dueno');
select is((select relowner::regrole::text from pg_class where oid = 'public.tenants'::regclass), 'zz_dueno',
  'las tablas de public pasaron al rol de prueba, que no tiene BYPASSRLS');  -- 12
select is((select count(*)::int from pg_proc p where p.pronamespace = 'public'::regnamespace and p.prosecdef
            and p.proowner <> 'zz_dueno'::regrole and p.proname <> 'tenant_users_conocer_identidad' and not exists (
              select 1 from pg_depend d where d.objid = p.oid and d.classid = 'pg_proc'::regclass and d.deptype = 'e')),
  0, 'las funciones SECURITY DEFINER de public también');  -- 13

-- El dueño sin capacidad y sin contexto no ve nada, en cualquier tabla
select is(pg_temp.como('zz_dueno', '', '', 'select 1 from public.tenants'), 'ok 0',
  'dueño: sin contexto ni capacidad no ve ningún negocio');  -- 14
select is(pg_temp.como('zz_dueno', '', '', 'select 1 from public.end_customers'), 'ok 0',
  'dueño: sin contexto ni capacidad no ve ninguna ficha');  -- 15
select is(pg_temp.como('zz_dueno', '', '', 'select 1 from public.bookings'), 'ok 0',
  'dueño: sin contexto ni capacidad no ve ningún turno');  -- 16
select is(pg_temp.como('zz_dueno', '', '', 'select 1 from public.notification_outbox'), 'ok 0',
  'dueño: sin contexto ni capacidad no ve el outbox');  -- 17
-- Con su contexto de negocio ve solo lo de ese negocio, y no escribe en otro
select is(pg_temp.como('zz_dueno', '00000000-0000-0000-0000-000000009411', '', 'select 1 from public.end_customers'), 'ok 2',
  'dueño: con el contexto del negocio A ve solo sus dos fichas');  -- 18
select is(pg_temp.como('zz_dueno', '00000000-0000-0000-0000-000000009411', '',
  $$insert into public.end_customers (tenant_id, name) values ('00000000-0000-0000-0000-000000009412', 'Intruso')$$), 'err 42501',
  'dueño: con el contexto del negocio A no crea fichas en el negocio B');  -- 19
-- Cada capacidad abre solo sus tablas
select is(pg_temp.como('zz_dueno', '', 'purga', 'select 1 from public.tenants'), 'ok 3',
  'dueño con la capacidad de purga ve todos los negocios');  -- 20
select is(pg_temp.como('zz_dueno', '', 'vencimiento', 'select 1 from public.bookings'), 'ok 3',
  'dueño con la capacidad de vencimiento ve los turnos de todos los negocios');  -- 21
select is(pg_temp.como('zz_dueno', '', 'vencimiento', 'select 1 from public.bot_sessions'), 'ok 0',
  'dueño con la capacidad de vencimiento no ve las sesiones del bot');  -- 22
select is(pg_temp.como('zz_dueno', '', 'resolucion', 'select 1 from public.bookings'), 'ok 0',
  'dueño con la capacidad de resolución no ve los turnos');  -- 23
select is(pg_temp.como('zz_dueno', '', 'resolucion', 'select 1 from public.tenants'), 'ok 3',
  'dueño con la capacidad de resolución lee los negocios');  -- 24
select is(pg_temp.como('zz_dueno', '', 'resolucion', $$update public.tenants set name = name$$), 'ok 0',
  'dueño con la capacidad de resolución no modifica negocios (es de solo lectura)');  -- 25
select is(pg_temp.como('zz_dueno', '', 'inventada', 'select 1 from public.tenants'), 'ok 0',
  'una capacidad que no existe no abre nada');  -- 26
-- Los demás roles ignoran la capacidad: no son el dueño
select is(pg_temp.como('dashboard_service', '', 'purga', 'select 1 from public.tenants'), 'ok 0',
  'dashboard_service sin contexto no ve negocios aunque fije una capacidad');  -- 27
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009411', 'purga', 'select 1 from public.tenants'), 'ok 1',
  'dashboard_service con contexto y capacidad sigue viendo solo su negocio');  -- 28

-- ---------------------------------------------------------------------------
-- 5. Flujos reales con las funciones en manos del dueño sujeto a RLS
-- ---------------------------------------------------------------------------
select is(pg_temp.como_valor('scheduler_job', $q$
  select count(*)::text from public.tenants_con_vencimientos() t
   where t.tenant_id in ('00000000-0000-0000-0000-000000009411', '00000000-0000-0000-0000-000000009412')
$q$), '2', 'vencimiento: tenants_con_vencimientos lista los dos negocios con turnos por vencer');  -- +5
select is(pg_temp.como_valor('scheduler_job', $q$
  select count(*)::text
    from public.tenants_con_vencimientos() t cross join lateral public.expire_pending_bookings(t.tenant_id) r
   where r.booking_id in ('00000000-0000-0000-0000-000000009451', '00000000-0000-0000-0000-000000009452')
$q$), '2', 'vencimiento: scheduler_job vence los turnos de los dos negocios');  -- 29
select cmp_ok(pg_temp.como_valor('scheduler_job', 'select public.prune_bot_sessions()::text')::int, '>=', 2,
  'poda: scheduler_job borra las sesiones viejas de los dos negocios');  -- 30
select is(pg_temp.como_valor('web_reservas', $q$select count(*)::text from public.resolver_slug_tenant('fuerza-a')$q$), '1',
  'resolución: web_reservas resuelve el negocio por su slug sin contexto');  -- 31
select is(pg_temp.como_valor('enviador', $q$
  select count(distinct c.tenant_id)::text from public.claim_notification_outbox(20, 300, 5) c
   where c.tenant_id in ('00000000-0000-0000-0000-000000009411', '00000000-0000-0000-0000-000000009412')
$q$), '2', 'outbox: el enviador reclama los avisos de los dos negocios');  -- 32

select is(pg_temp.como_valor('scheduler_job',
  $q$select count(*)::text from public.revert_expired_booking_changes('00000000-0000-0000-0000-000000009411')$q$), '1',
  'vencimiento: revert_expired_booking_changes revierte el cambio pendiente vencido del negocio');  -- +6
-- Funciones de cuenta: cruzan negocios para leer; aceptar escribe con el contexto del negocio de la fila
select set_config('app.current_actor_id', '00000000-0000-0000-0000-0000000094c1', true);
select is(pg_temp.como_valor('dashboard_service',
  $q$select string_agg(nombre, ',' order by nombre) from public.listar_negocios_de_cuenta()$q$), 'A',
  'cuenta: lista solo el negocio donde la pertenencia está aceptada');
select is(pg_temp.como_valor('dashboard_service',
  $q$select aceptada_ahora::text from public.aceptar_pertenencia('00000000-0000-0000-0000-0000000094b2')$q$), 'true',
  'cuenta: aceptar_pertenencia escribe con el dueño sujeto a RLS');
select is(pg_temp.como_valor('dashboard_service',
  $q$select string_agg(nombre, ',' order by nombre) from public.listar_negocios_de_cuenta()$q$), 'A,B',
  'cuenta: la pertenencia aceptada queda guardada y se lista');
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-000000009412', true);
update public.professionals set tenant_user_id = '00000000-0000-0000-0000-0000000094b2'
 where id = '00000000-0000-0000-0000-000000009422';
-- Quien conecta es la cuenta del perfil, que no es owner: pide ver turnos.
insert into public.tenant_user_permissions (tenant_user_id, permission_key)
values ('00000000-0000-0000-0000-0000000094b2', 'view_bookings');
insert into public.tenant_integrations (tenant_id, integration_type, professional_id) values
  ('00000000-0000-0000-0000-000000009412', 'google_calendar', '00000000-0000-0000-0000-000000009422');
insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at) values
  ('00000000-0000-0000-0000-000000009412', '00000000-0000-0000-0000-0000000094b2', 'fuerza@ejemplo.invalid',
   repeat('9', 64), now() + interval '1 hour');
select set_config('app.current_tenant_id', '', true);
select is(pg_temp.como_valor('dashboard_service', 'select public.cuenta_tiene_calendar_conectado()::text'), 'true',
  'cuenta: cuenta_tiene_calendar_conectado ve la integración con el dueño sujeto a RLS');
select is(pg_temp.como_valor('dashboard_service',
  $q$select 'ok' from (select public.descartar_solicitudes_cambio_email()) x$q$), 'ok',
  'cuenta: descartar_solicitudes_cambio_email corre con el dueño sujeto a RLS');
select is((select count(*)::int from public.solicitudes_cambio_email where token_hash = repeat('9', 64)), 0,
  'cuenta: y la solicitud pendiente quedó borrada');
-- Cuenta nueva con una sola invitación: al confirmar el email, el disparador la acepta
insert into auth.users (id, email) values ('00000000-0000-0000-0000-0000000094c7', 'nueva94@ejemplo.invalid');
insert into public.tenant_users (tenant_id, auth_user_id, aceptada_at) values
  ('00000000-0000-0000-0000-000000009411', '00000000-0000-0000-0000-0000000094c7', null);
update auth.users set email_confirmed_at = now() where id = '00000000-0000-0000-0000-0000000094c7';
select is((select count(*)::int from public.tenant_users
            where auth_user_id = '00000000-0000-0000-0000-0000000094c7' and aceptada_at is not null), 1,
  'cuenta: confirmar el email acepta la invitación con el dueño sujeto a RLS');
select set_config('app.current_actor_id', '', true);

-- El núcleo de la anonimización (la función pública deriva el actor de session_user, que en el test es el rol de la
-- sesión): lo ejecuta el dueño sujeto a RLS con el contexto del negocio, como lo hacen las funciones definer.
select is(pg_temp.como('zz_dueno', '00000000-0000-0000-0000-000000009411', '',
  $$select public.anonymize_end_customer_core('00000000-0000-0000-0000-000000009443', 'staff', null)$$), 'ok 1',
  'anonimización: el dueño sujeto a RLS anonimiza una ficha de su negocio con su contexto');  -- +7
select is(pg_temp.como('zz_dueno', '00000000-0000-0000-0000-000000009411', '',
  $$select public.anonymize_end_customer_core('00000000-0000-0000-0000-000000009442', 'staff', null)$$), 'err 42501',
  'anonimización: con el contexto del negocio A no se anonimiza una ficha del negocio B');  -- +8
select is(pg_temp.como_valor('purge_job', $q$
  select count(*)::text from public.list_tenants_due_for_purge() l
   where l.tenant_id = '00000000-0000-0000-0000-000000009413'
$q$), '1', 'purga: list_tenants_due_for_purge devuelve el negocio inactivo con la gracia vencida');  -- +9
select is(pg_temp.como_valor('purge_job', $q$
  select 'ok' from (select public.begin_tenant_purge('00000000-0000-0000-0000-000000009413')) x
$q$), 'ok', 'purga: begin_tenant_purge pasa el negocio a purging sin contexto');  -- +10
select is(case when (select ok from vault_concedido) then pg_temp.como_valor('purge_job', $q$
  select count(*)::text from public.purge_tenant_data('00000000-0000-0000-0000-000000009413')
$q$) else 'sin_vault' end, case when (select ok from vault_concedido) then '0' else 'sin_vault' end,
  'purga: purge_tenant_data corre completa con el dueño sujeto a RLS (o se omite si la plataforma no concede Vault)');  -- +11
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009411', '',
  $$select public.consume_oauth_state_nonce('n-fuerza', now() + interval '5 minutes')$$), 'ok 1',
  'consume_oauth_state_nonce: registra el nonce del negocio y poda los vencidos de todos');  -- +12

-- Prueba negativa por rol: ningún rol de la app gana nada al fijar una capacidad sin contexto de negocio
create temp table matriz as
select r.rol, c.cap, t.tabla, o.op,
       pg_temp.como(r.rol, '', c.cap,
         case o.op when 'select' then 'select 1 from public.' || t.tabla else 'delete from public.' || t.tabla end) as res
  from unnest(array['bot_service', 'dashboard_service', 'web_reservas', 'enviador', 'scheduler_job']) r(rol)
 cross join unnest(array['purga', 'vencimiento', 'outbox', 'resolucion', 'plataforma']) c(cap)
 cross join unnest(array['tenants', 'bookings', 'end_customers']) t(tabla)
 cross join unnest(array['select', 'delete']) o(op);
select is((select count(*)::int from matriz), 150, 'la matriz de roles, capacidades, tablas y operaciones se ejecutó completa');  -- +13
select is_empty($$select cap, tabla, op, res from matriz where rol = 'bot_service' and res not in ('ok 0', 'err 42501')$$,
  'bot_service con cualquier capacidad y sin contexto no ve ni modifica nada');  -- +14
select is_empty($$select cap, tabla, op, res from matriz where rol = 'dashboard_service' and res not in ('ok 0', 'err 42501')$$,
  'dashboard_service con cualquier capacidad y sin contexto no ve ni modifica nada');  -- +15
select is_empty($$select cap, tabla, op, res from matriz where rol = 'web_reservas' and res not in ('ok 0', 'err 42501')$$,
  'web_reservas con cualquier capacidad y sin contexto no ve ni modifica nada');  -- +16
select is_empty($$select cap, tabla, op, res from matriz where rol = 'enviador' and res not in ('ok 0', 'err 42501')$$,
  'enviador con cualquier capacidad y sin contexto no ve ni modifica nada');  -- +17
select is_empty($$select cap, tabla, op, res from matriz where rol = 'scheduler_job' and res not in ('ok 0', 'err 42501')$$,
  'scheduler_job con cualquier capacidad y sin contexto no ve ni modifica nada');  -- +18

-- Aislamiento entre los dos negocios con los roles reales de la app (las tablas siguen en manos del dueño de prueba)
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009411', '',
  $$select 1 from public.end_customers where tenant_id = '00000000-0000-0000-0000-000000009412'$$), 'ok 0',
  'bot_service: el negocio A no ve las fichas del negocio B');  -- 33
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009411', '',
  $$update public.end_customers set name = 'X' where tenant_id = '00000000-0000-0000-0000-000000009412'$$), 'ok 0',
  'bot_service: el negocio A no modifica fichas del negocio B');  -- 34
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-000000009411', '',
  $$insert into public.end_customers (tenant_id, phone) values ('00000000-0000-0000-0000-000000009412', '+5491100009411')$$),
  'err 42501', 'bot_service: el negocio A no crea fichas en el negocio B');  -- 35
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009412', '',
  $$select 1 from public.end_customers where tenant_id = '00000000-0000-0000-0000-000000009411'$$), 'ok 0',
  'dashboard_service: el negocio B no ve las fichas del negocio A');  -- 36
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009412', '',
  $$update public.end_customers set name = 'X' where tenant_id = '00000000-0000-0000-0000-000000009411'$$), 'ok 0',
  'dashboard_service: el negocio B no modifica fichas del negocio A');  -- 37
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009412', '',
  $$insert into public.end_customers (tenant_id, phone) values ('00000000-0000-0000-0000-000000009411', '+5491100009412')$$),
  'err 42501', 'dashboard_service: el negocio B no crea fichas en el negocio A');  -- 38
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-000000009411', '',
  $$select 1 from public.end_customers where tenant_id = '00000000-0000-0000-0000-000000009411'$$), 'ok 2',
  'dashboard_service: el negocio A sí ve sus fichas (control de los casos anteriores)');  -- 39

-- El descarte de la plataforma lee los retiros: lo que quedó en una cuenta anterior figura sin conexión y así se
-- descarta, aunque el turno guarde el id y el profesional tenga otra cuenta conectada.
grant platform_admin to current_user with inherit false, set true;
insert into public.tenants (id, name, slug) values ('00000000-0000-0000-0000-000000009414', 'D', 'fuerza-d');
-- El disparador diferido del retiro corre al insertarlo, como al confirmar su transacción: antes de que exista la
-- limpieza pendiente, y sin dejar eventos en cola que impidan devolver la propiedad de las tablas.
set constraints public.calendar_retiros_toma_limpiezas immediate;
do $$ begin
  perform set_config('app.current_tenant_id', '00000000-0000-0000-0000-000000009414', true);
  insert into public.professionals (id, tenant_id, name)
  values ('00000000-0000-0000-0000-000000009424', '00000000-0000-0000-0000-000000009414', 'PD');
  insert into public.services (id, tenant_id, name, duration_minutes, price)
  values ('00000000-0000-0000-0000-000000009434', '00000000-0000-0000-0000-000000009414', 'Corte', 30, 100);
  insert into public.end_customers (id, tenant_id) values ('00000000-0000-0000-0000-000000009445', '00000000-0000-0000-0000-000000009414');
  insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                               google_calendar_event_id)
  values ('00000000-0000-0000-0000-000000009455', '00000000-0000-0000-0000-000000009414', '00000000-0000-0000-0000-000000009445',
          '00000000-0000-0000-0000-000000009434', '00000000-0000-0000-0000-000000009424',
          tstzrange(now() - interval '3 days', now() - interval '3 days' + interval '30 minutes'),
          'completed', 'fuerza-pasado');
  insert into public.calendar_retiros
    (tenant_id, professional_id, cuenta_google, estado, proximo_intento_at, vence_at)
  values ('00000000-0000-0000-0000-000000009414', '00000000-0000-0000-0000-000000009424', 'vieja', 'completo', now(), now());
  perform vault.create_secret('{}', 'fuerza-descarte');
  insert into public.tenant_integrations (tenant_id, integration_type, professional_id, secret_id, config)
  select '00000000-0000-0000-0000-000000009414', 'google_calendar', '00000000-0000-0000-0000-000000009424', s.id, '{"cuenta_google": "nueva"}'
    from vault.secrets s where s.name = 'fuerza-descarte';
  perform public.audit_log_append('00000000-0000-0000-0000-000000009414', 'system', null, 'calendar_scrub_pending', 'bookings',
    '00000000-0000-0000-0000-000000009455',
    jsonb_build_object('event_id', 'fuerza-pasado', 'motivo', 'cuenta_anterior'));
  perform set_config('app.current_tenant_id', '', true);
end $$;
select is(pg_temp.como('platform_admin', '', '',
  $$select public.discard_calendar_scrub('00000000-0000-0000-0000-000000009414', 'fuerza-pasado', 'no se puede alcanzar', null, true)$$), 'ok 1',
  'platform_admin descarta la limpieza de una cuenta anterior');  -- +22
select is(
  (select count(*)::int from public.audit_log
    where tenant_id = '00000000-0000-0000-0000-000000009414' and action = 'calendar_scrub_discarded'), 1,
  'y queda la constancia del descarte');  -- +23

-- Se devuelve la propiedad al dueño real y se comprueba lo que dejaron los flujos
select pg_temp.cambiar_dueno((select rol from dueno_original));
select is((select count(*)::int from public.bookings
            where id in ('00000000-0000-0000-0000-000000009451', '00000000-0000-0000-0000-000000009452')
              and status = 'cancelled'), 2,
  'el vencimiento canceló el turno de cada negocio');  -- 40
select is((select count(*)::int from public.notification_outbox o
            where o.template = 'turno_vencido' and o.status = 'pending' and o.attempts = 1
              and o.tenant_id in ('00000000-0000-0000-0000-000000009411', '00000000-0000-0000-0000-000000009412')),
  2, 'cada negocio tiene su aviso de vencimiento, reclamado una sola vez');  -- 41
select is((select count(*)::int from public.bot_sessions where channel_user_id like 'fuerza-vieja-%'), 0,
  'la poda borró las sesiones viejas de los dos negocios');  -- 42
select is((select deleted_at is not null and name is null from public.end_customers
            where id = '00000000-0000-0000-0000-000000009443'), true,
  'la ficha anonimizada quedó anonimizada');  -- +19
select is((select count(*)::int from public.end_customers
            where tenant_id = '00000000-0000-0000-0000-000000009413' and (name is not null or phone is not null)),
  case when (select ok from vault_concedido) then 0 else 1 end,
  'la purga anonimizó a los clientes del negocio purgado (si la plataforma concedió Vault)');  -- +20
select is((select string_agg(nonce, ',' order by nonce) from public.oauth_state_nonces
            where nonce in ('n-fuerza', 'n-vencido-b')), 'n-fuerza',
  'la poda de nonces borró el vencido del otro negocio y dejó el nuevo');  -- +21
select is((select relowner::regrole::text from pg_class where oid = 'public.tenants'::regclass), (select rol from dueno_original),
  'las tablas volvieron al dueño original');  -- 43

select * from finish();
rollback;
