# admin-backend

FastAPI (Render, deploy y credenciales separados del dashboard-backend; ARCHITECTURE.md §2.11, §5.3). Único punto por
el que el `admin-frontend` llega a los datos y a Supabase Auth: el navegador nunca habla con Supabase (§3.1.5).

Arranque: `uvicorn admin_backend.main:crear_app_desde_entorno --factory` (variables en `.env.example`; si falta
alguna o es insegura, el proceso no arranca).

## Piezas

- `config.py`: configuración por entorno. Pool como rol `platform_admin` (`ADMIN_DATABASE_URL`) y un segundo pool como `platform_admin_readonly`
  (`ADMIN_READONLY_DATABASE_URL`, obligatoria) solo para la impersonación. La `service_role` no
  está en `Config`: solo la lee `platform_auth.SupabaseAuthAdmin` (Auth Admin API, invitaciones) en `main.py`.
- `apps/shared/turnos_supabase_proxy`: cliente de la REST de Supabase Auth (login, MFA TOTP, logout), **compartido** con el
  dashboard-backend (los dos backends lo importan directamente). Va con la anon
  key; los errores se traducen a mensajes genéricos.
- Cookies `__Host-adm_acceso`/`__Host-adm_refresco` (`HttpOnly`, `Secure`, `SameSite=Strict`) y middleware de origen/cookie:
  los da el paquete compartido `turnos_sesion` (`Config.cookies_sesion`), mismo mecanismo que el dashboard (ver su
  README). Los tokens nunca van en el body.
- `dependencias.py`: el **gate**. `deps.sesion` = `platform_auth.dependencia_admin`: JWT válido + claim
  `is_platform_admin` + `aal2` + confirmación en vivo contra `platform_admins` (403 si falla cualquiera; quitar a un
  admin corta su sesión ya). `deps.sesion_enrollment` acepta `aal1` solo para enrolar el segundo factor (§3.6). El
  claim solo habilita: el acceso a los datos lo da el rol Postgres. Los routers de módulo usan las dependencias
  `sesion_admin`, `pool_admin`, `pool_readonly` y `cliente_auth_admin_de`, que resuelven en cada request lo que
  `crear_app` dejó en `app.state`.
- `rutas_auth.py`: parámetros de `/auth/*` (`servicios_auth`: quién tiene acceso, límites, auditoría con `auth_login_failed`); los endpoints los define `turnos_sesion.rutas_auth`. `rutas_panel.py`, `rutas_visores.py` y `rutas_impersonacion.py` son routers de módulo; `rutas_panel.py`: tenants, settings y facturación. `rutas_visores.py`: audit_log,
  notificaciones con problemas e integraciones. `rutas_impersonacion.py`: impersonación de solo lectura. `errores.py`: errores de dominio a
  404/409/422. `GET /health`: 200 solo si `select 1` responde (503 sin detalles, timeout 3 s). El cuerpo trae `estado` y `commit` (el SHA que corre, de `RENDER_GIT_COMMIT`; `desconocido` si falta) y nada más.

## Endpoints

Todo el panel exige platform admin con `aal2`. `actor_id` del audit = `user_id` del JWT verificado.

