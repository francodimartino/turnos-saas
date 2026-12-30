# Mapa de datos personales

Qué dato personal maneja el sistema, dónde queda, quién accede, a qué tercero sale y cuánto se retiene. Incluye logs y
backups. Marco legal: Ley 25.326 de protección de datos personales (Argentina).

> **Partes legales: a revisar por un abogado.** La clasificación de los datos, las transferencias a proveedores del
> exterior y los plazos de retención son una descripción técnica de lo que hace el sistema, no una opinión legal.

Dos tipos de personas, con distinto papel: el **negocio** (tenant) es quien decide para qué usa los datos de sus
clientes; Agendemos los procesa por cuenta del negocio. Los **datos del negocio y su staff** (cuenta, email de acceso)
los trata Agendemos directamente.

## Datos de clientes finales

| Dato | Dónde se guarda | Quién accede | A qué tercero sale | Retención |
|---|---|---|---|---|
| Nombre, teléfono (E.164), email | Postgres de Supabase, ficha del cliente de cada negocio | El negocio (owner y staff con permiso), el servicio que opera el canal (bot, web-backend, enviador) con su rol, y el administrador de plataforma en modo lectura para soporte | Supabase (guarda); Resend (el email, al enviar avisos y códigos); Telegram (el identificador al responder y, ante "mis datos" en el bot, **el teléfono y el nombre de la ficha** en el mensaje de respuesta, además de lo que la persona escribe o comparte durante el alta; `apps/bot/turnos_bot/identidad/flujo.py`, `_formatear_mis_datos`); **Google Calendar: sale el nombre**, en el título y la descripción del evento, solo si el negocio conectó Calendar y nunca el teléfono (`apps/shared/turnos_negocio/calendario.py`) | Mientras la ficha esté vigente; la anonimización la borra al pedirlo la persona o al purgarse el negocio |
| Canales verificados (email, Telegram) | Postgres, tabla de canales de la ficha | Igual que la ficha | Telegram y Resend, para avisar | Hasta la anonimización |
| Estado de la conversación del bot (`bot_sessions`) | Postgres: identificador de Telegram y lo que la persona va cargando en el alta o en la reserva (nombre, teléfono, paso, horario elegido) | Bot, con su rol | Ninguno | Se descarta tras 1 hora sin actividad; la anonimización borra las sesiones de la ficha |
| Mensajes ya procesados (`inbound_messages`) | Postgres: negocio, canal e id del mensaje, sin texto | Bot | Ninguno | La función `prune_inbound_messages` (borra los de más de 7 días) existe, pero **hoy ningún job la ejecuta**: las filas se conservan sin plazo. Solo guardan el id del mensaje del canal, sin texto ni datos de la persona. Pendiente: programar la poda |
| Nombres de los profesionales | Postgres; se publican en la página de reservas | Cualquiera que abra la página del negocio | Supabase (guarda) | Hasta que el negocio los borre o se purgue el negocio |
| Denuncia pública de un negocio (`POST /negocios/{slug}/reportes`) | **No se guarda en la base**: viaja por email a la casilla `seguridad@agendemos.ar` (motivo de una lista cerrada, texto libre corto y el negocio denunciado). En la base solo queda el conteo de topes por IP, como HMAC | Quien lea la casilla (Franco); la denuncia es anónima y no pide email ni nombre | Resend (envía el email); el proveedor de la casilla (ver [`inventario-activos.md`](inventario-activos.md)) | En la base, solo el conteo de topes, hasta que vence su ventana. En la casilla, hasta que Franco la borre: el plazo es una decisión a completar. El texto libre puede traer datos de terceros que el sistema no puede filtrar |
| Identificador de Telegram y mensajes del bot | Identificador en Postgres; los mensajes los guarda Telegram (incluidos los que el bot envía con teléfono, nombre y datos adicionales ante "mis datos") | Bot; la persona y Telegram | Telegram | El identificador en claro (canal de la ficha y sesión), hasta la anonimización, que lo borra. **Después se conserva `end_customers.channel_user_hash`**: un seudónimo HMAC (tenant, canal, identificador, con clave del Vault) de la cuenta de Telegram, para que el bot reconozca a la persona si vuelve y pueda reactivar la ficha con su historial. Se conserva sin plazo hasta que la persona reactive la ficha (lo borra) o se purgue el negocio. Es seudonimización, no anonimización: con la clave se puede re-identificar. **A revisar por un abogado.** Los mensajes los controla Telegram y la persona, no se borran desde el servidor |
| Turnos (servicio, profesional, fecha, estado) | Postgres | Negocio, canales, administrador de plataforma en lectura | Google Calendar (si el negocio lo conectó: servicio, fecha y nombre del cliente); Resend y Telegram en el aviso al **cliente** (servicio, fecha y nombre del negocio; un cliente con ambos canales verificados lo recibe por los dos, **salvo** cuando la acción la hizo el propio cliente desde el bot y la ficha tiene un email verificado: entonces llega solo por email, porque ya vio la respuesta en el chat; si no tiene email verificado, le llega por Telegram); en el aviso al **negocio**, solo Resend, por email (servicio, profesional y fecha; sin teléfono) | Mientras el negocio exista; la anonimización **no desvincula los turnos**: no toca `bookings.end_customer_id`, solo cancela los pendientes futuros. El historial queda asociado a la ficha ya sin nombre, teléfono ni email (migración `20260103004600`, `anonymize_end_customer_core`) |
| Campos libres de la ficha (`extra_data`). La ficha no tiene un campo de notas aparte | Postgres | Negocio | **Telegram: la respuesta "mis datos" del bot manda `extra_data` completo** ("Datos adicionales: ..."), y **la web de "Mis datos" no lo muestra** (solo lee nombre, teléfono, email y la aceptación de la política: `SQL_DATOS_PROPIOS`) | Hasta la anonimización. **No deben cargarse datos de salud ni otros sensibles**: la base no los protege de forma reforzada |
| Código de acceso de la web | Postgres, solo el hash (HMAC-SHA-256) | Solo el web-backend, con su rol | Resend (el código viaja en el email) | Vale 10 minutos; el job de vencimiento los borra a la hora de creados, usados o no |
| Cookie de dispositivo conocido del panel y de administración (`dash_dispositivo`, `adm_dispositivo`) | Navegador de la persona (path `/auth`): fecha de emisión, una huella HMAC del email y la contraseña y un sello HMAC, con una clave derivada de `SESION_ACTIVIDAD_CLAVE`; no lleva el email ni la contraseña en claro | El navegador; el backend la lee en el login | Ninguno | 90 días en el navegador; rotar la clave la invalida. Solo da un carril en la fila del login, no autentica |
| Sesión de la web | Postgres, solo el hash del token; cookie `HttpOnly` en el navegador | Web-backend | Ninguno | **Vigencia** de 14 días sin uso o 30 días desde su creación (no es la retención). Hoy las filas vencidas no se podan: la poda por vencimiento está pendiente, y mientras tanto se conservan hasta que se anonimice la ficha, cambie su email o se purgue el negocio. Se anula al cerrar sesión o al borrar los datos |
| IP del visitante enviada a Turnstile (`remoteip`) | No se guarda; se manda a la verificación del captcha en cada formulario con Turnstile: login del panel y de administración (`login`), aceptar una invitación (`aceptar_invitacion`), pedir el enlace de recuperación de contraseña (`recuperar_contrasena`), fijar la contraseña nueva (`nueva_contrasena`), pedir el código de la web (`pedir_codigo`) y denunciar un negocio (`denunciar`) | Cloudflare | Cloudflare (Turnstile) | La define Cloudflare |
| Hash de email e IP en topes anti-abuso | Postgres, hasheados con `WEB_CLAVE_HMAC`. El tope general entre negocios (`pedidos_codigo_web_global`) guarda **una fila por pedido admitido con `email_hash`, un HMAC del email**: es un **seudónimo** de la persona, no un conteo anónimo; no lleva `tenant_id` ni ficha, y solo se lee a través de `registrar_pedido_codigo_global` | Web-backend (el global, solo mediante esa función, sin acceso directo a la tabla) | Ninguno | El job de vencimiento borra a la hora los topes por IP y los fallos de código, y a las 24 horas las claves de reserva. **`pedidos_codigo_web_global` no la poda ese job**: sus filas de más de una hora se borran solo cuando entra un pedido nuevo (dentro de `registrar_pedido_codigo_global`); sin pedidos nuevos quedan sin plazo. Tampoco las borra la anonimización ni la purga de un negocio, porque no pertenecen a ninguno |
| Aceptación de la política de privacidad | Postgres: versión y fecha | Negocio, web-backend | Ninguno | Hasta la anonimización |
| Avisos pendientes y enviados (cola de salida) | Postgres: parámetros del aviso y destino | Enviador y bot con sus roles | Resend, Telegram | `prune_notification_outbox` borra solo las filas **no pendientes** (enviadas o fallidas), 30 días después de `processed_at`. Las pendientes no tienen plazo: siguen hasta que se envían, se anonimiza la ficha (las borra) o se purga el negocio |
| Registro de notificaciones | Postgres | Negocio y administrador de plataforma | Ninguno | Mientras el negocio exista |
| Evento en el calendario del negocio | Google Calendar del negocio. Contenido: título `<servicio> — <nombre del cliente>` y descripción `Servicio` y `Cliente`, con las horas de inicio y fin; sin teléfono ni email. Un cliente anonimizado figura como "(cliente anonimizado)" y, tras la limpieza, el evento queda como "Turno (cliente anonimizado)" con "Datos del cliente eliminados." | El negocio | Google | El panel los limpia al terminar el pedido de anonimización y el bot lo hace después del COMMIT; la web encola una sincronización y el enviador reescribe el evento anonimizado. El Cron Job de purga solo reintenta los fallos y limpia al purgar un negocio |

