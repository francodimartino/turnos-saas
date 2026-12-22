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
| `unlink_platform_admin_accounts` | purga | Desvincula cuentas de plataforma de los negocios purgados: cruza negocios. |
| `borrar_claves_reserva_web_de_tenant_purgado` | purga | Disparador al purgar: borra las claves de reserva web del negocio. |
| `borrar_datos_web_de_tenant_purgado` | purga | Disparador al purgar: borra sesiones y códigos de la web del negocio. |
| `borrar_fallos_codigo_web_de_tenant_purgado` | purga | Disparador al purgar: borra los fallos de código del negocio. |
| `borrar_reservas_web_ip_de_tenant_purgado` | purga | Disparador al purgar: borra los topes por IP del negocio. |
| `prune_inbound_messages` | purga | Poda por antigüedad los mensajes entrantes de todos los negocios. |
| `prune_bot_sessions` | purga | Poda por antigüedad las sesiones del bot de todos los negocios. |
| `prune_notification_outbox` | purga | Poda por antigüedad el outbox de todos los negocios. |
| `podar_datos_web_vencidos` | purga | Poda por antigüedad los datos temporales de la web de todos los negocios. |
| `list_calendar_scrubs_pending` | purga | Lista las limpiezas de Calendar pendientes de todos los negocios. |
| `record_calendar_scrub_result` | purga | Registra el resultado de una limpieza de Calendar de un negocio sin contexto. |
| `calendar_scrub_targets` | purga | Eventos de Calendar a limpiar de un negocio en purga, sin contexto. |
| `calendar_scrub_debe_limpiarse` | purga | Decide si una limpieza de Calendar sigue vigente, sin contexto. |
| `expire_pending_bookings` | vencimiento | Vence los turnos pendientes de un negocio que el job elige sin contexto. |
| `revert_expired_booking_changes` | vencimiento | Revierte los cambios de horario vencidos de un negocio que el job elige sin contexto. |
| `tenants_con_vencimientos` | vencimiento | Lista los negocios con turnos por vencer: recorre todos los negocios. |
| `claim_notification_outbox` | outbox | El enviador reclama avisos de todos los negocios; el negocio sale de cada fila. |
| `custom_access_token_hook` | resolucion | Resuelve el negocio de una cuenta de Auth antes de que exista contexto. |
| `resolve_inbound_tenant` | resolucion | Resuelve el negocio de un mensaje entrante por un identificador no secreto. |
| `resolver_slug_tenant` | resolucion | Resuelve el negocio de la web pública por su slug, sin contexto. |
| `registrar_pedido_codigo_global` | resolucion | Tope global por email: tabla sin negocio. |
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
| `avisos_negocio_config` | purga |  |
| `booking_packs` | purga, vencimiento |  |
| `bookings` | purga, vencimiento, outbox, plataforma |  |
| `bot_sessions` | purga |  |
| `canales_cliente` | purga, vencimiento |  |
| `claves_reserva_web` | purga |  |
| `codigos_web` | purga |  |
| `end_customers` | purga, vencimiento, outbox |  |
| `fallos_codigo_web` | purga |  |
| `inbound_messages` | purga |  |
| `notification_outbox` | purga, vencimiento, outbox |  |
| `notifications_log` | purga |  |
| `payments` | purga |  |
| `pedidos_codigo_web_global` | resolucion |  |
| `platform_admins` | purga | resolucion |
| `platform_settings` | purga |  |
| `professionals` | purga, vencimiento |  |
| `reservas_web_ip` | purga |  |
| `sesiones_web` | purga |  |
| `slugs_anteriores` | purga, plataforma | resolucion |
| `tenant_integrations` | purga, outbox, plataforma | resolucion |
| `tenant_user_permissions` | purga |  |
| `tenant_users` | purga | resolucion |
| `tenants` | purga, vencimiento, plataforma | resolucion |

## Qué hay que saber al tocar esto

- **El rol dueño y BYPASSRLS.** Un rol con `BYPASSRLS` (o superusuario) ignora RLS aunque la tabla tenga FORCE. Si el dueño de
  las migraciones tiene ese atributo en la plataforma (el `postgres` de Supabase lo suele tener), FORCE no cambia nada para
  él: las policies de esta página son la defensa para el día que el dueño no lo tenga. El pgTAP `turnos_94` lo prueba
  reasignando tablas y funciones a un rol propio sin `BYPASSRLS`.
- **Función nueva que cruza negocios:** declarar la capacidad en su `create function` (`set application_name = 'cruza_negocios:...'`),
  agregarla a la lista de esta página, de `supabase/tests/turnos_94_force_rls.sql` y de una migración que la fije (si se
  redefine con `create or replace`, la configuración se pierde: el pgTAP lo detecta). Si necesita una tabla que su
  capacidad no abre, se agrega la tabla con su motivo.
- **Scripts y migraciones que corren como dueño** y tocan datos de negocios sin contexto: fijan el contexto del negocio
  (`set_config('app.current_tenant_id', ..., true)`) o la capacidad que corresponda dentro de su transacción.
- **Tabla nueva con `tenant_id`:** `enable` y `force row level security`; el pgTAP `turnos_93` falla si falta FORCE.