| Método y ruta | Resultado |
|---|---|
| `POST /auth/login` | Cookies + `{"siguiente_paso": "verificar_mfa" (con `factor_id`) \| "enrolar_mfa" \| "listo"}`. 403 `sin_acceso_admin` si la cuenta no es admin (sin cookies). |
| `POST /auth/mfa/enrolar`, `POST /auth/mfa/verificar` | Enrollment TOTP (acepta `aal1` solo si no hay un factor verificado: si no, 403 `mfa_ya_configurada`; con `aal2` exige un código TOTP reciente, 403 `reautenticacion_requerida`, y avisa por email) y sesión `aal2`. |
| `POST /auth/refrescar`, `POST /auth/logout`, `GET /auth/sesion` | Renovar, cerrar, quién soy. `GET /auth/sesion` devuelve `user_id`, `aal` y `factor_mfa_id` (el factor TOTP verificado, o `null`), que consulta a Supabase Auth con el token de la sesión: 401 `no_autenticado` si venció, 429 `demasiados_intentos` si Supabase limita y 502 `auth_no_disponible` si no responde o contesta algo ilegible. |
| `POST /cuenta/contrasena` | Cambia la contraseña de quien tiene la sesión: body `{contrasena_actual, contrasena_nueva}` -> 200 `{otras_sesiones_cerradas: true}`. Pide `aal2`, un TOTP reciente (403 `reautenticacion_requerida`) y la contraseña actual (400 `contrasena_actual_incorrecta`), con tope de intentos fallidos por cuenta (`LOGIN_LIMITE_EMAIL`) y por IP (`LOGIN_LIMITE_IP`): 429 `demasiados_intentos`. La nueva tiene que cumplir la política (422 `contrasena_debil`) y ser distinta (422 `contrasena_igual_a_la_actual`). Cierra las demás sesiones, deja `auth_password_changed` en `audit_log` y avisa por email. 502 `sesiones_no_cerradas`: la contraseña cambió pero no se pudieron cerrar las demás sesiones. |
| `GET /tenants?status=`, `GET /tenants/{id}` | Lista y ficha: `id, name, slug, plan, status, deactivated_at, paid_until, created_at, invitacion_pendiente` más `owner_nombre` (string o `null`) y `owner_email` (string o `null`) del primer owner del tenant, leídos con `public.get_tenant_staff_identity` como `platform_admin`. Con cuenta vinculada, `owner_email` es el de la cuenta y `owner_nombre` es el `display_name` de la persona en ese negocio y, si falta, el nombre de la cuenta; con invitación pendiente, `owner_email` y `owner_nombre` son los guardados con la invitación. |
| `POST /tenants` | Alta (`name`, `slug`, `settings?`, `owner_email`, `owner_nombre`) -> 201 `{tenant_id, estado_invitacion: ok \| invite_pendiente, cuenta_existente}` (no repite nombre ni email). La cuenta de `owner_email` queda vinculada como owner ya aceptada, con `owner_nombre` como su nombre en este negocio. Sin cuenta, o con una que nunca confirmó su email, sale la invitación de Supabase y `cuenta_existente` es false. Con una cuenta ya confirmada (aunque sea de otro negocio) no hay invitación: `cuenta_existente` es true y sale el email de que se le sumó un negocio (de mejor esfuerzo). Si el pedido a la Auth Admin API falla, también con una cuenta confirmada, `estado_invitacion` es `invite_pendiente` y no se vincula ninguna cuenta. `owner_nombre` es obligatorio (1 a 120 caracteres) y viaja a la Auth Admin API como user metadata `full_name`: si falta o es inválido, 422 `{detail: {codigo: "datos_invalidos", mensaje: "owner_nombre ..."}}` sin repetir el valor y sin crear nada. El slug lleva de 3 a 40 caracteres (minúsculas, números y guiones): 422 `slug_invalido` o 422 `slug_reservado` (un salto de línea final, espacios o mayúsculas son inválidos). 409 si el slug existe. |
| `POST /tenants/{id}/suspender`, `levantar-suspension`, `dar-de-baja`, `reactivar` | 204. Transición inválida -> 409 `transicion_invalida`; no existe -> 404. `dar-de-baja` y `reactivar` son acciones críticas: piden un TOTP reciente (ver abajo). |
| `POST /tenants/{id}/reenviar-invitacion` | Body opcional `{owner_email?, owner_nombre?}` (`owner_email` corrige el guardado). Si el invite falla, el nombre queda guardado con el email (`pending_invite_name`): el reenvío lo reusa sin que haya que volver a enviarlo, y un `owner_nombre` nuevo lo reemplaza. Nombre inválido -> 422 `datos_invalidos`. 409 si no hay invitación pendiente (o si ese email ya es parte del equipo de este negocio). Trata la cuenta del email igual que el alta: invitación de Supabase si no existe o nunca confirmó, y aviso (`cuenta_existente`) si ya confirmó. |
| `POST /tenants/{id}/slug` | Cambia el slug del negocio con `cambiar_slug_tenant`: body `{slug}` -> 200 `{tenant_id, slug_anterior, slug_nuevo}`. El slug viejo sigue redirigiendo 180 días y la base deja `audit_log` (`tenant_slug_change`) con el `user_id` del JWT. Errores `{detail: {codigo, mensaje}}`: 422 `slug_invalido` (minúsculas, números y guiones, 3 a 40 caracteres, o no es texto), 422 `slug_reservado`, 409 `slug_en_uso` (otro negocio, o enlace anterior aún vigente de otro negocio), 409 `slug_sin_cambio` (ya es el vigente), 404 `tenant_no_encontrado`, 409 `purga_en_curso` / `transicion_invalida` (tenant en purga o purgado), 409 `cambio_slug_concurrente` (dos cambios se pisaron: reintentar). Un `UPDATE` directo del slug no existe: solo cambia por esta ruta. Acción crítica: pide un TOTP reciente (ver abajo). |
| `GET /tenants/{id}/owners` | Los owners del negocio (puede haber varios), del más antiguo al más nuevo: `[{usuario_id, nombre, email, tiene_cuenta}]`. El `usuario_id` es el que acepta el reset de TOTP; `tiene_cuenta` es false con la invitación pendiente. 404 `tenant_no_encontrado`. |
| `POST /tenants/{id}/owner/reset-totp` | Borra el factor TOTP del owner del negocio y cierra todas sus sesiones (solo las suyas): body `{motivo, usuario_id?}` (`motivo` obligatorio, 1 a 500 caracteres; `usuario_id` es el `tenant_users.id` del owner y, si viene, debe ser ese owner) -> 200 `{tenant_id, usuario_id, factores_eliminados, sesiones_cerradas, otros_negocios}` (el factor y las sesiones son de la cuenta: el reset vale en todos sus negocios; `otros_negocios` cuenta las otras pertenencias aceptadas de negocios no purgados, también las desactivadas, y cada uno de esos negocios recibe una fila `account_totp_reset` en `audit_log`, sin motivo ni datos de los demás) (0 si ya no tenía: repetirlo es inocuo; 502 `sesiones_no_cerradas` si falla el primer cierre y entonces no se toca el factor, o 502 `sesiones_no_cerradas_tras_borrar` si falla el cierre final con el factor ya borrado: reintentar lo completa). Exige `aal2` del admin; en su próximo login el owner vuelve a enrolar. Borra por la Auth Admin API y deja en `audit_log` `owner_totp_reset_requested` (antes de borrar), y después `owner_totp_reset` o `owner_totp_reset_failed`, con el actor del JWT, el negocio, el usuario y el motivo, nunca ids de factor. Errores: 422 `motivo_invalido`, 404 `tenant_no_encontrado`, 409 `usuario_no_es_owner` (no es el owner, o es de otro negocio), 409 `owner_sin_cuenta` (invitación pendiente), 502 `auth_no_disponible` (la Auth Admin API falló: reintentar). Procedimiento de uso: `docs/reset-totp-owner.md`. |
| `GET/PUT /tenants/{id}/facturacion` | `paid_until` y `billing_notes`; solo se modifica lo que viene en el body (`null` borra). |
| `GET /settings`, `PUT /settings/{clave}` | `platform_settings`; body `{"valor": ...}`; clave desconocida o valor inválido -> 422. |