## Datos de negocios y staff

| Dato | Dónde se guarda | Quién accede | A qué tercero sale | Retención |
|---|---|---|---|---|
| Email, contraseña (hash), factores TOTP | Supabase Auth (esquema `auth`). **También sale en el backup externo** a R2, cifrado con age | La persona; Supabase; quien tenga la clave privada de age | Supabase; Resend (invitaciones, avisos de turnos del negocio al personal configurado (servicio, profesional y horario), avisos de cambio de email, aviso de cuenta existente, avisos de alta o baja de un factor MFA, el enlace de recuperación de contraseña y el aviso de contraseña cambiada); Cloudflare (el backup cifrado) | Mientras la cuenta exista; la purga del negocio elimina en Auth solo las cuentas que no pertenecen a otro negocio; la que es de un administrador de plataforma o staff de otro negocio se conserva y solo se desvincula del negocio purgado. En los backups, hasta que caducan (7 y 30 días) |
| Claves de idempotencia de las altas del panel (`claves_idempotencia_panel`) | Postgres. La columna `respuesta` (jsonb) guarda la respuesta de cada alta hecha desde el panel: ficha de cliente, turno (con nombre y teléfono), pack, servicio, profesional e invitación de staff; además la huella HMAC del pedido y el usuario de Auth que la hizo | Solo `dashboard_service` | Ninguno; solo sale en el backup externo a R2 | 24 horas desde su creación (el servicio y el job de vencimiento borran las vencidas); se borra al anonimizar la ficha que la respuesta menciona (disparador `claves_idempotencia_panel_borrar_al_anonimizar`) y al purgar el negocio |
| Sesión de recuperación de contraseña pendiente (cookie `__Host-dash_recuperacion`) | Navegador de la persona: los tokens `access` y `refresh` de la sesión de recuperación en base64 (**firmados con HMAC, no cifrados**: quien lea la cookie los lee) más el vencimiento y una huella del enlace; `HttpOnly`, `Secure`, `Path=/`. Se escribe solo si el canje del enlace salió bien y la contraseña no se pudo fijar (falta el código TOTP, contraseña rechazada o Supabase caído) | El navegador; el backend la lee al reintentar con el mismo enlace | Ninguno | 15 minutos; se borra al fijar la contraseña, al agotar los códigos TOTP o si la sesión de recuperación ya no sirve. La clave de firma se deriva de `SESION_ACTIVIDAD_CLAVE` |
| Solicitud de cambio de email (`solicitudes_cambio_email`) | Postgres: email nuevo del staff, hash del token, vencimiento | Panel del negocio, con su rol | Resend (el enlace viaja al email nuevo y se avisa al viejo) | Vence a las 48 horas y se poda 24 horas después: como mucho 72 horas desde que se creó; se borra con el usuario y con la purga del negocio |
| Nombre del owner y del staff | Metadatos de Supabase Auth (`full_name`) y, en una invitación pendiente, `tenant_users.pending_invite_name` en Postgres | La persona; el owner del negocio; Supabase | Supabase; Resend (la invitación) | Mientras la cuenta exista; el dato de invitación pendiente se borra al aceptarse o con la purga del negocio |
| Email y nombre de una invitación pendiente | Postgres, esquema `public` (`tenant_users.pending_invite_email` y `pending_invite_name`), **no solo en `auth`** | Owner del negocio y panel, con su rol; administrador de plataforma en lectura | Resend (el enlace de invitación y, mientras no la acepte, los avisos de turnos del negocio, que se envían a `pending_invite_email`) | Hasta que la invitación se acepta o se cancela, o hasta la purga del negocio |
| Permisos, rol y vínculo con el negocio | Postgres | Owner (los gestiona), administrador de plataforma | Ninguno | Mientras la cuenta exista |
| Datos del negocio (nombre, dirección, horarios) y logo | Postgres y bucket público de Storage | Cualquiera ve lo que se publica en la página de reservas (incluido el logo) | Supabase | Hasta la purga: la baja deja una gracia de 90 días por defecto (mínimo 30) y después se purga |
| Credenciales de integraciones (token del bot, conexión de Calendar) | Vault de Supabase, cifradas | Solo los roles autorizados de cada servicio | Telegram y Google, al usarlas | Hasta que se revocan o se purga el negocio. No salen en ningún backup |
| Auditoría de acciones (`audit_log`) | Postgres, con cadena de hashes | Negocio (lo suyo) y administrador de plataforma | Ninguno | Conserva ids, sin datos personales en claro |

