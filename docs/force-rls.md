# FORCE ROW LEVEL SECURITY y las funciones que cruzan negocios

Toda tabla de `public` con RLS usa `FORCE ROW LEVEL SECURITY` (migración `20260103004880`): el dueño de las tablas, que es
también el dueño de las funciones `SECURITY DEFINER`, queda sujeto a las policies igual que cualquier rol. Sin FORCE el
dueño las ignora y un olvido en una función definer (una consulta sin filtro de negocio) filtra datos entre negocios
sin que nada lo note.

Qué sigue funcionando sin cambios: toda función definer que opera dentro de un negocio exige `app.current_tenant_id`
y la policy `tenant_isolation` (que no tiene `to`: vale para todos los roles, el dueño incluido) la limita a ese negocio.
La RI de las claves foráneas no pasa por RLS.

## Excepciones: funciones que cruzan negocios a propósito

Estas funciones no tienen contexto de negocio (o lo tienen de otro negocio) por diseño. Cada una declara una capacidad
en su definición (`set application_name = 'cruza_negocios:<capacidad>'`; vale mientras corre la función y lo que ella llame, y se
restaura al salir), y cada tabla que esa capacidad necesita tiene una policy solo para el dueño de la tabla
(`pg_has_role(current_user, <dueño>, 'USAGE')`) que acepta esa capacidad. Se usa `application_name` y no una variable personalizada porque Postgres no deja a un rol sin superusuario fijar
una variable personalizada en la configuración de una función. Un rol de aplicación no es el dueño: fijar el
valor no le abre nada, y la capacidad en curso se ve en `pg_stat_activity` y en los logs. Una función nueva que cruce negocios sin declarar la capacidad no ve ninguna fila (falla
cerrada), y una que la declare sin estar en esta lista hace fallar el pgTAP `turnos_94_force_rls.sql`.

Capacidades:

- `purga`: Purga y poda: recorre o toca varios negocios, o uno entero sin contexto.
- `vencimiento`: Vencimiento de turnos y de cambios de horario pendientes.
- `outbox`: Reclamo del outbox por el enviador.
- `resolucion`: Resolución de un negocio por un identificador (slug, cuenta de Auth, canal entrante, email), sin contexto.
- `plataforma`: Operaciones de plataforma sobre un negocio puntual, sin contexto.