| `GET /tenants/{id}/audit-log?action=&actor_type=&desde=&hasta=&limit=&offset=` | Visor de `audit_log` del tenant (incluye las acciones de `platform_admin`, que el tenant no ve). 404 si no existe. |
| `GET /notificaciones/problemas?limit=&canal=` | `{notificaciones, limpiezas_calendar}`: notificaciones `failed` o `pending` hace más de 1 h (todos los tenants; cada fila trae su `channel`: `telegram`, `whatsapp` o `email`) y filas `calendar_scrub_failed`. `canal` filtra solo las notificaciones; un valor que no sea uno de esos tres es 422 `datos_invalidos` sin tocar la base. |
| `GET /integraciones/calendar-sin-uso?dias=&limit=` | Lista, de todos los negocios, las integraciones de Google Calendar sin uso hace **más** de `dias` días (90 por defecto; entero de 1 a 3650; un uso de exactamente 90 días todavía no cuenta), las más viejas primero. Cada fila: `{integration_id, tenant_id, professional_id, ultimo_uso, dias_sin_uso}`; nunca trae la credencial ni la configuración. Solo lectura. `dias` o `limit` no numérico o fuera de rango es 422 `datos_invalidos`. No lista las filas sin credencial (baja del profesional o purga del negocio). Una base caída, una conexión cortada, recursos agotados (demasiadas conexiones, disco) o el servidor apagándose o cancelando la consulta (SQLSTATE 08, 53 y 57) responden 503 `base_no_disponible` en todo el admin-backend; un permiso denegado o una escritura rechazada siguen siendo 500. El uso lo registra la base al leer la credencial (`tenant_integrations.last_used_at`, como mucho una vez por día); las integraciones existentes cuentan desde la fecha de la migración que lo introdujo. Un permiso sin uso se revisa con el negocio: el profesional puede desconectar su calendario desde el dashboard, que revoca el token en Google, o quitar el acceso desde su cuenta de Google (ver «Operación: revocación que falló» en el README del dashboard-backend). |
| `PUT /tenants/{id}/integraciones/{tipo}` | Carga la credencial del tenant (solo `telegram_bot`): body `{config?, secret}` -> `{integration_id, tenant_id, integration_type, webhook_key}`. El `secret` nunca vuelve ni se loguea ni se repite en errores 422. Otro tipo -> 422. Acción crítica: pide un TOTP reciente (ver abajo). |
| `POST /tenants/{id}/impersonar/{bookings, bookings/{booking_id}, clientes, servicios, profesionales, packs}?motivo=` | Impersonación **de solo lectura** de los datos, por POST porque cada vista escribe `audit_log` y un GET no cambia estado (un GET responde 405; con cookie, el POST exige el `Origin` del admin) (filtros y paginación como en el dashboard; `bookings` exige `desde` y `hasta`). `motivo` es obligatorio (1 a 500 caracteres, sin datos personales): sin él, 422 `motivo_invalido`. |