## Datos fuera de la base: logs, errores, monitoreo y backups

| Dato | Dónde queda | Quién accede | Tercero | Retención |
|---|---|---|---|---|
| Logs estructurados de cada servicio (ids de negocio, tipo de actor, estado, ruta sin datos personales) | Visor de logs de Render | Franco | Render | Los define el plan de Render; no se borran a pedido, caducan solos. Confirmar el plazo exacto en el panel |
| Registros de acceso de Vercel (sirve los tres frontends) | Vercel | Franco | Vercel | IP del visitante y rutas pedidas, incluida `/<slug>/mis-turnos`; no se envían desde el servidor. Retención: la define el plan de Vercel, **a completar** |
| Registros de acceso de Cloudflare (proxy y WAF) | Cloudflare | Franco | Cloudflare | Tráfico de los backends en claro, IP, rutas y cabeceras. Retención: la define el plan de Cloudflare, **a completar** |
| Registros de Supabase (Auth y base) | Supabase | Franco | Supabase | Auth registra IP y email en los intentos de login y en los eventos de cuenta. Retención: la define el plan de Supabase, **a completar** |
| Eventos de seguridad (`login_fallido`, `acceso_denegado`, `borrado_datos`, etc.) | Los mismos logs | Franco | Render | Igual que los logs. Llevan seudónimos (HMAC con una clave propia de cada servicio), nunca email, teléfono, IP ni token |
| Errores de aplicación | Sentry, región EE.UU. | Franco | Sentry | Los define el plan Developer de Sentry. Se envían sin datos personales ni credenciales: filtro previo al envío |
| Casillas `seguridad@agendemos.ar` y `hola@agendemos.ar` | Proveedor del reenvío o de los buzones del dominio: **todavía sin elegir, a completar** (ver [`inventario-activos.md`](inventario-activos.md)). Reciben pedidos de derechos de las personas, denuncias y reportes de vulnerabilidades, con los datos que cada remitente escriba | Franco | El proveedor que se elija | A completar: hasta que se defina, no hay plazo de borrado de esos emails |
| Resultado de chequeos de salud | UptimeRobot | Franco | UptimeRobot | Solo estado y commit |
| Backup de Supabase | Supabase, la base completa (incluye `auth` y `vault`) | Franco, Supabase | Supabase | **Previsto**, todavía no existe: los backups diarios llegan con el plan Pro, que se contrata antes del piloto (hoy Free). Cuando exista, 7 días |
| Backup externo nocturno | Bucket privado de R2, cifrado con age. Es un `pg_dump` de **toda la base excepto el esquema `vault`**: lleva `public` (clientes, turnos, auditoría) **y `auth`** (emails de acceso, hashes de contraseña y factores TOTP de owners, staff y administradores) | Solo quien tenga la clave privada de age | Cloudflare | 30 días (regla de ciclo de vida del bucket) |
| Contenido de los emails enviados | Resend | Franco | Resend | Lo define Resend; el borrado es manual, por dirección, desde su panel. A completar con lo que figure en el contrato |
| Volcado restaurado en una máquina de trabajo | Disco local de Franco | Franco | Ninguno | Se borra al terminar la restauración |

