# dashboard-backend

FastAPI (Render). Único punto por el que el `dashboard-frontend` llega a los datos y a Supabase Auth
(ARCHITECTURE.md §3.1.5): el navegador nunca habla con Supabase.

Arranque: `uvicorn dashboard_backend.main:crear_app_desde_entorno --factory` (variables en `.env.example`; si falta
alguna o es insegura, el proceso no arranca).

## Piezas

- `config.py`: configuración por entorno. Solo la anon key de Supabase; la service_role no se lee acá.
- Cliente de la REST de Supabase Auth (GoTrue) para login, MFA TOTP, invitación y logout: viene del paquete compartido `turnos_supabase_proxy`.
  Inyectable en `crear_app(cliente_auth=...)`; los errores de Supabase se traducen a mensajes genéricos.
- Cookies de sesión y middleware de origen/cookie: las da el paquete compartido `turnos_sesion` (`Config.cookies_sesion`; ver abajo).
- `dependencias.py`: `DependenciasDashboard` combina `platform_auth` y `platform_tenancy`. Un endpoint pide
  `Transaccion` con `Depends(deps.tx)`, `deps.tx_con_permiso("<permission_key>")` o `deps.tx_solo_owner` y recibe una
  conexión dentro de una transacción de `dashboard_service` con `app.current_tenant_id` y `app.current_actor_id`
  ya seteados desde el JWT verificado y el estado vivo de la base. COMMIT al terminar, ROLLBACK ante cualquier
  excepción. `tenant_id` no se toma nunca de body ni query; el header `X-Negocio-Id` solo lo propone (ver "Negocio
  activo"). Los logs del endpoint llevan `tenant_id` y
  `actor_type` (`observabilidad`); Sentry arranca sin PII.
- `url_logo.py`: arma la URL pública del logo guardado (`logo_url`) para las respuestas de settings y de logo.
- `rutas_catalogo.py`, `rutas_disponibilidad.py`, `rutas_settings.py`: catálogo, disponibilidad y settings del local
  (ver "Endpoints de catálogo"); las reglas y el SQL viven en `catalogo_servicios.py`, `catalogo_profesionales.py`,
  `catalogo_asignaciones.py`, `disponibilidad.py` y `settings_local.py`, sin FastAPI. `esquemas_catalogo.py` (cuerpos), `errores_db.py` (errores de Postgres a 4xx) y
  `escritura_sql.py`/`sql_parcial.py` (UPDATE parciales).
- `rutas_avisos.py` y `avisos_negocio.py`: quién del staff recibe los avisos al negocio y por qué canal (ver "Avisos al negocio"); `esquemas_avisos.py` (cuerpo) y `respuestas_avisos.py` (salida).
- `rutas_calendar.py` y `conexion_calendar.py`: conexión del Google Calendar de cada profesional (ver "Google Calendar por profesional"); el router solo traduce HTTP y el dominio no conoce FastAPI.
- `rutas_cuenta.py`, `cambio_email.py`, `correos_cuenta.py` y `reautenticacion.py`: la propia cuenta (`POST /cuenta/contrasena`, `POST /cuenta/email` y `/cuenta/email/confirmar`) y las dos piezas que reutiliza cualquier acción de la cuenta (ver "La propia cuenta").
- `rutas_recuperacion.py` y `recuperacion.py`: la contraseña olvidada (`/auth/recuperar`), sin sesión.
- `rutas_auth.py`: `POST /auth/invitacion/aceptar` y los parámetros de `/auth/*` (`servicios_auth`); login, MFA, refrescar, logout y sesión los define `turnos_sesion.rutas_auth`. `GET /health` devuelve 200 solo si responde `select 1` en Postgres (con `commit`, el SHA que corre de `RENDER_GIT_COMMIT`, o `desconocido`; 503 sin
  detalles en otro caso, con timeout de 3 s).

## Negocio activo

El token es de la cuenta, que puede pertenecer a varios negocios. Cada pedido con sesión dice con cuál opera en el
header `X-Negocio-Id` (CORS lo admite) y `platform_auth` lo valida en vivo dentro de la transacción: la cuenta pertenece
a ese negocio, la pertenencia está activa y aceptada y el negocio está activo. Sin el header vale la única pertenencia
vigente. `/auth/negocios`, `/auth/sesion` y `/auth/mfa/*` no exigen elegir negocio.

El segundo factor es de la cuenta: owner en cualquiera de sus negocios, o con un factor verificado, necesita `aal2` en
todos, y un código sirve para todos. Ninguna respuesta del panel dice en qué otros negocios está una persona.

| Estado | `codigo` | Cuándo |
|---|---|---|
| 403 | `negocio_no_disponible` | El negocio no existe, es ajeno o está suspendido, o la pertenencia está desactivada o sin aceptar: la misma respuesta en todos los casos. |
| 409 | `negocio_no_elegido` | Sin header y la cuenta tiene varios negocios. |
| 422 | `negocio_invalido` | El header no es un UUID. |

## Endpoints de auth

| Método y ruta | Body | Resultado |
|---|---|---|
| `POST /auth/login` | `email`, `password` | Cookies de sesión + `{"siguiente_paso": "listo" \| "verificar_mfa" (con `factor_id`) \| "enrolar_mfa", "expira_en"}`. 403 `sin_acceso_dashboard` si la cuenta no tiene ningún negocio (no se entregan cookies), salvo que tenga alguna invitación propia sin aceptar (`tenant_user_id`, opcional, se sigue admitiendo en el cuerpo y no hace falta). |
| `POST /auth/mfa/enrolar` | — | `{factor_id, qr_code, secret, uri}`. Acepta sesión `aal1` de owner (excepción de §3.6); con una sesión `aal2` exige un código TOTP reciente (403 `reautenticacion_requerida`) y avisa por email. |
| `POST /auth/mfa/verificar` | `factor_id`, `codigo` (6 dígitos) | Reemplaza las cookies por la sesión `aal2`. |
| `GET /auth/invitaciones` | (sesión de la cuenta, tenga o no negocios) | `{invitaciones: [{id, nombre}]}`: las que la cuenta puede aceptar (de su fila o sin cuenta a su email confirmado; pendientes, activas, de negocios `active`; una por negocio). |
| `POST /auth/invitaciones/{tenant_user_id}/aceptar` | (sin cuerpo; sesión de la cuenta) | Acepta una de las invitaciones de esa lista, tenga o no otros negocios (rige la regla de MFA de la cuenta). 200 `{tenant_id}` y `staff_invitation_accepted` en ese negocio; repetirlo no vuelve a auditar. Ajena, inexistente, desactivada o de un negocio no activo: 404 `invitacion_no_encontrada`. Después hay que llamar a `/auth/refrescar`. |
| `POST /auth/invitacion/aceptar` | `token_hash`, `password` | Canjea la invitación, define la contraseña y abre sesión. La contraseña pasa antes por la política del panel (12 caracteres o más, sin reglas de composición, rechazando las contraseñas comunes; la comprobación contra el email se hace después del canje): si no la cumple, 422 `contrasena_debil` y el enlace no se gasta. Supabase consume el enlace al canjearlo; si después rechaza la contraseña o no responde, la sesión canjeada queda en la cookie `__Host-dash_invitacion` (HttpOnly, Secure, `Path=/`, sin Domain, firmada, 15 minutos, atada a ese `token_hash`; el backend solo la lee en esta ruta) y la persona reintenta con otra contraseña sin otro enlace. La cookie de un enlace nunca vale para el de otra persona. Si vencen los 15 minutos, o la persona cambia de navegador después de un rechazo posterior al canje, el enlace ya está gastado y la cuenta queda sin contraseña. La salida es «Olvidé mi contraseña» desde el login, que fija la contraseña con un enlace por email; reinvitar no sirve (409 `staff_ya_en_este_negocio`). |
| `POST /auth/recuperar` | `email` | Siempre 202 `{"enviado": true}`, exista o no la cuenta: Supabase Auth manda el enlace después de responder. Tope por IP (el del login) y 3 pedidos por email y hora (429 `demasiadas_solicitudes`). |
| `POST /auth/recuperar/confirmar` | `token_hash`, `password`, `codigo?` | Fija la contraseña con el enlace del email (un solo uso, vence en una hora; si no, 400 `enlace_invalido`). Con segundo factor pide `codigo` (422 `codigo_mfa_requerido`). Misma política que el resto. Cierra todas las sesiones, deja `auth_password_recovered`, avisa por email y no abre sesión. Al agotar los códigos responde 429 `demasiados_codigos` y el enlace deja de servir (el tope por IP es 429 `demasiados_intentos` y no lo gasta). Si algo falla con el enlace ya canjeado, la sesión queda en la cookie `__Host-dash_recuperacion` (15 minutos, atada al `token_hash`) y se reintenta. |
| `POST /auth/refrescar` | — | Renueva las cookies con el refresh token de la cookie; si venció, 401 y borra las cookies. |
| `POST /auth/logout` | — | 204; cierra la sesión en Supabase (mejor esfuerzo) y borra las cookies. |
| `GET /auth/cuenta` | — | `{user_id}`: de quién es la sesión. Admite una cuenta sin negocio (con la misma regla de MFA) y cuenta para el tope de pedidos. |
| `GET /auth/negocios` | — | `{negocios: [{id, nombre, is_owner}]}`: solo los negocios de la propia cuenta. |
| `POST /auth/negocios/{tenant_id}/entrar` | — | Valida en vivo la pertenencia y el segundo factor, deja `auth_negocio_seleccionado` en el audit de ese negocio y devuelve `{tenant_id, is_owner, permisos}`. Con `aal1` de quien debe tener `aal2`, 403 `mfa_requerida` (se sube con `/auth/mfa/verificar` sin cerrar sesión). |
| `GET /auth/sesion` | — | `{user_id, tenant_id, is_owner, aal, permisos, factor_mfa_id}`. Con varios negocios y sin `X-Negocio-Id`, `tenant_id` e `is_owner` van en null y `permisos` vacío. `factor_mfa_id` es el factor TOTP verificado, consultado a Supabase Auth con el token de la sesión; es `null` si no tiene, o si Supabase no responde o limita. Si da la sesión por inválida, 401 `no_autenticado`. |

Errores: `{"detail": {"codigo": ..., "mensaje": ...}}`, el mismo formato que usa `platform_auth`. Un cuerpo o parámetro que no cumple el modelo (en cualquier ruta, no solo en `/auth/*`) responde 422 `parametros_invalidos` con un mensaje fijo, sin `loc`, `type`, `msg` ni lo recibido (una contraseña, por ejemplo); un cuerpo ilegible (bytes que no son UTF-8) responde ese mismo 422. El contrato OpenAPI no declara `HTTPValidationError`: el 422 usa `ErrorOut`. Toda fecha o fecha y hora que recibe el panel tiene que estar entre los años 2000 y 2100 (`turnos_http.fechas`), y las horas de las reglas de disponibilidad van sin zona: si no, 422 `parametros_invalidos`.

### Protección contra fuerza bruta

Módulo compartido `apps/shared/turnos_proteccion_login` (limitador en memoria, IP real y verificación de Turnstile). Los
contadores viven en el proceso: con varias instancias cada una cuenta por separado.

- `POST /auth/login`, `/auth/mfa/verificar` y `/auth/invitacion/aceptar` cuentan intentos por IP; `/auth/refrescar` tiene su
  propio contador por IP (`LOGIN_LIMITE_REFRESCO`, mayor);
  al superar `LOGIN_LIMITE_IP` responden 429 `demasiados_intentos` con `Retry-After`.
- `POST /auth/login` además bloquea un email tras `LOGIN_LIMITE_EMAIL` intentos **fallidos** (credenciales
  inválidas) en la ventana; un login correcto no cuenta.
- Con `TURNSTILE_SECRET_KEY`, `/auth/login` y `/auth/invitacion/aceptar` exigen `turnstile_token` (el que da el
  widget de Cloudflare; `/auth/recuperar` y `/auth/recuperar/confirmar` también, con las actions
  `recuperar_contrasena` y `nueva_contrasena`): sin token válido, 400 `turnstile_invalido` sin llegar a Supabase; si Cloudflare no responde,
  503 `turnstile_no_disponible` (falla cerrado). **En producción (`RENDER` definido) la clave es obligatoria**: sin ella
  el servicio no arranca, y el token tiene que haberse generado en el dominio de `DASHBOARD_ORIGIN` y con la action del
  formulario (`login` o `aceptar_invitacion`). Solo en desarrollo, con la variable vacía el campo es opcional y se
  ignora; ahí tampoco se comparan hostname ni action.
- Los logs nunca llevan email, IP ni token.

| Variable | Defecto | Efecto |
|---|---|---|
| `ORIGEN_CABECERA_NOMBRE`, `ORIGEN_CABECERA_SECRETO` | sin valor: no arranca | Cabecera secreta que agrega Cloudflare a cada pedido al origen; sin ella (o con otro valor, o repetida) el servicio responde 403. `GET /health` queda exento. Con la verificación activa, `CF-Connecting-IP` solo se confía en pedidos que la traen. Ver `docs/deploy.md`, "Origen exclusivo de Cloudflare" |
| `ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO` | no definida | `1` desactiva la verificación anterior en desarrollo; se rechaza en producción (`RENDER` definido o `CALENDAR_OAUTH_ENTORNO=produccion`) |
| `TURNSTILE_SECRET_KEY` | sin valor: en producción no arranca | Clave secreta de Turnstile. Obligatoria en producción; solo en desarrollo vacía = captcha apagado. |
| `LOGIN_IP_HEADER` | vacío (IP del socket) | `CF-Connecting-IP` o `X-Forwarded-For`; sin esto los headers de IP se ignoran. Otro valor impide arrancar. |
| `LOGIN_PROXIES_CONFIABLES` | 1 | Con `X-Forwarded-For`, proxies propios delante de la app (entero >= 1). |
| `LOGIN_LIMITE_IP` | 20 | Intentos por IP en la ventana (entero >= 1). |
| `LOGIN_LIMITE_EMAIL` | 5 | Intentos fallidos por email en la ventana (entero >= 1). |
| `LOGIN_LIMITE_REFRESCO` | 60 | Intentos por IP en la ventana en `/auth/refrescar`, con contador propio (entero >= 1). |
| `PANEL_LIMITE_PEDIDOS_SESION` | 300 | Pedidos por minuto de una sesión a la API autenticada (`tope_pedidos.py` sobre `turnos_http.tope_pedidos`): 429 `demasiados_pedidos` con `Retry-After` (entero >= 1). |
| `PANEL_LIMITE_PEDIDOS_NEGOCIO` | 900 | Lo mismo por negocio, sumando sus sesiones (una sola sesión llega antes a su propio tope); se cuenta con la pertenencia ya validada (entero >= 1). En memoria: cada instancia cuenta por separado. El aviso `tope_de_pedidos` dice el `tenant_id` cuando se conoce; en el de sesión es el último negocio validado en ella (en memoria, hasta 10.000 sesiones) y falta si no hay ninguno o el pedido declara otro. |
| `LOGIN_VENTANA_SEG` | 900 | Ventana de ambos límites, en segundos (entero >= 1). |
| `REAUTENTICACION_TOTP_SEG` | 300 | Antigüedad máxima del último código TOTP para cambiar la propia contraseña o el email (de 30 a 43200; fuera de rango el servicio no arranca). |
| `RESEND_API_KEY`, `EMAIL_REMITENTE` | (obligatorias en producción) | Emails de la cuenta: el enlace del cambio de email y el aviso al viejo. En desarrollo pueden faltar las dos juntas (el cambio responde 503); una sola es un error. |

Un valor inválido (por ejemplo un límite 0) hace que el servicio no arranque.

El mail de invitación de Supabase tiene que apuntar a una página del dashboard-frontend con
`#token_hash={{ .TokenHash }}` (plantilla "Invite user"; en el fragmento, para que el token no llegue a los logs del hosting); esa página manda `token_hash` y la contraseña elegida a
`/auth/invitacion/aceptar`.

## La propia cuenta (`rutas_cuenta.py`, `reautenticacion.py`)

`POST /cuenta/contrasena` (`contrasena_actual`, `contrasena_nueva`) cambia la contraseña de quien tiene la sesión; la
cuenta sale siempre del token, nunca del cuerpo. La contraseña nueva cumple la política de `turnos_sesion.contrasenas` (12
caracteres o más, sin reglas de composición; se rechazan las contraseñas comunes, las repetidas, las secuencias
triviales y las que contienen el email o el nombre del negocio) y es distinta de la actual. Cómo se
confirma la identidad:

- **Owner** (y cualquier sesión `aal2`): un código TOTP verificado hace poco (`REAUTENTICACION_TOTP_SEG`, 300 por
  defecto; el borde es inclusivo). Sin él, 403 `reautenticacion_requerida` sin tocar nada: se vuelve a verificar un
  código en `POST /auth/mfa/verificar` y se repite. Lo exige la dependencia `reautenticar`.
  La misma ventana la piden las acciones de escalada: invitar, cambiar permisos, dar o quitar owner, desactivar a un
  owner y anonimizar a un cliente (invitar, permisos y owners con la dependencia `totp_reciente`, que decide con el token; desactivar a un owner dentro de
  su transacción). Anonimizar a un cliente, si quien lo pide no tiene segundo factor, exige su contraseña actual en el
  cuerpo (`reautenticar_accion_irreversible`).
- **Staff `aal1` sin ningún factor verificado**: no tiene TOTP, así que confirma con su contraseña actual (`confirmar_contrasena_actual`). Si tiene un factor verificado (aal1 no prueba lo contrario) o no se puede consultar, se le exige el código TOTP reciente (403 `reautenticacion_requerida`).
  Se comprueba contra Supabase Auth con un login de prueba que se cierra enseguida. Los fallos cuentan contra el mismo
  tope que el login por email (`LOGIN_LIMITE_EMAIL` en `LOGIN_VENTANA_SEG`, por persona): agotado, 429
  `demasiados_intentos`; una contraseña incorrecta es 400 `contrasena_actual_incorrecta` (no 401: el panel lo tomaría
  por sesión vencida).

El owner también manda la contraseña actual: el código TOTP prueba que tiene el celular, la contraseña que es quien
la conoce. Al cambiarla se cierran las demás sesiones de la persona (`scope=others` de Supabase); la de este navegador
sigue abierta. Si Supabase no logra cerrarlas, la respuesta es 502 `sesiones_no_cerradas` (la contraseña ya cambió y
el evento y la auditoría quedaron). Errores de dominio: 422 `contrasena_debil`, 422 `contrasena_igual_a_la_actual`.
Cada cambio y cada rechazo dejan el evento `cambio_credenciales` (motivo: `contrasena_cambiada`,
`contrasena_actual_incorrecta`, `limite_intentos`, `contrasena_debil`, `contrasena_igual_a_la_actual`,
`sesiones_no_cerradas`) y el cambio, la fila de auditoría `auth_password_changed`; ninguno lleva contraseñas, tokens ni
el email.

La contraseña, el email y el segundo factor son de la cuenta, no de un negocio. Las filas `auth_password_changed`,
`auth_password_recovered` y `auth_email_changed` se escriben en el `audit_log` de **cada negocio activo de la cuenta**
(`auditoria_auth`), sin nada que nombre a los demás. Un código TOTP verificado con un negocio activo vale como reciente
en cualquiera. Desactivar a alguien del equipo solo le corta el acceso a ese negocio: sus sesiones siguen.

### Cambiar el propio email

Dos pasos, los dos de quien tiene la sesión (la cuenta sale siempre del token):

1. `POST /cuenta/email` (`email_nuevo`, `contrasena_actual`) → 202. La identidad se confirma igual que para la
   contraseña (owner: TOTP reciente y contraseña actual; staff: su contraseña actual, con el mismo tope de fallos). Guarda
   una solicitud de un solo uso que vale 24 horas (`solicitudes_cambio_email`: solo el hash SHA-256 del token; pedir otra
   borra la anterior de la cuenta, se haya pedido desde el negocio que sea, aunque hoy no pueda entrar a él) y manda el enlace `<DASHBOARD_ORIGIN>/cuenta/confirmar-email#token=<token>` al email NUEVO por
   Resend (`correos_cuenta.py`). El pedido deja la fila de auditoría
   `auth_email_change_requested` en el negocio desde el que se hizo. No cambia nada hasta confirmar y responde igual con un email libre que con uno que ya es
   de otra cuenta (no lo consulta). Errores de dominio: 422 `email_invalido`, 422 `email_igual_al_actual`, 429
   `demasiadas_solicitudes` (3 pedidos por persona y hora), 503 `email_no_enviado` (la solicitud se borra) y 503
   `email_no_disponible` (sin `RESEND_API_KEY`/`EMAIL_REMITENTE`, solo posible en desarrollo).
2. `POST /cuenta/email/confirmar` (`token`) con la sesión iniciada → 200. Cambia el email de acceso en Supabase Auth
   (Auth Admin API, ya confirmado; la ficha del staff lee el email de Auth, no hay otra copia), marca la solicitud como
   usada, avisa al email viejo (de mejor esfuerzo: si el aviso falla, el cambio queda) y cierra las demás sesiones. Un token
   inexistente, de otra persona o de un negocio en el que la cuenta no está es 400 `solicitud_email_invalida` (el mismo error para los tres);
   vencido, 400 `solicitud_email_vencida`; usado, 400 `solicitud_email_usada`; 409 `email_en_uso` si el email ya es de otra
   cuenta (recién acá se sabe, y solo lo ve quien recibió el enlace); 502/503 `cambio_email_fallido` si la Auth Admin API
   falla (la solicitud sigue valiendo). Cinco intentos fallidos en 15 minutos bloquean con 429 `demasiados_intentos`.

Cada rechazo y el cambio dejan el evento `cambio_credenciales` (motivos `email_invalido`, `email_igual_al_actual`,
`limite_solicitudes_email`, `solicitud_email_invalida`, `solicitud_email_vencida`, `solicitud_email_usada`,
`email_en_uso`, `email_cambiado`, además de los de la contraseña) y el cambio la auditoría `auth_email_changed`; ninguno
lleva el email ni el token. Los emails salen directo por Resend y no por la cola de avisos: la cola es de turnos y no
puede llevar el token (en la base solo vive su hash). `RESEND_API_KEY` y `EMAIL_REMITENTE` son obligatorias en
producción.

## Endpoints de catálogo, disponibilidad y settings

Lecturas (`GET`): cualquier staff activo del tenant. Escrituras: el permiso de la tabla (el owner vivo los tiene todos).
Lo de otro tenant o inexistente es siempre 404. Detalle de cada ruta en el docstring de su módulo.

| Recurso | Rutas | Escritura exige |
|---|---|---|
| Servicios | `/servicios`, `/servicios/{id}` (GET, POST, PATCH, DELETE) | `edit_prices` (todo lo que escribe) |
| Profesionales | `/profesionales`, `/profesionales/{id}` (GET, POST, PATCH, DELETE) | `manage_staff` |
| Servicios de un profesional | `/profesionales/{id}/servicios` (GET), `.../{service_id}` (PUT, DELETE) | `manage_staff` |
| Reglas semanales | `/reglas-disponibilidad`, `/{id}` (GET, POST, PATCH, DELETE) | `manage_schedule` |
| Bloqueos | `/bloqueos-disponibilidad`, `/{id}` (GET, POST, PATCH, DELETE) | `manage_schedule` |
| Settings del local | `/local/settings` (GET, PATCH; el GET trae también `logo_url`) | `manage_schedule` |
| Marca del local | `/local/logo` (POST, DELETE), `/local/apariencia` (PATCH) | `manage_schedule` |

- `confirmation_mode` acepta `auto` y `approval`; `deposit` devuelve 422 hasta que se integre el cobro.
- Desactivar un profesional (`PATCH {"is_active": false}`), o cambiar o quitar su cuenta (`tenant_user_id`), retira en la
  base su conexión de Google Calendar (ver "Google Calendar por profesional").
- Validación: la forma la revisa Pydantic; los límites de datos (duración > 0, precio >= 0, fin > inicio, día 0-6,
  bloqueo no vacío, `booking_approval_timeout_hours` 1-168) los hace cumplir la base y `errores_db.py` los traduce:
  `check` -> 422 `valor_invalido`, clave foránea al escribir -> 422 `referencia_invalida`, al borrar -> 409 `en_uso`
  (se desactiva en lugar de borrar), único -> 409 `duplicado`.
- Marca (`rutas_marca.py` + `marca_local.py`): `POST /local/logo` recibe los bytes de la imagen como cuerpo (no
  multipart; PNG, JPG o WebP de hasta 1 MB, tipo decidido por los bytes) y la sube a Supabase Storage con
  `turnos_almacenamiento`, fuera de toda transacción y con timeout explícito; después guarda `settings.logo_ruta` con su auditoría
  (transacción con `pg_advisory_xact_lock` por tenant). Cada subida usa un nombre de objeto único
  (`<tenant_id>/logo-<id>.<ext>`), así que ninguna operación borra lo que otra guardó; tras el COMMIT se borra el
  objeto reemplazado y lo viejo que no sea el `logo_ruta` vigente (con una gracia de 5 minutos). `DELETE` quita primero
  la clave y después borra el objeto: la ruta nunca apunta a algo inexistente y un fallo deja a lo sumo un huérfano en
  el log. Tipo inválido: 422 `logo_tipo_invalido`; imagen corrupta, con datos después de su fin o de más de 2048 x 2048 px (el panel achica antes, en el navegador, lo que mide hasta 4096): 422 `logo_invalido` (lo que se guarda es una copia re-codificada, sin EXIF ni ubicación); más de 1 MB: 413; Storage caído, sin respuesta o sin configurar: 503
  `almacenamiento_no_disponible` (la base no cambia).
  `PATCH /local/apariencia` guarda `color_principal`, `color_secundario` (`#RRGGBB`) y `cancelacion_plazo_horas`
  (0-720); un valor inválido es 422 `apariencia_invalida` sin repetir lo recibido. El cliente de Storage se crea al
  arrancar con `SUPABASE_URL` y `SUPABASE_SERVICE_ROLE_KEY` (la misma clave de la Auth Admin API) y el bucket público de solo lectura
  `logos`. `GET /local/settings` y las respuestas de `POST` y `DELETE /local/logo` traen además `logo_url` (`url_logo.py`):
  la URL pública del logo guardado, armada sin red con `turnos_almacenamiento.url_publica_logo` a partir de `SUPABASE_URL` y
  `logo_ruta`, o `null` si no hay logo, si la ruta guardada no es un logo del propio negocio o si falta una URL de
  proyecto válida (nunca un error del pedido). `logo_ruta` sigue en `settings`.
- `PATCH /local/settings` mezcla claves de primer nivel (`null` borra la clave), no admite `logo_ruta` (ni con `null`: 422
  `logo_no_editable`; el logo lo escriben solo `POST` y `DELETE /local/logo`, que mantienen Storage y la clave de a
  una) y solo hace `UPDATE tenants SET
  settings`; el resto de las columnas de `tenants` no es escribible por este rol. Acepta `booking_max_advance_days` (la
  anticipación máxima de reserva: entero de 1 a 365, 90 si no se configuró; fuera de rango o no entero, 422
  `anticipacion_maxima_invalida`), y `GET` y `PATCH /local/settings` la devuelven siempre, con el default si el negocio no
  la configuró. Mandar `booking_max_advance_days` en el `PATCH` (también con `null`) exige ser owner: si no lo es, 403.
- **Auditoría** (`platform_audit.registrar`, en la misma transacción del cambio: si el registro falla, el cambio se
  revierte; el actor es el staff de la sesión, sin datos personales ni nombres en la metadata):

  | Acción | Entidad | Metadata |
  |---|---|---|
  | `service_created` / `service_updated` / `service_deleted` | `services` | `campos` cambiados (solo nombres de columna) y `precio` `{anterior, nuevo}` cuando hay alta, baja o cambio de precio |
  | `professional_created` / `professional_updated` / `professional_deactivated` / `professional_deleted` | `professionals` | `campos` cambiados (`professional_deactivated` cuando el PATCH pone `is_active=false`) |
  | `settings_updated` | `tenants` | `claves` de `settings` enviadas (nunca los valores) |

  Reglas, bloqueos y la asignación de servicios a profesionales no se auditan.

## Staff y permisos (`rutas_staff.py`, dominio en `staff.py`)

| Método y ruta | Exige | Resultado |
|---|---|---|
| `GET /staff` | `manage_staff` | Staff del tenant: `id`, `nombre` (string o `null`), `email` (string o `null`), `is_owner`, `is_active`, `es_yo`, `invitacion_pendiente` (la cuenta todavía no aceptó: no tiene acceso), `created_at`, `permission_keys`. Nombre y email vienen de `public.get_tenant_staff_identity`: con cuenta vinculada, `email` es el de la cuenta y `nombre` es el `display_name` de la persona en este negocio y, si falta, el nombre de la cuenta; con invitación pendiente, `email` es el de la invitación y `nombre` es `null`. Nunca trae `auth_user_id`. |
| `POST /staff/invitaciones` `{email, nombre, permission_keys}` | owner vivo | `platform_auth.invitar_staff`. `nombre` es obligatorio (texto de 1 a 120 caracteres; se limpian los espacios): si falta o es inválido, 422 `{detail: {codigo: "nombre_invalido", mensaje: "Nombre inválido: ..."}}` sin repetir el valor y sin llamar a la API. Queda guardado como `display_name` de la persona en este negocio. Email sin cuenta (o con una que nunca confirmó): invitación de Supabase (con `nombre` como user metadata `full_name`) y pertenencia que la cuenta acepta al confirmar su email si es lo único que tiene, contando las invitaciones sin cuenta a su email (si no, la acepta con su sesión). Email con cuenta confirmada: después de responder, un email que nombra al negocio y lleva el enlace `<DASHBOARD_ORIGIN>/invitaciones/{tenant_user_id}` (de mejor esfuerzo; reinvitar lo vuelve a mandar). En los dos casos la pertenencia nace pendiente y `GET /staff` la muestra igual: nada dice si el email ya tenía cuenta. Respuesta en los dos casos: 201 `{tenant_user_id, creado: true}`; 200 `{..., creado: false}` si ya estaba invitado en este negocio (no cambia permisos). Un email que el equipo muestra en una fila desactivada (de la cuenta que sea o sin cuenta: se reactiva desde la lista), o de quien aceptó y tiene la cuenta confirmada, es 409 `staff_ya_en_este_negocio`; aceptado con la cuenta sin confirmar es 200 `creado: false` y se reenvía la invitación. "Ya está en este negocio" se decide por el email que el negocio ve en su listado; un email que no conoce, de alguien que ya tiene una fila, crea una invitación sin cuenta que responde y se lista como cualquier otra y que la cuenta de ese email acepta con su sesión, salvo que tenga en el negocio una fila de owner (ARCHITECTURE.md §2.9). Toda respuesta exitosa tarda al menos 1,5 s (`staff.DURACION_MINIMA_INVITACION_SEG`). Topes en memoria, contados por pedido que pasa la validación de forma y después de comprobar que quien pide es owner vivo (403 `no_es_owner` no gasta cupo): 10 por persona y hora, 20 por negocio y hora y 100 por negocio y día; agotado alguno, 429 `demasiadas_invitaciones` con `Retry-After`, sin llamar a la API. Un rechazo definitivo de la API (clave de servicio mal configurada, email que Supabase no acepta) es 502 `invitacion_rechazada`; una falla transitoria, 503 `invitacion_no_enviada`. |
| `PUT /staff/{id}/permisos` `{permission_keys}` | owner vivo | Reemplaza el set. 422 `permiso_desconocido` si alguna clave no está en el catálogo. |
| `PUT /staff/{id}/owner` `{is_owner}` | owner vivo | Da o quita `is_owner`. No se le da a alguien desactivado (409 `staff_inactivo`) ni a quien todavía no aceptó la invitación (409 `invitacion_pendiente`). |
| `POST /staff/{id}/desactivar`, `/reactivar` | `manage_staff` (owner vivo si el objetivo es owner) | `is_active` false/true; nunca se borra la fila. Reactivar sin ser owner deja a la persona sin permisos (se borran antes de reactivar y queda `staff_permissions_changed` en `audit_log`); si reactiva un owner, los permisos se conservan. Reactivar deja la pertenencia pendiente de aceptar (lo hace la base), avisa a la persona como en una invitación nueva y consume los topes de invitaciones (429 `demasiadas_invitaciones`, sin cambiar nada). |

- `manage_staff` no alcanza para dar permisos ni `is_owner` (se podría auto-promover): esas rutas piden owner vivo, leído
  de la base en la misma transacción que la escritura. Un staff desactivado pierde el acceso en su próximo request.
- Una pertenencia sin aceptar no tiene efectos: no puede ser owner, no cuenta como último owner ni como destinataria de
  avisos, y no los recibe.
- Último owner activo: lo protege el trigger de la base; el rechazo sale como 409 `ultimo_owner` con mensaje claro.
- Destinatarios de avisos: el local no puede quedar sin nadie que reciba los avisos por email (reciben el owner y quienes
  ven y gestionan turnos, `view_bookings` y `approve_bookings`, salvo que su configuración los apague). Si
  `PUT /staff/{id}/permisos` (quitar `view_bookings` o `approve_bookings`), `PUT /staff/{id}/owner` (quitar `is_owner`) o `POST /staff/{id}/desactivar` dejaría al local sin
  ningún destinatario, la base lo rechaza y la respuesta es 409 `sin_destinatario_de_avisos` con un mensaje que pide elegir
  a otra persona para recibirlos; no se escribe nada ni se audita.
- Invitaciones: `crear_app(cliente_admin=...)`. `main.py` crea el cliente una vez al arrancar con
  `SupabaseAuthAdmin.desde_entorno()` (`SUPABASE_URL` y `SUPABASE_SERVICE_ROLE_KEY`; la clave no pasa por `Config`) y el
  servicio no arranca si faltan. Una app armada sin cliente responde 503 `invitaciones_no_configuradas`; fallo de la API: 503 (reintentable) o 502, sin detalles ni el email.
- Nombre y email del staff no van a logs ni a `audit_log`.
- Auditoría (`audit_log`, sin email ni nombre): `staff_invited`, `staff_invitation_accepted`, `staff_permissions_changed` (claves agregadas y quitadas),
  `staff_owner_granted`/`staff_owner_revoked`, `staff_deactivated`/`staff_reactivated`. Lo que no cambia nada no audita.

## Avisos al negocio (`rutas_avisos.py`, dominio en `avisos_negocio.py`)

| Método y ruta | Exige | Resultado |
|---|---|---|
| `GET /local/avisos` | `manage_staff` | `{staff, canales}`. `staff`: las personas activas que aceptaron su invitación, con `id`, `nombre`, `email`, `is_owner`, `es_yo`, `es_default` (true si no tiene fila propia y rige el default por rol), `recibe_avisos`, `canal_email`, `canal_whatsapp`, `puede_recibir` (owner, o con `view_bookings` y `approve_bookings`) y `recibe_por_email` (`puede_recibir`, `recibe_avisos` y `canal_email`). `canales`: `email` disponible, `whatsapp` visible pero no disponible. |
| `PUT /local/avisos` `{cambios: [...]}` | `manage_staff` | Aplica los cambios y devuelve lo mismo que el `GET`. Cada cambio es `{staff_id, por_defecto: true}` (la persona vuelve al default: se borra su fila) o `{staff_id, recibe_avisos, canal_email}` (se crea o actualiza su fila). De 1 a 100 cambios por pedido. |

- Los avisos llevan datos del turno: solo puede recibirlos el owner o quien tiene `view_bookings` y `approve_bookings`
  (ver y gestionar turnos). Sin fila, todos ellos los reciben por email. Una fila solo puede apagarlos, no sumar a quien no
  cumple; borrarla devuelve el default.
- `canal_whatsapp` solo admite falso (todavía no hay envío por WhatsApp): activarlo es 422 `canal_no_disponible`.
- Errores 4xx con código propio (nunca 500): 422 `cambio_invalido` (mezcla `por_defecto` con preferencias, o falta una de las
  dos), `staff_repetido`, `staff_inexistente` (persona inexistente o de otro negocio, sin distinguirlas), `canal_no_disponible`;
  409 `staff_inactivo`; 409 `invitacion_pendiente`; 409 `sin_destinatario_de_avisos` (el cambio dejaría al negocio sin ningún destinatario de email: la
  base lo rechaza, no se escribe ni se audita nada); 409 `conflicto_de_concurrencia` (reintentable: deadlock o fallo de
  serialización). Cuerpo mal formado o más de 100 cambios: 422 de validación.
- Concurrencia: las filas de `tenant_users` de las personas tocadas se bloquean en orden de id (un cambio y la baja de la misma
  persona se serializan) y la base toma un lock por negocio antes de contar destinatarios, así que dos pedidos simultáneos
  no lo dejan en cero. El trigger se difiere mientras se aplican los cambios del pedido (se puede intercambiar al
  destinatario en un solo `PUT`, en cualquier orden) y se exige al final.
- Auditoría (`audit_log`, actor de la sesión, sin nombres ni emails): `avisos_negocio_updated` sobre `avisos_negocio_config`,
  con `cambios` (`staff_id`, `por_defecto`, `recibe_avisos`, `canal_email`). Volver al default también audita. Una fila por
  `PUT` que cambió algo, y su metadata lista solo a las personas que cambiaron; un `PUT` que no cambia nada (mismas
  preferencias, o default de quien ya lo tiene) no escribe ni deja fila de auditoría.

## Clientes finales y derecho al olvido (`rutas_clientes.py`)

| Método y ruta | Permiso (§2.4) | Resultado |
|---|---|---|
| `GET /clientes?busqueda=&limite=&offset=` | `view_bookings` | Lista del tenant; `busqueda` filtra por nombre o teléfono. Cada ficha entregada en la página cuenta para la alerta de lectura masiva (§6.3 de `ARCHITECTURE.md`), igual que abrir el detalle: paginar no esquiva el conteo; una página vacía no suma y una ficha repetida en la misma página cuenta una vez. |
| `GET /clientes/{id}` | `view_bookings` | Detalle con `extra_data` y las `notas` internas. 404 si no existe o es de otro tenant. Abrirlo cuenta para la alerta de lectura masiva. |
| `POST /clientes` | `manage_customers` | Alta manual: `phone` (obligatorio; se guarda en E.164), `name`, `extra_data`. 409 `cliente_duplicado` (con el `cliente_id` existente) si el teléfono ya está cargado en el tenant (§2.8). Sin `view_bookings`, `phone`, `email`, `notas` y `extra_data` vuelven en null. |
| `PATCH /clientes/{id}` | `manage_customers` | Corrige `phone`/`name`/`email`/`extra_data`/`notas` (hasta 1000 caracteres; null o vacío las borra; 422 `notas_invalidas` si llevan un NUL). La auditoría nombra los campos, nunca sus valores. 409 `cliente_anonimizado` si ya fue anonimizado. 422 `sin_cambios` si no manda ningún dato. Sin `view_bookings`, `phone`, `email`, `notas` y `extra_data` vuelven en null. |
| `GET /clientes/{id}/unir?absorber_id=` | `view_bookings` | Con qué email quedaría la ficha `id` al unirle la otra, sin cambiar nada: `{email, en_conflicto}`. `email` es el único con el que se va a poder entrar desde la web (null si ninguna tiene); `en_conflicto` avisa que la unión se va a rechazar y entonces `email` es null. Las dos fichas cuentan como leídas. |
| `POST /clientes/{id}/unir` | `manage_customers` | Une dos fichas de la misma persona: queda la de la ruta y la de `absorber_id` se anonimiza (§2.3 de `ARCHITECTURE.md`). El cuerpo lleva además `email_mostrado`, obligatorio: el que se vio en `GET /clientes/{id}/unir`, o null si no había (sin ese campo, 422). Con `view_bookings`, si la ficha quedaría con otro email (sin distinguir mayúsculas) responde 409 `email_cambiado` y no une nada. Sin `view_bookings`, `phone`, `email`, `notas` y `extra_data` vuelven en null. |
| `POST /clientes/{id}/telefono/confirmar` `{telefono}` | `manage_customers` | Da por comprobado el teléfono de la ficha (el que se escribió en la web): desde ahí el bot reconoce a la persona como con un número cargado por el negocio. `telefono` es el que se vio en pantalla: 409 `telefono_cambiado` si la ficha ya tiene otro. Si otra ficha vigente tiene ese número, 409 `cliente_duplicado` con `cliente_id` (y `cliente_nombre` solo con `view_bookings`), sin marcar ni unir. Repetirlo responde la ficha sin volver a marcarla. Cada intento sobre una ficha del negocio queda en la auditoría con quién lo hizo, también el que responde error: `customer_phone_confirmed` si la marca cambia y `customer_phone_checked` con `resultado` en los demás casos; el número no se guarda, y si no se puede registrar no se responde el resultado. La ficha informa `telefono_sin_comprobar`. Sin `view_bookings`, `phone`, `email`, `notas` y `extra_data` vuelven en null. |
| `POST /clientes/{id}/anonimizar` | `delete_customers` | Llama a `anonymize_end_customer`, hace COMMIT y recién entonces limpia Google Calendar. |

El alta y la edición cuyo teléfono o email ya es de otra ficha responden 409 con su `cliente_id` y quedan en la auditoría como `customer_duplicate_rejected` sobre esa ficha, con quién lo hizo y el `campo` repetido, sin el valor. No queda nada más del pedido (la clave de idempotencia tampoco), y si no se puede registrar no se responde cuál es la otra ficha.

No hay `DELETE`: `dashboard_service` no puede borrar `end_customers` (§3.2); borrar es anonimizar.

Escribir una ficha no la entrega a quien no puede verla: alta (también la repetida con su `Idempotency-Key`), edición,
unión y confirmación del teléfono se hacen igual sin `view_bookings`, con esos datos en null. Con `view_bookings`, cada ficha entregada cuenta para
la alerta de lectura masiva.

- **Teléfono:** `apps/shared/turnos_telefonos.normalizar_e164`, la misma función que usa el bot (§2.8), para que el alta
  manual y el alta por bot deduplicen. Acepta números sin `+`: sin `+` ni `00` se asume Argentina y todo número
  argentino se guarda como celular `+549` + área + abonado (admite el `0` de área, el `15` y la falta del `9`:
  `011 15-5550-0101`, `+54 11 5550-0101` y `5491155500101` dan el mismo valor); los de otro país necesitan `+` o
  `00`. Lo ambiguo da 422 `telefono_invalido`.
- **`sin_cliente_identificable`:** se deriva de `deleted_at` (los turnos `confirmed` de un cliente anonimizado se
  muestran sin cliente identificable; los `pending` futuros los cancela la base).
- **`extra_data`:** solo acepta las claves que el tenant declara en `tenants.settings.end_customer_extra_fields`
  (lista de claves o de `{"key": ..., "label": ...}`); sin configuración solo se acepta `{}`. Valores escalares.
- **Calendario:** segunda transacción, tras el COMMIT del borrado: `calendar_scrub_targets` + `anonimizar_eventos`. Cada
  evento no limpiado queda en `audit_log` como `calendar_scrub_failed` con `{"event_id", "motivo"}` y, si se conoce la conexión,
  `integration_id` (sin PII). Lo que se limpia en el momento cierra su limpieza pendiente, en otra transacción
  (`calendar_cerrar_limpiados`). Si Google
  no está configurado (`GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_OAUTH_REDIRECT_URI`,
  `CALENDAR_OAUTH_STATE_SECRET`) el motivo es `configuracion_calendar` y el borrado no se rompe. Se emite además el log
  estructurado `anonymize_end_customer` (solo ids y conteos).

## Turnos y packs (`rutas_turnos.py`, `gestion_turnos.py`, `cierre_turnos.py`, `avisos_turnos.py`, `turnos.py`)

`rutas_turnos.py` es un router de módulo y solo traduce HTTP (la fábrica de Calendar y las opciones de avisos salen de `app.state`). Las reglas (alta, movimiento, cambios de estado, packs) están en `gestion_turnos.py`; la etapa posterior al COMMIT (Calendar y respuesta) en `cierre_turnos.py`; los avisos al cliente en `avisos_turnos.py`; los cuerpos en `esquemas_turnos.py` y el SQL en `turnos.py`. Ninguno de esos módulos importa FastAPI.

| Método y ruta | Permiso (§2.4) | Resultado |
|---|---|---|
| `GET /turnos?desde=&hasta=&estado=&professional_id=&cambio_pendiente=` | `view_bookings` | Turnos que se superponen con el rango (fechas con zona horaria), vía `turnos_queries`. Con `cambio_pendiente=true` solo los que tienen un cambio de horario por resolver (vigente, o vencido que el job todavía no revirtió) y el rango es opcional; sin esa marca `desde` y `hasta` son obligatorios (422 `rango_requerido`). Cada turno trae `starts_at_propuesto`, `ends_at_propuesto` y `cambio_pendiente_expira_at` (nulos si no hay cambio), `recordatorio_enviado` y `cliente_confirmo`; nunca las notas. |
| `GET /turnos/{id}` | `view_bookings` | Detalle, con `recordatorio_enviado`, `cliente_confirmo` y las `notas` internas de la ficha. 404 si no existe o es de otro tenant. Abrirlo cuenta para la alerta de lectura masiva (§6.3 de `ARCHITECTURE.md`); el listado de turnos no. |
| `POST /turnos` | `approve_bookings` y `view_bookings` | Alta del negocio: nace `confirmed`, dura lo que el servicio; `booking_pack_id` opcional consume una sesión. |
| `POST /turnos/{id}/aprobar`, `/rechazar` | `view_bookings`, y además `approve_bookings` o ser el profesional vinculado (`professionals.tenant_user_id`) | `pending` a `confirmed` / `cancelled`. Aprobar un turno de quien ya no atiende da 409 `turno_sin_quien_lo_atienda`. `/rechazar` admite un cuerpo opcional `{motivo}`: hasta 200 caracteres y sin caracteres de control (422 si no cumple). El cliente lo ve en el aviso y en sus turnos de la web. |
| `POST /turnos/{id}/cambio/aprobar`, `/rechazar` | `approve_bookings` y `view_bookings` (el profesional vinculado solo no alcanza) | Resuelven con `turnos_dominio` el cambio de horario que pidió el cliente: aprobar mueve el turno al horario propuesto (409 `turno_sin_quien_lo_atienda` si quien atiende ya no atiende), rechazar conserva el original (también si ya venció). Dejan `audit_log` (`booking_change_approved` / `booking_change_rejected`) y encolan, en la misma transacción, el aviso `cambio_horario_aprobado` / `cambio_horario_rechazado` al cliente por la regla única de canales; tras el COMMIT se sincroniza Calendar y se envía solo si la ficha tiene un único Telegram verificado (si no, `aviso: pendiente_de_envio`). Errores: 404 `turno_no_encontrado`, 409 `cambio_no_pendiente` (sin cambio o ya resuelto), 409 `cambio_vencido` (venció o el turno ya empezó; solo se puede rechazar), 409 `horario_ocupado` (el horario nuevo lo ocupó otro turno) y 409 `operacion_concurrente`. |
| `POST /turnos/{id}/cancelar` | `approve_bookings` y `view_bookings` | `pending` o `confirmed` a `cancelled` (nunca DELETE). |
| `POST /turnos/cancelar-por-email` `{email, confirmar, cantidad_esperada, motivo}` | `approve_bookings` y `view_bookings` | Cancela en bloque los turnos futuros (`pending` o `confirmed`) de la ficha del negocio con ese email. Sin `confirmar` solo cuenta (`cantidad`); para confirmar exige `motivo` y la `cantidad_esperada` de la vista previa (409 `cantidad_distinta` si cambió). Hasta 50 por pedido (`restantes` dice cuántos faltan); un turno que otra operación ya cerró se omite. Deja `booking_cancelled` por turno y `bookings_cancelled_in_bulk` con el motivo, y encola el aviso `turno_cancelado` como la cancelación individual, pero **un solo aviso por cliente** con todos los turnos que se le cancelaron en el pedido (no uno por turno). Un email sin ficha cuenta cero (200). Errores: 422 `email_invalido`, `motivo_requerido`, `motivo_invalido`, `confirmacion_requerida`. |
| `POST /turnos/{id}/enlace/anular` | `approve_bookings` y `view_bookings` | Revoca el enlace privado del turno: el que tenía el cliente responde como uno inexistente y el próximo mensaje lleva uno nuevo. No cambia el turno ni avisa. El detalle (`GET /turnos/{id}`) dice en `enlace_en_uso` si hay uno que todavía sirve. |
| `POST /turnos/{id}/mover` `{start_at}` | `approve_bookings` y `view_bookings` | Solo `confirmed`: actualiza el `time_range` del mismo turno, misma duración. De quien ya no atiende, 409 `turno_sin_quien_lo_atienda`. |
| `POST /turnos/{id}/completar` | `approve_bookings` y `view_bookings` | `confirmed` a `completed`. |
| `GET /packs?end_customer_id=`, `POST /packs` | `view_bookings` / `approve_bookings` | Lista y asignación (`origin='manual_grant'` siempre). |

- Estado inválido: 409 `estado_invalido` (la base lo fuerza igual con su trigger). Choque de horario (exclusion
  constraint): 409 `horario_ocupado`, traducido en `errores_db.py`. Pack sin sesiones, ajeno o vencido: 409
  `pack_no_disponible`; compra sin pagar: 422 por el trigger de la base.
- La sesión del pack la devuelve solo el trigger de la base al cancelar; acá no se toca `used_sessions` al cancelar.
- Dos etapas: una sola transacción (sesión viva, permiso, bloqueo del turno, cambio, `audit_log` y aviso encolado; COMMIT) y, después, Google Calendar (evento solo
  en `confirmed`: crea al aprobar/crear, actualiza al mover, borra al cancelar; el id se guarda en
  `google_calendar_event_id`) y el aviso al cliente por el bot (`notifications_log`, segundo plano con reintentos).
  Un fallo de Calendar no revierte nada ni da 500: queda `calendar_sync_failed` en `audit_log`. La respuesta trae
  `calendario` y `aviso` (`programado`, `cliente_anonimizado`, `sin_canal`, `canal_no_soportado`, `sin_integracion`).
- Un turno de un cliente anonimizado se devuelve con `sin_cliente_identificable: true` y no se le avisa.
- El alta y el movimiento del negocio no validan reglas de disponibilidad ni bloqueos (el negocio puede pisarlos); el
  único límite duro es el choque con otro turno del mismo profesional.

## Agenda del día y lista de espera (`rutas_agenda.py`, `rutas_lista_espera.py`)

Las reglas y el SQL están en `agenda.py` y `lista_espera.py`, sin FastAPI; el detalle de la agenda y de cuándo un hueco es ofrecible está en `ARCHITECTURE.md` §7.1.

| Método y ruta | Permiso (§2.4) | Resultado |
|---|---|---|
| `GET /agenda?dia=AAAA-MM-DD` | `view_bookings` | `{dia, zona_horaria, sin_horarios, apertura, cierre, profesionales: [{professional_id, professional_name, ventanas: [{start_at, end_at}], libres: [{start_at, end_at, ofrecible, personas_en_espera}]}]}`. `dia` entre 2000-01-01 y 2100-12-31. Los turnos en sí salen de `GET /turnos`. |
| `GET /lista-espera?dia=&limite=&offset=` | `view_bookings` | `{pedidos: [{id, end_customer_id, customer_name, customer_phone, service_id, service_name, professional_id, professional_name, dia, franja, created_at}], limite, offset}`: solo los activos, de ese día o de hoy en adelante; `limite` hasta 200 (100 por defecto). Cuenta para la alerta de lectura masiva. |
| `DELETE /lista-espera/{pedido_id}` | `approve_bookings` | 204 y el pedido queda `cancelado` (`waitlist_entry_cancelled`). 404 `pedido_no_encontrado` si no existe o es de otro negocio; 409 `pedido_cerrado` si ya se cumplió o se dio de baja. |

## Mensajes de WhatsApp a mano (`rutas_mensajes.py`)

Todas exigen `approve_bookings` **y** `view_bookings`; sin alguno de los dos, 403. El sistema no manda nada; un borrador no registra ningún envío (`ARCHITECTURE.md` §7.1). El texto saluda sin nombre si el de la ficha tiene forma de enlace o de dominio, una arroba, barras o dos puntos, o si el campo trae un teléfono (seis o más cifras en total), o si su primera palabra, sin los signos de los bordes, es un rótulo de teléfono o lleva algo más que letras, apóstrofos, guiones o puntos.

| Método y ruta | Cuerpo | Resultado |
|---|---|---|
| `POST /mensajes/borradores/recordatorio` | `{booking_id}` | `{tipo, end_customer_id, customer_name, customer_phone, texto, enlace, whatsapp_url, booking_id, aviso_hueco_id, start_at}` con el enlace privado del turno. Solo turnos `confirmed` sin empezar (409 `turno_no_vigente`), con quien lo atienda (409 `turno_sin_quien_lo_atienda`) y sin un cambio de horario vigente (409 `turno_con_cambio_pendiente`). |
| `POST /mensajes/borradores/cambio` | `{booking_id}` | Igual, para turnos `pending` o `confirmed` sin empezar. |
| `POST /mensajes/borradores/recuperacion` | `{end_customer_id}` | Igual, con la página de reservas del negocio (sin token). |
| `POST /mensajes/borradores/hueco` | `{professional_id, start_at, end_at}` | `{borradores: [...], sin_telefono: [{end_customer_id, customer_name}], restantes}`: un aviso de hueco por persona compatible, de a 100 por pedido (primero quienes todavía no lo recibieron; `restantes` es cuántas de esas quedaron fuera). 409 `hueco_ocupado`, `hueco_no_ofrecible` o `sin_personas_en_espera`; 422 `rango_invalido`, y 422 `parametros_invalidos` con fechas fuera de los años 2000 a 2100. |
| `POST /mensajes/envios` | `{tipo, booking_id \| aviso_hueco_id \| end_customer_id}` e `Idempotency-Key` | 201 `{id, tipo, end_customer_id, booking_id, aviso_hueco_id, confirmado_at}`. Sin la cabecera, 422 `clave_idempotencia_requerida`; referencia que no es la del tipo, 422 `referencia_invalida`. |

Una ficha anonimizada o sin teléfono válido es 409 (`ficha_anonimizada`, `sin_telefono`); lo de otro negocio, 404. Los enlaces se arman con `WEB_ORIGIN` (por defecto `https://agendemos.ar`). Tope por negocio y hora: 300 borradores y 300 envíos (429 `demasiados_mensajes`). Un hueco toma el cupo de todos los enlaces de la tanda antes de emitir el primero: si no alcanza, no emite ninguno ni gasta cupo.

## Altas idempotentes (`idempotencia.py`)

`POST /packs`, `/turnos`, `/servicios`, `/profesionales`, `/clientes` y `/staff/invitaciones` aceptan la cabecera
`Idempotency-Key` (un UUID por intento; el CORS la permite). Un doble clic o un reintento con la misma clave y el mismo
pedido devuelve la misma respuesta (con `Idempotent-Replayed: true`) y no repite el alta; la misma clave con otro pedido
u otra operación es 409 `clave_reutilizada`, con una clave que no es un UUID 422 `clave_idempotencia_invalida`, y mientras
el primer pedido sigue en curso 409 `pedido_en_curso` (reintentable). Sin la cabecera todo funciona como antes. La clave es de
cada persona del negocio (`tenant_id`, `auth_user_id`, `clave`) y vive 24 horas en `claves_idempotencia_panel`.

- Packs, turnos, servicios, profesionales y clientes toman la clave y guardan la respuesta en la MISMA transacción del
  alta: nacen juntos o no nace nada, y dos pedidos simultáneos con la misma clave dan un solo alta (el segundo espera en
  la base). Un alta que falla deshace también la clave. El turno manual tiene una etapa posterior al COMMIT (Calendar y
  aviso): con el turno ya creado guarda una respuesta PROVISIONAL (estado 202, sin Calendar ni aviso) y al terminar la
  reemplaza por la completa (201). La provisional nunca se devuelve como repetición: mientras es reciente el segundo pedido
  recibe 409 `pedido_en_curso` (reintentable) y nunca se crea un segundo turno; ya terminado, la repetición devuelve la
  respuesta completa de la primera vez. Si el proceso murió después del COMMIT, pasados 120 s la repetición reconstruye la
  respuesta real desde el turno ya creado (el evento de Calendar que conste en la base, `calendario` `creado`, o
  `sin_conexion` si el profesional no tiene Calendar conectado; el alta manual nunca avisa), la guarda como completa y la
  devuelve; si en la base no consta qué pasó con Calendar sigue siendo 409 `pedido_en_curso`.
- La respuesta guardada lleva datos de la persona atendida (nombre, teléfono, email). Anonimizar una ficha (por el
  panel, la web, el bot o la reaplicación de borrados) borra las claves que la mencionan, con un disparador de la base.
  La poda global del job de vencimiento (`podar_datos_web_vencidos`) borra las vencidas de todos los negocios. La huella
  del pedido es un HMAC-SHA256 con `DASHBOARD_CLAVE_HMAC`.
- La lógica (reglas, SQL, errores propios `ClaveReutilizada` y `PedidoEnCurso`) vive en `idempotencia.py`, sin FastAPI;
  `idempotencia_http.py` es el adaptador (cabecera, respuesta repetida y traducción de los errores).
- La invitación espera a la Auth Admin API, así que no cabe en una transacción: toma la clave en una transacción corta
  (después de verificar al owner), la libera si la invitación falla y guarda la respuesta al terminar. Un pedido que quedó en
  curso y no terminó se retoma pasados 120 segundos.

## Google Calendar por profesional (`rutas_calendar.py`)

Cada profesional conecta su propio calendario (OAuth2, sync unidireccional, ARCHITECTURE.md §7.1); lo hace el negocio
desde el dashboard, no Franco (§2.11.5).

| Método y ruta | Resultado |
|---|---|
| `POST /profesionales/{id}/calendar/conexion` | `{url}` de Google con un `state` firmado (HMAC, 10 minutos) que ata tenant y profesional. |
| `GET /calendar/callback?code&state` | Sin efecto: no lee `code` ni `state`, no toca la base ni llama a Google; solo redirige (303) a `DASHBOARD_ORIGIN/profesionales`. La conexión se completa por el `POST`. |
| `POST /calendar/callback` `{code, state}` | Vuelta de Google: valida el `state`, canjea el código, guarda y responde JSON (`{resultado, profesional_id}`) o el error 4xx/5xx del resultado. |
| `GET /profesionales/{id}/calendar` | `{conectado, conectado_desde, google_configurado, puede_conectar, retiro}`; nunca credenciales. `retiro` es el último retiro automático (`estado`: `pendiente`, `completo`, `vencido` o `sin_revocar`, este último cuando no se pudo revocar el permiso; `eventos_sin_borrar`, `desde`, `cerrado`) o `null`. |
| `DELETE /profesionales/{id}/calendar` | Desconecta y borra el secret de Vault, y deja la revocación del token en la cola del enviador; idempotente (`habia_conexion`). |

- **Permiso:** el profesional vinculado (`professionals.tenant_user_id` = usuario de la sesión) ve y desconecta SU
  calendario sin permisos extra; para conectarlo necesita `view_bookings` (403 `permiso_denegado` al iniciar y `sin_permiso` en el callback; el owner
  lo tiene siempre).
  Perder ese permiso, o dejar de ser owner, retira las conexiones que la cuenta ya no podría hacer; reemplazar una conexión
  por otra cuenta de Google retira la anterior. Para el de otro profesional del tenant, **conectarlo o reemplazar su conexión** (iniciar y callback) exige
  owner vivo (403 `sin_permiso_calendar` al iniciar, `sin_permiso` en el callback); **ver el estado y desconectarlo**
  exigen `manage_staff`. `puede_conectar` le dice al panel si la sesión puede conectarlo.
  Profesional de otro tenant o inexistente: 404.
- **Resultados del callback:** `ok`, `cancelado` (el usuario negó el acceso o no vino `code`), `state_invalido` (firma,
  vencimiento, state ya usado, sin marca de PKCE, o tenant o usuario distinto al de la sesión), `sin_permiso`, `profesional_invalido` (inexistente o inactivo),
  `google_rechazo` (incluye una `redirect_uri` o un `code_verifier` que Google no acepta), `google_no_disponible`,
  `no_guardado` (la base falló al guardar). Ante cualquiera distinto de `ok` no se guarda nada; con `state_invalido`,
  `sin_permiso` o `profesional_invalido` ni siquiera se llama a Google.
- **PKCE y cliente por entorno:** la URL lleva `code_challenge` (`S256`) y el canje envía el `code_verifier`, derivado en
  el servidor del nonce del `state` (nunca llega al navegador ni se guarda). La `redirect_uri` es la de la
  configuración, exacta y sin comodines. Variables nuevas (se cargan junto con las de Google):
  `CALENDAR_OAUTH_ENTORNO` (`desarrollo` o `produccion`) y `GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION` (client ids de
  producción separados por comas). En `produccion` el `GOOGLE_OAUTH_CLIENT_ID` tiene que estar en esa lista; en
  `desarrollo` no puede estar. Si no se cumple, la app no arranca y el error nombra la variable.
- **Guardado y auditoría:** solo el `refresh_token`, vía `store_professional_integration` para conectar y
  `desconectar_calendar_en_cola` para desconectar (sin escritura directa a `tenant_integrations`); esas funciones ya
  dejan `connect_google_calendar` / `disconnect_google_calendar` en `audit_log`, por eso la ruta no audita de nuevo.
- **Sin configurar Google** (`GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_OAUTH_REDIRECT_URI`,
  `CALENDAR_OAUTH_STATE_SECRET`, `CALENDAR_OAUTH_ENTORNO`, `GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION`): iniciar y el callback responden 503 `calendar_no_configurado`; el estado informa
  `google_configurado: false` y desconectar sigue funcionando. La configuración se valida **al arrancar**: sin ninguna
  variable la app arranca en ese estado; con alguna pero no todas (o con la clave del `state` de menos de 16
  caracteres) no arranca y el error nombra la variable. El entorno no se vuelve a leer por request.
- **Cliente HTTP y tokens de Calendar:** un solo `httpx.AsyncClient` por app (abierto y cerrado en el lifespan) y una
  caché de tokens de acceso por proceso, ambos dentro de `ProveedorCalendario` (`app.state.calendario`, la fábrica que
  reciben los routers). Solo el servicio liviano se arma por operación, con la conexión de la transacción. El cliente
  HTTP sale por `TransporteSeguro` con los hosts de Google: otro host, una IP privada (también si el DNS de un host
  permitido resuelve a una) fallan sin enviar el pedido y Calendar lo trata como una falla de red
  (`ErrorRedCalendar`), nunca como un 500; una redirección nunca se sigue (el 3xx llega como una respuesta más).
- **Cookie en el callback:** el `GET /calendar/callback` no exige sesión ni lee la cookie: solo redirige al dashboard,
  así que la navegación desde google.com no depende de `SameSite`. La conexión la completa el `POST /calendar/callback`,
  que sí exige la cookie de sesión (y el `Origin` del dashboard): lo hace la página del dashboard a la que apunta
  `GOOGLE_OAUTH_REDIRECT_URI`, del mismo sitio, por lo que `COOKIE_SAMESITE=strict` la manda.
- El canje del código con Google ocurre dentro de la transacción de la request (timeout de 10 s del cliente HTTP).
- **Revocación en Google:** al desconectar un calendario, o al borrar un profesional que lo tenía conectado, la
  transacción borra la integración y anota en `calendar_retiros` un retiro **sin eventos**
  (`desconectar_calendar_en_cola`, con un lock por profesional: dos pedidos simultáneos anotan uno solo). El panel no
  habla con Google: el enviador toma el retiro en su próxima vuelta, revoca el token en
  `https://oauth2.googleapis.com/revoke` y borra el secret de Vault. Si el borrado falla y se deshace, no queda nada
  anotado; si el proceso se reinicia después de confirmar, la revocación ya está en la cola. Desconectar no borra
  eventos de Google, y ese retiro no aparece en `retiro` del estado. Los scopes pedidos son `calendar.events` y
  `openid` (para saber qué cuenta de Google dio el permiso).
- **Cuándo no se revoca:** la conexión es por negocio, pero revocar en Google anula el permiso entero de esa cuenta de
  Google (también el token que use otro negocio). El enviador lo comprueba al ejecutar el retiro, no al anotarlo, y
  **no revoca** mientras la cuenta que hizo la conexión o la vinculada al profesional tengan algún calendario conectado,
  mientras otra conexión (o un retiro con eventos por borrar) de cualquier negocio use la misma cuenta de Google, o si
  el mismo perfil volvió a conectar esa cuenta (o alguna de las dos cuentas de Google no se conoce). En esos casos solo
  se borra el secret. Eso no se informa: la respuesta y la auditoría de la desconexión son las mismas se revoque o no.
  No alcanza a las conexiones sin cuenta de Google guardada (`ARCHITECTURE.md` §7.1).
- **Retiro automático:** al dar de baja una cuenta o un perfil, y al cambiar o quitar la cuenta de un perfil, la base
  retira la conexión y el enviador borra los eventos futuros y revoca (`ARCHITECTURE.md` §7.1).

### Operación: revocación que falló

Si Google no responde bien (red caída, 5xx u otro error distinto de 400), la desconexión local ya está hecha y el
enviador **reintenta** con espera creciente hasta 10 intentos o 24 horas. Un 400 no se reintenta: el enviador lo toma
como un permiso ya revocado y cierra el retiro. Si se agotan, el retiro queda `sin_revocar`, se borra el secret, se reporta a
Sentry y queda en `audit_log`; el permiso puede seguir vivo del lado de Google hasta que se quite a mano.

- **Encontrar las fallas** (nunca incluyen el token):

  ```sql
  select created_at, tenant_id, entity_id as profesional_id, metadata->>'motivo' as motivo
  from public.audit_log
  where action = 'google_calendar_revocation_failed'
  order by created_at desc;
  ```

- **Revocar a mano:** la persona dueña de la cuenta de Google entra a <https://myaccount.google.com/permissions>
  (Seguridad > Conexiones de terceros), elige la app del turnero y toca "Quitar acceso". Es la vía normal: el
  profesional puede quitar el acceso desde su propia cuenta cuando quiera. Quitar el acceso corta todas las conexiones
  hechas con esa cuenta de Google, también las de otros negocios.
- **Si nadie lo hace:** Google vence solo los refresh tokens que no se usan durante 6 meses. Como la integración ya
  está borrada, nada en el sistema vuelve a usar ese token.

## Cómo viajan los tokens hacia el navegador

- Solo en cookies `HttpOnly`, `Secure`, `SameSite=Strict` (configurable a `Lax`; `None` no se admite). Nunca en el
  body de una respuesta ni en `localStorage`: un XSS en el frontend no puede leerlos.
- Los nombres llevan el prefijo `__Host-` (el navegador exige `Secure`, `Path=/` y ningún `Domain`: ningún subdominio
  hermano puede plantarlas); solo con `COOKIE_SECURE=false` (desarrollo sobre http) van sin prefijo.
- `__Host-dash_acceso` (access token, `Path=/`, vida = `expires_in`) y `__Host-dash_refresco` (refresh token, `Path=/`, vida
  `COOKIE_REFRESH_MAX_AGE`, 7 días por defecto) y `__Host-dash_actividad` (cuándo empezó la sesión y cuándo se usó por última
  vez). La sesión vence a las 12 horas sin uso o a los 7 días desde el ingreso (`POLITICA_SESION` en `config.py`); una
  sesión vencida recibe 401 `no_autenticado`.  Sin la cookie de actividad la sesión no vale.
- Para que la cookie funcione, frontend y backend deben ser el mismo sitio (mismo dominio registrable, por ejemplo
  `panel.ejemplo.com` y `api.ejemplo.com`, algo que Cloudflare permite). Con dominios distintos `SameSite=Strict`
  haría que el navegador no la mande.
- El middleware convierte `__Host-dash_acceso` en `Authorization: Bearer ...` antes de llegar a `platform_auth`, que sigue
  siendo la única puerta de verificación. Un `Authorization` explícito gana sobre la cookie.
- CSRF: además de `SameSite`, todo método que escribe (POST/PUT/PATCH/DELETE) sin `Authorization` explícito debe
  traer `Origin` igual a `DASHBOARD_ORIGIN`; si no, 403 `origen_no_permitido`.
- CORS: un único origen (`DASHBOARD_ORIGIN`), con credenciales; sin comodines.
- Rate limiting y Turnstile del login se aplican en Cloudflare (§3.7); este servicio solo traduce el 429 de Supabase.

## Eventos de seguridad

Cada hecho de seguridad deja un log JSON con el formato fijo de `turnos_observabilidad` (`evento`, `actor_id`,
`tenant_id`, `recurso`, `resultado`, `request_id`, `huella_ip`, `motivo`), sin email, teléfono, IP ni nombres. El
`actor_id` es el seudónimo del id de usuario de Supabase Auth (HMAC con `DASHBOARD_CLAVE_HMAC`; en Render es
obligatoria). Emite: `login_ok`, `login_fallido` y `mfa_fallido` (las rutas `/auth/*`), `acceso_denegado` (401, 403, el
403 de `MiddlewareOrigenVerificado` y el de `MiddlewareSesionCookie` por un `Origin` ausente o ajeno, con recurso `origen` y un motivo estable, y el
404 de un recurso de otro negocio, que responde igual que uno inexistente; una sesión vencida no lo emite: es el vencimiento normal), `cambio_permisos` y `baja_staff`
(permisos, owner, invitación, desactivación y reactivación del equipo, recién cuando la transacción se confirmó),
`cambio_credenciales` (el cambio de la propia contraseña y cada rechazo),
`borrado_datos` (anonimizar un cliente) y `fallo_integracion` (Supabase Auth, Auth Admin API, Turnstile, Google
Calendar, almacenamiento y base). Las respuestas HTTP no cambian. Ver `dashboard_backend/eventos.py`.

## Pasar turnos a otra persona

`GET /profesionales` suma en cada fila `turnos_sin_resolver` (turnos futuros de quien ya no atiende; `null` si atiende o sin `view_bookings` y `approve_bookings`) y `GET /hoy` la tarea `sin_atencion` `{cantidad, profesionales[{id, name}], primero_at}`, primera y fuera del máximo de tres, con esos mismos permisos.

`GET /profesionales/{id}/turnos-futuros` y `POST /profesionales/{id}/turnos-futuros/pasar` (`reasignacion.py`, ARCHITECTURE.md §7.1). `POST /staff/{id}/desactivar` admite `{"deja_de_atender": true}`. El evento del calendario anterior queda anotado para borrarse en la transacción del traspaso, y un turno se pasa a lo sumo 5 veces por día (`tope_diario_de_traspasos`).

## Tests

`pytest apps/dashboard-backend` (sin instalar nada ni exportar `PYTHONPATH`). Supabase Auth va simulado (tokens y
claves se generan en cada corrida); `test_integracion.py`, `test_staff_integracion.py`, `test_avisos_integracion.py` y `test_calendar_integracion.py` y `test_catalogo_integracion.py` (dos tenants, aislamiento por recurso) corren con `DATABASE_URL` contra Postgres real como
`dashboard_service` y se salta solo si no está definida.