Impersonación (§2.11.4): reusa `apps/shared/turnos_queries` con el `tenant_id` de la ruta de forma explícita y un
**pool propio** del rol `platform_admin_readonly` (`ADMIN_READONLY_DATABASE_URL`), dentro de `readonly_tx` (`BEGIN READ
ONLY`, con `app.current_tenant_id` fijado al tenant de la ruta): cualquier escritura la rechaza la base. Antes de leer, cada vista escribe una fila de `audit_log`
(`actor_type='platform_admin'`, `action='impersonate_view'`, metadata `{vista, motivo[, booking_id]}`) con el pool de
`platform_admin`; la policy restrictiva de `audit_log` la esconde al `dashboard_service`. Solo hay rutas GET.

Acciones críticas (`dar-de-baja`, `reactivar`, `reenviar-invitacion`, `owner/reset-totp`, `limpiezas-calendar/descartar`, `POST /tenants/{id}/slug`, `PUT /tenants/{id}/integraciones/telegram_bot` y `PUT /settings/{clave}`): además de `aal2` exigen un código TOTP verificado dentro de `REAUTENTICACION_TOTP_SEG` (`turnos_sesion/reautenticacion.py`); si no, 403 `reautenticacion_requerida` y no se ejecuta nada. El cliente verifica otro código en `POST /auth/mfa/verificar` y repite la acción.

Errores: `{"detail": {"codigo": ..., "mensaje": ...}}`. Un cuerpo o parámetro que no cumple el modelo responde 422 `parametros_invalidos` con un mensaje fijo, sin `loc`, `type`, `msg` ni lo recibido; el contrato OpenAPI no declara `HTTPValidationError` (el 422 usa `ErrorOut`). Los `settings` inválidos del alta no pasan por ahí: son 422 con el código del setting (`settings_invalidos` si no tiene uno propio) y un mensaje que nombra la clave, nunca el valor. El email del owner nunca se devuelve ni se loguea.

## Protección del login

`/auth/login` aplica, en este orden: límite por IP, Turnstile y límite por email. `/auth/refrescar` y
`/auth/mfa/verificar` aplican el límite por IP (se cuenta antes de validar la sesión). Al superar un límite responde
429 `demasiados_intentos` con `Retry-After`. Con Turnstile activo, un `turnstile_token` ausente o inválido da 400
`turnstile_invalido` y un fallo de Cloudflare (red/5xx) da 503 `turnstile_no_disponible` (falla cerrado); en ambos casos
no se llama a Supabase Auth. Los contadores viven en memoria del proceso (cada instancia cuenta por separado). Nunca se
loguea email, IP ni token. Variables (validadas al arrancar; ver `admin_backend/config.py`):