## Cobertura por tabla

Cada tabla que crean las migraciones figura acá: o con los datos personales que guarda (y la fila de arriba donde se
describe), o con la razón por la que no los lleva. Un test compara esta lista con las migraciones: una tabla nueva sin
fila acá hace fallar el CI.

| Tabla | Datos personales |
|---|---|
| `end_customers` | Sí: ficha del cliente (nombre, teléfono, email, `extra_data`, seudónimo). Ver "Datos de clientes finales" |
| `canales_cliente` | Sí: identificador de Telegram y email verificado de la ficha |
| `bookings` | Sí: turnos asociados a la ficha (también tras anonimizarla) |
| `booking_packs` | Sí: packs de sesiones asociados a la ficha |
| `bot_sessions` | Sí: identificador de Telegram y lo cargado en el alta |
| `inbound_messages` | Solo el id del mensaje del canal, sin texto. La poda a los 7 días existe como función (`prune_inbound_messages`) pero ningún job la ejecuta hoy: sin plazo |
| `notification_outbox` | Sí: destino y parámetros del aviso; se borra al anonimizar; las no pendientes se podan a los 30 días de `processed_at` y las pendientes no tienen plazo |
| `notifications_log` | Referencia a la ficha y la plantilla; el error se limpia al anonimizar |
| `codigos_web` | Hash del código de acceso; no el dato en claro |
| `sesiones_web` | Hash del token de sesión |
| `reservas_web_ip`, `fallos_codigo_web` | Hashes de IP y email para topes anti-abuso; el job de vencimiento los poda a la hora |
| `pedidos_codigo_web_global` | Sí, seudónimo: `email_hash` (HMAC del email) por cada pedido admitido, sin negocio ni ficha. Solo se poda dentro de `registrar_pedido_codigo_global` (filas de más de una hora, al entrar un pedido nuevo): sin pedidos nuevos quedan sin plazo |
| `claves_reserva_web` | Referencia a ficha y turno, sin datos propios; se poda a las 24 horas |
| `claves_idempotencia_panel` | Sí: respuesta de las altas del panel. Fila propia arriba |
| `solicitudes_cambio_email` | Sí: email nuevo del staff. Fila propia en "Datos de negocios y staff" |
| `tenant_users` | Sí: staff, con la invitación pendiente (`pending_invite_email` y `pending_invite_name`) |
| `tenant_user_permissions`, `permissions` | Solo ids y claves de permiso, sin datos personales |
| `avisos_negocio_config` | Preferencias de avisos del staff (booleanos), sin datos personales |
| `audit_log` | Ids y tipo de acción, sin datos personales en claro |
| `tenants` | Datos del negocio (nombre, estado, `billing_notes` internas). Ver "Datos de negocios y staff" |
| `slugs_anteriores` | Direcciones anteriores de la página del negocio; públicas |
| `tenant_integrations` | Referencias a secretos del Vault, no los secretos |
| `calendar_conexiones` | Fechas de conexión del calendario por profesional, sin el token (está en el Vault) |
| `oauth_state_nonces` | Nonces de la vuelta de OAuth, sin datos personales; vencen solos |
| `professionals`, `services`, `professional_services` | Nombres de profesionales y servicios, publicados en la web de reservas |
| `availability_rules`, `availability_blocks` | Horarios del negocio y de los profesionales, sin datos de clientes |
| `platform_admins`, `platform_settings` | Ids de cuentas de administración y configuración de plataforma |
| `payments` | Ningún rol de aplicación escribe hoy en esta tabla; si se usara, `webhook_payload` traería datos del pagador y la anonimización los limpia |