| Función | Capacidad | Motivo |
|---|---|---|
| `list_tenants_due_for_purge` | purga | Lista los negocios inactivos con la gracia vencida: recorre todos los negocios. |
| `begin_tenant_purge` | purga | Pasa un negocio a purging sin contexto de negocio: el job no entra a ninguno. |
| `purge_tenant_data` | purga | Anonimiza y borra los datos de un negocio entero, con el negocio como parámetro y sin contexto. |
| `mark_tenant_purged` | purga | Cierra la purga de un negocio (estado y cuentas) sin contexto. |
| `unlink_platform_admin_accounts` | purga | Desvincula del negocio en purga las cuentas de plataforma y las que están en otros negocios: los lee todos. |
| `borrar_claves_reserva_web_de_tenant_purgado` | purga | Disparador al purgar: borra las claves de reserva web del negocio. |
| `borrar_datos_web_de_tenant_purgado` | purga | Disparador al purgar: borra sesiones y códigos de la web del negocio. |
| `borrar_fallos_codigo_web_de_tenant_purgado` | purga | Disparador al purgar: borra los fallos de código del negocio. |
| `borrar_reservas_web_ip_de_tenant_purgado` | purga | Disparador al purgar: borra los topes por IP del negocio. |
| `prune_inbound_messages` | purga | Poda por antigüedad los mensajes entrantes de todos los negocios. |
| `prune_bot_sessions` | purga | Poda por antigüedad las sesiones del bot de todos los negocios. |
| `prune_notification_outbox` | purga | Poda por antigüedad el outbox de todos los negocios. |
| `podar_datos_web_vencidos` | purga | Poda por antigüedad los datos temporales de la web de todos los negocios. |
| `podar_lista_espera_vencida` | purga | Poda por antigüedad los pedidos de lista de espera y los avisos de hueco de todos los negocios. |
| `podar_enlaces_turno_vencidos` | purga | Poda por antigüedad los enlaces de turno y las confirmaciones de asistencia de todos los negocios. |
| `podar_envios_manuales_vencidos` | purga | Poda por antigüedad el registro de envíos manuales de todos los negocios. |
| `list_calendar_scrubs_pending` | purga | Lista las limpiezas de Calendar pendientes de todos los negocios. |
| `record_calendar_scrub_result` | purga | Registra el resultado de una limpieza de Calendar de un negocio sin contexto. |
| `calendar_scrub_targets` | purga | Eventos de Calendar a limpiar de un negocio en purga, sin contexto. |
| `calendar_scrub_debe_limpiarse` | purga | Decide qué hacer con un evento a limpiar y, si su id está vigente en otra persona, cambia el del turno. |
| `expire_pending_bookings` | vencimiento | Vence los turnos pendientes de un negocio que el job elige sin contexto. |
| `revert_expired_booking_changes` | vencimiento | Revierte los cambios de horario vencidos de un negocio que el job elige sin contexto. |
| `tenants_con_vencimientos` | vencimiento | Lista los negocios con turnos por vencer: recorre todos los negocios. |
| `consume_oauth_state_nonce` | purga | Poda los nonces vencidos de todos los negocios además de registrar el del negocio en curso. |
| `claim_notification_outbox` | outbox | El enviador reclama avisos de todos los negocios; el negocio sale de cada fila. |
| `custom_access_token_hook` | resolucion | Resuelve el negocio de una cuenta de Auth antes de que exista contexto. |
| `resolve_inbound_tenant` | resolucion | Resuelve el negocio de un mensaje entrante por un identificador no secreto. |
| `resolver_slug_tenant` | resolucion | Resuelve el negocio de la web pública por su slug, sin contexto. |
| `listar_negocios_de_cuenta` | resolucion | Lista los negocios de la cuenta del actor: una cuenta puede estar en varios y no hay contexto elegido. |
| `buscar_cuenta_por_email` | resolucion | Resuelve la cuenta de Auth de un email, sin contexto de negocio. |
| `aceptar_pertenencia` | resolucion | Resuelve el negocio de una invitación de la cuenta del actor, de su fila o sin cuenta a su email; la escritura va con el contexto de ese negocio. |
| `aceptar_pertenencias_al_confirmar_email` | resolucion | Disparador al confirmar el email: cuenta las pertenencias de la cuenta y las invitaciones a su email de los negocios no dados de baja y, si hay una sola, pendiente y de su fila, la acepta con el contexto de su negocio. |
| `listar_invitaciones_de_cuenta` | resolucion | Lista las invitaciones pendientes de la cuenta del actor, que pueden ser de varios negocios. |
| `registrar_pedido_codigo_global` | resolucion | Tope global por email: tabla sin negocio. |
| `podar_pedidos_codigo_web_global` | resolucion | Poda por antigüedad el tope general de pedidos de código: tabla sin negocio. |
| `cuenta_tiene_calendar_conectado` | resolucion | Dice si la cuenta del actor tiene un Calendar conectado en alguno de sus negocios, en cualquier estado; solo un booleano. |
| `reclamar_retiro_calendar` | outbox | El enviador reclama retiros de Calendar de todos los negocios; el negocio sale de cada fila. |
| `retiro_calendar_permiso_en_uso` | resolucion | Dice si otra conexión de la misma cuenta, en cualquier negocio, impide revocar; solo un booleano. |
| `borrar_retiros_calendar_de_tenant_purgado` | purga | Disparador al purgar: borra los retiros de Calendar del negocio y sus secrets. |
| `descartar_solicitudes_cambio_email` | resolucion | Borra las solicitudes de cambio de email pendientes de la cuenta del actor; cada borrado va con el contexto de su negocio. |
| `store_tenant_integration` | plataforma | Plataforma carga la integración de un negocio puntual sin contexto. |
| `cambiar_slug_tenant` | plataforma | Plataforma cambia el slug de un negocio puntual sin contexto. |
| `discard_calendar_scrub` | plataforma | Plataforma descarta una limpieza de Calendar de un negocio puntual. |
| `audit_chain_heads` | plataforma | Cabezas de la cadena de auditoría de todos los negocios. |
| `verify_audit_chain` | plataforma | Verifica la cadena de auditoría de un negocio sin contexto. |
| `tenants_validar_slug` | plataforma | Disparador: el slug nuevo no puede ser un enlace anterior de otro negocio. |
| `tenants_borrar_slugs_anteriores` | plataforma | Disparador: borra los enlaces anteriores de un negocio al reasignar su slug. |

## Tablas con policy de cruce para el dueño

Cada tabla acepta, para el dueño, solo las capacidades de esta tabla: `dueno_cruza_negocios` (lectura y escritura) y,
donde figura, `dueno_resolucion` (solo lectura). Son las tablas que tocan las funciones de la lista y los disparadores
que esas funciones activan. Las que no figuran no tienen ninguna vía de cruce: el dueño solo las ve con contexto.