| Variable | Defecto | Efecto |
|---|---|---|
| `LOGIN_LIMITE_IP` | 20 | intentos por IP en la ventana; también el tope por IP de intentos fallidos con la contraseña actual en `/cuenta/contrasena`, con contador propio |
| `LOGIN_LIMITE_EMAIL` | 5 | intentos fallidos por email en la ventana en el login; también el tope por cuenta en `/cuenta/contrasena`, con contador propio |
| `LOGIN_LIMITE_REFRESCO` | 60 | intentos por IP en la ventana en `/auth/refrescar`, con contador propio |
| `LOGIN_VENTANA_SEG` | 900 | ventana en segundos |
| `REAUTENTICACION_TOTP_SEG` | 300 | antigüedad máxima del último código TOTP para las acciones críticas (de 30 a 1800; fuera de rango el servicio no arranca) |
| `LOGIN_IP_HEADER` | vacío | `CF-Connecting-IP` o `X-Forwarded-For`; vacío = IP del socket (el header se ignora) |
| `LOGIN_PROXIES_CONFIABLES` | 1 | con `X-Forwarded-For`, proxies propios delante del servicio |
| `ORIGEN_CABECERA_NOMBRE`, `ORIGEN_CABECERA_SECRETO` | sin valor: no arranca | Cabecera secreta que agrega Cloudflare a cada pedido al origen; sin ella (o con otro valor, o repetida) el servicio responde 403. `GET /health` queda exento. Con la verificación activa, `CF-Connecting-IP` solo se confía en pedidos que la traen. Ver `docs/deploy.md`, "Origen exclusivo de Cloudflare" |
| `ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO` | no definida | `1` desactiva la verificación anterior en desarrollo; se rechaza en producción (`RENDER` definido o `CALENDAR_OAUTH_ENTORNO=produccion`) |
| `RESEND_API_KEY` | sin valor: en producción no arranca | **Obligatoria en producción**: con ella se mandan los avisos por email de alta y baja de un factor y de cambio de contraseña. Fuera de producción puede faltar junto con `EMAIL_REMITENTE` |
| `EMAIL_REMITENTE` | sin valor: en producción no arranca | **Obligatoria en producción**: remitente de esos avisos (`Nombre <correo@dominio>`) |
| `TURNSTILE_SECRET_KEY` | sin valor: en producción no arranca | **Obligatoria en producción** (`RENDER` definido): sin ella el servicio no arranca. En producción el login exige un `turnstile_token` válido generado en el dominio de `ADMIN_ORIGIN` y con la action `login`. Solo en desarrollo, vacía = captcha apagado; ahí tampoco se comparan hostname ni action |

## Tope de pedidos

Toda ruta que exige sesión, también `/auth/mfa/*`, admite hasta `ADMIN_LIMITE_PEDIDOS_SESION` pedidos por minuto de
cada sesión; pasado el tope responde 429 `demasiados_pedidos` con `Retry-After`, antes de tocar la base. Se cuenta con
el token ya verificado. Quedan fuera las rutas públicas y `/auth/refrescar`, que tiene su tope por IP. El contador vive
en la memoria del proceso (`turnos_http.tope_pedidos`, el mismo conteo que el panel).

| Variable | Defecto | Efecto |
|---|---|---|
| `ADMIN_LIMITE_PEDIDOS_SESION` | 300 | pedidos por minuto de una sesión (entero >= 1; si no, el servicio no arranca) |

## Eventos de seguridad

Cada hecho de seguridad deja un log JSON con el formato fijo de `turnos_observabilidad`, sin email, teléfono, IP ni
nombres. El `actor_id` es el seudónimo del id de usuario de Supabase Auth del administrador (HMAC con
`ADMIN_CLAVE_HMAC`; en Render es obligatoria). Emite: `login_ok`, `login_fallido` y `mfa_fallido` (las rutas `/auth/*`),
`acceso_denegado` (401 y 403; también el 403 de `MiddlewareOrigenVerificado` y el de `MiddlewareSesionCookie` por un `Origin` ausente o ajeno, con recurso `origen` y un motivo estable, y sin una sesión vencida: eso es el vencimiento normal), `acceso_admin_negocio` (la impersonación de solo lectura y la lectura del `audit_log` de
un negocio) y `fallo_integracion` (Supabase Auth, Auth Admin API y base). Las respuestas HTTP no cambian. Ver
`admin_backend/eventos.py`.

## Tests

`pytest apps/admin-backend` (sin instalar nada ni exportar `PYTHONPATH`). Supabase Auth y la Auth Admin API van
simuladas. `test_integracion.py` corre con `DATABASE_URL` contra Postgres real como `platform_admin` (se salta solo si
no está definida): un JWT de staff de tenant sin `is_platform_admin` recibe 403 en todos los endpoints, igual que un
admin con `aal1` o con el claim pero sin fila en `platform_admins`; más el ciclo de vida, el alta con invitación caída
y su reenvío, settings y facturación.