## Reglas que cruzan toda la tabla

- **Un backup conserva lo que después se borró.** Restaurar trae de vuelta a quien pidió el borrado. Por eso, después de
  restaurar, se reaplican las anonimizaciones y purgas posteriores (ver [`runbook-incidentes.md`](runbook-incidentes.md) y
  [`docs/restaurar-backup.md`](../restaurar-backup.md)).
- **Transferencia al exterior.** Supabase (la base, Auth y Storage, en `us-east-1`, EE.UU.), Render (EE.UU.), Sentry (EE.UU.), Vercel (sirve los frontends y ve la IP y las rutas de cada visitante), Telegram (mensajes del bot, con los datos de la ficha que la persona pide ver), Cloudflare (proxy con el tráfico de los backends en claro, la IP del visitante a Turnstile y el backup cifrado en R2), Resend y Google tratan datos fuera de Argentina, y
  Argentina no reconoce a EE.UU. como país con protección adecuada. Los datos que van a Sentry se filtran antes de
  salir. Falta documentar el acuerdo de tratamiento con cada proveedor. A revisar por un abogado.
- **Lo que no se hace:** no hay analítica de terceros en los frontends, no hay publicidad ni venta de datos. Si se
  crea un entorno de pruebas, no puede usar datos reales.
- **Datos sensibles.** El producto no pide datos de salud ni otros sensibles. Un negocio podría cargarlos en un campo
  libre; los términos de uso lo tienen que prohibir. A revisar por un abogado.