| Tabla | Lectura y escritura | Solo lectura |
|---|---|---|
| `audit_log` | purga, vencimiento, outbox, plataforma |  |
| `avisos_hueco` | purga |  |
| `avisos_negocio_config` | purga |  |
| `booking_packs` | purga, vencimiento |  |
| `bookings` | purga, vencimiento, outbox, plataforma |  |
| `bot_sessions` | purga |  |
| `calendar_conexiones` | purga |  |
| `calendar_retiros` | outbox, resolucion, purga |  |
| `canales_cliente` | purga, vencimiento |  |
| `claves_idempotencia_panel` | purga |  |
| `claves_reserva_web` | purga |  |
| `codigos_web` | purga |  |
| `confirmaciones_turno` | purga |  |
| `end_customers` | purga, vencimiento, outbox |  |
| `enlaces_turno` | purga |  |
| `envios_manuales` | purga |  |
| `fallos_codigo_web` | purga |  |
| `inbound_messages` | purga |  |
| `lista_espera` | purga |  |
| `notification_outbox` | purga, vencimiento, outbox |  |
| `notifications_log` | purga |  |
| `oauth_state_nonces` | purga |  |
| `payments` | purga |  |
| `pedidos_codigo_web_global` | resolucion |  |
| `platform_admins` | purga | resolucion |
| `platform_settings` | purga |  |
| `professionals` | purga, vencimiento |  |
| `reservas_web_ip` | purga |  |
| `sesiones_web` | purga |  |
| `slugs_anteriores` | purga, plataforma | resolucion |
| `solicitudes_cambio_email` | purga |  |
| `tenant_integrations` | purga, outbox, plataforma | resolucion |
| `tenant_user_permissions` | purga |  |
| `tenant_users` | purga | resolucion |
| `tenants` | purga, vencimiento, plataforma | resolucion |

## Funciones SECURITY DEFINER que no cruzan negocios

Toda función definer de `public` que no está en la lista de arriba tiene que leer el contexto de negocio (`app.current_tenant_id`) o figurar acá con el motivo por el que no cruza. El pgTAP `turnos_94` lo recorre por catálogo: una función definer nueva que recorra negocios sin declararlo lo hace fallar.

| Función | Motivo |
|---|---|
| `anonymize_end_customer` | Delega en el núcleo, que exige el contexto del negocio; el cruce de la purga entra por purge_tenant_data. |
| `audit_log_append` | Inserta con el negocio que recibe como parámetro; la llaman funciones con contexto o de la lista. |
| `avisos_negocio_destinatarios_email` | Auxiliar de los disparadores de avisos: opera sobre el negocio de la fila. |
| `avisos_negocio_exigir_destinatario` | Disparador de avisos: opera sobre el negocio de la fila. |
| `avisos_negocio_verificar_tenant` | Auxiliar de los disparadores de avisos: opera sobre el negocio de la fila. |
| `borrar_sesiones_web_de_ficha_anonimizada` | Disparador sobre una ficha: borra las sesiones de esa ficha y de su negocio. |
| `borrar_claves_idempotencia_panel_de_ficha_anonimizada` | Disparador sobre una ficha: borra las claves de idempotencia del panel que la mencionan, en su negocio. |
| `borrar_rechazos_de_ficha_anonimizada` | Disparador sobre una ficha: borra los motivos de rechazo de sus turnos, en su negocio. |
| `borrar_resultados_de_cambio_de_ficha_anonimizada` | Disparador sobre una ficha: borra el resultado de los pedidos de cambio de sus turnos, en su negocio. |
| `desconectar_calendar_en_cola` | Borra la conexión y anota su retiro en el negocio del contexto, que exige. |
| `calendar_registrar_fallo` | La llaman el reclamo del outbox (de la lista) y la función de Calendar con contexto. |
| `calendar_turno_a_limpiar` | Lee un turno de un negocio dado; la llaman funciones con contexto o de la lista. |
| `calendar_cerrar_limpiados` | Cierra limpiezas de un negocio: el del contexto o, para la tarea de purga, uno que está por purgarse. |
| `cerrar_acceso_de_ficha_con_email_cambiado` | Disparador sobre una ficha: cierra el acceso de esa ficha y de su negocio. |
| `outbox_destinatarios` | La llaman funciones del outbox que exigen el contexto del negocio. |
| `podar_codigos_web_del_tenant` | Disparador: poda por el negocio de la fila insertada. |
| `podar_fallos_codigo_web_del_tenant` | Disparador: poda por el negocio de la fila insertada. |
| `podar_reservas_web_ip_del_tenant` | Disparador: poda por el negocio de la fila insertada. |
| `calendar_retiros_borrar_secret` | Disparador al borrar un retiro: borra el secret de esa fila. |
| `professionals_baja_retira_calendar` | Disparador sobre un profesional: retira la conexión de esa fila en su negocio. |
| `professionals_cambio_de_cuenta_retira_calendar` | Disparador sobre un profesional: lee cuentas y retira la conexión solo en su negocio. |
| `tenant_users_sin_permiso_retira_calendar` | Disparador sobre una pertenencia: retira las conexiones de esa cuenta solo en su negocio. |
| `tenant_user_permissions_sin_permiso_retira_calendar` | Disparador sobre un permiso: retira las conexiones de esa cuenta solo en el negocio de la fila. |
| `bookings_evento_tras_retiro` | Disparador sobre un turno: toca solo el retiro y la conexión de su negocio. |
| `pseudonymize_channel_user` | No lee tablas de negocios: solo calcula un hash con la clave de Vault. |
| `revoke_user_sessions` | Cierra las sesiones de una sola cuenta de owner (schema auth): no recorre negocios. |
| `tenant_users_conocer_identidad` | Disparador sobre una pertenencia: lee de Auth solo la cuenta de esa fila y la guarda en ella. |
| `unir_end_customers` | Delega en el núcleo, que exige el contexto del negocio. |

## Qué hay que saber al tocar esto

- **Arreglos de datos en migraciones.** El `delete` final de `20260103005630_avisos_negocio_exigen_ver_turnos.sql` (devuelve
  al default a los owners de un negocio sin destinatarios) corre como el dueño de las tablas y **depende de que ese rol
  tenga `BYPASSRLS`**: `avisos_negocio_config` y `tenant_users` tienen FORCE y la migración no fija un negocio. Con un
  dueño sin `BYPASSRLS` no borraría nada y no daría error. Antes de cambiar el dueño, las migraciones que corrigen datos
  de varios negocios tienen que revisarse.

- **El rol dueño y BYPASSRLS.** Un rol con `BYPASSRLS` (o superusuario) ignora RLS aunque la tabla tenga FORCE. El dueño
  `postgres` de Supabase tiene `BYPASSRLS` (comprobado en el CI local: `superuser=false, bypassrls=true`), así que hoy la
  protección efectiva son las policies de los roles de la aplicación, que no cambian; FORCE y las policies de esta página
  cubren a un dueño futuro sin `BYPASSRLS`. El pgTAP `turnos_94` lo prueba reasignando tablas y funciones a un rol propio
  sin `BYPASSRLS`; no se cambia el dueño real de las tablas. Consecuencia: **en producción las tablas no pueden ser
  propiedad de un rol con `BYPASSRLS` si se quiere que FORCE proteja algo**; mientras el dueño sea `postgres`, la barrera de
  las funciones definer es su chequeo explícito del negocio, no FORCE. El camino a mediano plazo es un dueño propio
  `NOLOGIN NOBYPASSRLS` (las funciones que tocan Vault serían una excepción documentada).
- **`application_name` se hereda.** La capacidad de cruzar negocios se lee de `application_name`. Una función definer que
  no declara capacidad conserva el de la sesión, así que un rol de la aplicación comprometido podría fijarlo antes de
  llamarla. Hoy no hay explotación directa porque las funciones definer expuestas a esos roles validan el negocio de forma
  explícita; toda función nueva expuesta debe hacerlo. Fijar `set application_name = ''` en las que no declaran capacidad
  cierra el hueco y queda como endurecimiento pendiente.
- **Qué no se ejerce con ese dueño de prueba.** La purga completa borra secretos de Vault y la pseudonimización usa la clave
  de Vault: solo se ejercen si la plataforma deja conceder esos privilegios al rol de prueba; si no, queda cubierta con el
  dueño real y por la verificación estática de las tablas de la capacidad.
- **Función nueva que cruza negocios:** declarar la capacidad en su `create function` (`set application_name = 'cruza_negocios:...'`),
  agregarla a la lista de esta página, de `supabase/tests/turnos_94_force_rls.sql` y de una migración que la fije (si se
  redefine con `create or replace`, la configuración se pierde: el pgTAP lo detecta). Si necesita una tabla que su
  capacidad no abre, se agrega la tabla con su motivo.
- **Scripts y migraciones que corren como dueño** y tocan datos de negocios sin contexto: fijan el contexto del negocio
  (`set_config('app.current_tenant_id', ..., true)`) o la capacidad que corresponda dentro de su transacción.
- **Disparador que escribe en otra tabla del mismo negocio:** `calendar_conexiones_registrar` (alta y baja de la conexión de
  Calendar de un profesional) no cruza negocios: fija el contexto del negocio de la fila mientras escribe y lo deja como
  estaba, así que no declara capacidad. La tabla `calendar_conexiones` solo se abre al dueño con la capacidad `purga`
  porque la lee `calendar_scrub_targets`, que corre sin contexto; la purga no la borra (solo ids y fechas).
- **Tabla nueva con `tenant_id`:** `enable` y `force row level security`; el pgTAP `turnos_93` falla si falta FORCE.

