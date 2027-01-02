# Despliegue a producción

Cómo se despliega el producto y qué configura cada servicio. La configuración versionada es `render.yaml` (Render:
5 web services y 2 Cron Jobs) y `apps/*-frontend/vercel.json` (Vercel). Acá están las variables de cada servicio, de
dónde sale cada valor y el orden del primer deploy. **Nunca se versionan valores**: los secretos se cargan en el
panel de cada proveedor (o con `gh secret set` / la CLI, que piden el valor sin dejarlo en el historial).

## Principios

- **El deploy no es automático.** Ni Render (`autoDeploy: false` en cada servicio) ni Vercel (`git.deploymentEnabled`
  de `main` en `false`) despliegan al mergear: un merge a `main` no cambia producción. El deploy se dispara a mano,
  después de revisar, desde el panel o la CLI del proveedor (ver "Desplegar y revertir").
- **Un servicio, un rol de base de datos**, con el mínimo privilegio (tabla de abajo). Ningún servicio conecta como
  el dueño de las migraciones.
- **Todo lo que depende del dominio es una variable a completar.** El dominio del producto es `agendemos.ar` (registrado
  en NIC Argentina); su zona en Cloudflare y los registros se configuran el día del deploy (ver "Dominio y cookies").
  Hasta entonces no se puede hacer el primer deploy completo.

## Servicios y roles de conexión

| Servicio (Render) | Tipo / plan | Arranque | Rol de Postgres | Variable de conexión |
|---|---|---|---|---|
| `turnos-bot` | web, Starter (siempre encendido) | `uvicorn turnos_bot.main:app --no-access-log` | `bot_service` | `BOT_DATABASE_URL` |
| `turnos-dashboard-backend` | web, Starter (siempre encendido) | `uvicorn dashboard_backend.main:crear_app_desde_entorno --factory` | `dashboard_service` | `DASHBOARD_DATABASE_URL` |
| `turnos-admin-backend` | web, Starter (siempre encendido) | `uvicorn admin_backend.main:crear_app_desde_entorno --factory` | `platform_admin` y `platform_admin_readonly` | `ADMIN_DATABASE_URL`, `ADMIN_READONLY_DATABASE_URL` |
| `turnos-web-backend` | web, Starter (siempre encendido; público en `reservas-api.agendemos.ar`) | `uvicorn web_backend.main:crear_app_desde_entorno --factory --no-access-log` | `web_reservas` | `WEB_DATABASE_URL` |
| `turnos-enviador` | web, Starter (siempre activo, no es un Cron Job; sin dominio propio) | `uvicorn enviador_app.main:crear_app_desde_entorno --factory` | `enviador` | `ENVIADOR_DATABASE_URL` |
| `turnos-job-purga` | cron, Starter, `0 6 * * *` (06:00 UTC = 03:00 Argentina) | `python -m jobs_purga` | `purge_job` | `PURGE_DATABASE_URL` |
| `turnos-job-vencimiento` | cron, Starter, `*/15 * * * *` | `python -m jobs_vencimiento` | `scheduler_job` | `SCHEDULER_DATABASE_URL` |

Build de todos: `pip install -r requirements-build.lock && pip install -r requirements.lock && pip install --no-deps --no-build-isolation .` (primero el backend de build, `setuptools`, fijado con hash en `requirements-build.lock`; después las dependencias exactas del lock; al final los paquetes locales sin resolver nada de nuevo: `--no-build-isolation` evita que pip baje de PyPI, sin hash, un `setuptools` suelto para un entorno de build aparte). Los web
services exponen `GET /health` (200 solo si hay conexión a la base; el bot además comprueba que el rol sea
`bot_service`, y el enviador que sea `enviador`) y Render lo usa como health check. El resultado del chequeo de la base se reutiliza 5 segundos y solo un sondeo real corre a la vez, así que un flood anónimo de `GET /health` cuesta una consulta cada 5 s y no agota el pool. La respuesta trae `estado` y `commit`: el SHA del deploy, que sale de
`RENDER_GIT_COMMIT` (la inyecta Render; `desconocido` si falta o no es un SHA) y sirve para comprobar qué versión corre. Región `virginia` (EE.UU. este): Render no tiene São Paulo. El proyecto de Supabase de producción se crea en la
región EE.UU. este (North Virginia, `us-east-1`), la misma zona que Render, para que la latencia hacia la base sea mínima.

Todos los servicios uvicorn (bot, dashboard, admin, web y enviador, en Render y en local) arrancan con `--no-access-log`
(el access log de uvicorn registraría rutas con datos de la persona; `configurar_logging` además lo apaga por su cuenta). La
versión de Python (3.12.16, con las correcciones de `tarfile` de 3.12.14 a 3.12.16) es la misma en Render, el CI y la imagen local; un test falla si divergen. El enviador procesa el outbox de avisos en segundos y no es un Cron Job: es un
servicio que corre siempre. Al recibir la señal de apagado espera hasta 20 s a las filas en curso (más un margen de 10 s),
y Render corta por defecto a los 30 s, así que el Blueprint le fija `maxShutdownDelaySeconds: 60`; un test verifica que
ese plazo supere lo que el servicio necesita. Sin el enviador, los avisos por email y los de las fichas con varios canales
quedan `pending` (ver "Primer deploy, paso a paso").

El horario de la purga (06:00 UTC) está en tres lugares que tienen que coincidir: `schedule` del Cron Job,
`PURGA_CRON` (el monitor de cron de Sentry) y `CRON_POR_DEFECTO` de `apps/jobs/jobs_purga/proceso.py`. Un test lo
verifica (`tests/test_despliegue.py`).

### Cadena de conexión (pooler de Supabase en modo transacción)

Render no tiene salida IPv6, y la conexión directa de Supabase es solo IPv6 en el plan Free: los servicios usan el
**pooler en modo transacción** (Supabase > Connect > Transaction pooler, puerto 6543). Dos detalles:

- El usuario del pooler es `<rol>.<ref-del-proyecto>`, por ejemplo `bot_service.<ref-del-proyecto>`. El bot acepta
  ese formato (valida el prefijo y, además, comprueba el rol real en la base al arrancar y en cada `/health`).
- El código ya usa `statement_cache_size=0`, que el pooler en modo transacción exige (el bot y los jobs lo fijan
  solos; en `dashboard-backend` y `admin-backend` lo fija `DB_STATEMENT_CACHE_SIZE=0`, ya puesto en el Blueprint).

Formato: `postgresql://<rol>.<ref>:<contraseña>@<host-del-pooler>:6543/postgres?sslmode=verify-full&sslrootcert=config/supabase-ca.crt` (ver "TLS en la conexión a la base"). La contraseña es la que se asignó
al rol en el paso 2 del primer deploy; si tiene caracteres especiales va codificada como URL.

## Variables de entorno por servicio

"Secreto" = va con `sync: false` en `render.yaml` y se carga en el panel de Render. Los valores no secretos que no
dependen del proyecto ni del dominio están fijos en el Blueprint.

### Compartidas (varios servicios)

| Variable | Para qué | De dónde sale | Secreto | Servicios |
|---|---|---|---|---|
| `PYTHON_VERSION` | Versión de Python de Render (`3.12.16`; el proyecto exige 3.11+) | Fija en el Blueprint | No | todos |
| `SUPABASE_URL` | URL del proyecto: `https://<ref-del-proyecto>.supabase.co` | Se carga en el panel de Render (Supabase > Settings > API) | No (va con `sync: false` para que el Blueprint no quede atado a un proyecto) | dashboard-backend, admin-backend, web-backend (solo la URL pública del logo), job-purga |
| `SUPABASE_ANON_KEY` | Clave anónima: la usa el proxy de login/MFA | Supabase > Settings > API Keys (`anon` / publishable) | Sí (aunque es pública por diseño, no se versiona) | dashboard-backend, admin-backend |
| `SUPABASE_SERVICE_ROLE_KEY` | `service_role`: solo para la Auth Admin API (invitar usuarios, eliminar cuentas en la purga) y para el bucket `logos` de Storage: el dashboard-backend sube y borra el logo, y el job-purga lo borra al purgar un negocio. **No va al bot ni al job de vencimiento.** | Supabase > Settings > API Keys (`service_role` / secret) | Sí. **Una clave `sb_secret_…` distinta por servicio** (misma variable, valor distinto; ver "Claves de la Auth Admin API: una por servicio") | dashboard-backend (invitar al staff), admin-backend (invitar al owner de un tenant nuevo), job-purga |
| `SENTRY_DSN` | DSN del proyecto de Sentry del servicio; vacío = Sentry apagado | Sentry (org `nesso-jx`) > proyecto > Client Keys. Un proyecto por servicio: `turnos-dashboard-backend`, `turnos-admin-backend`, `turnos-web-backend`, `turnos-bot`, `turnos-enviador` (a crear) y `turnos-jobs` para los dos Cron Jobs | Sí (no se versiona) | todos |
| `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` | Cliente OAuth de Google Calendar (el mismo para los cuatro servicios de un entorno, pero **uno distinto por entorno**: el de producción no se usa en desarrollo) | Google Cloud Console > Credenciales | `CLIENT_SECRET`: sí. `CLIENT_ID`: no, pero se carga igual por panel | bot, dashboard-backend, enviador, job-purga |
| `GOOGLE_OAUTH_REDIRECT_URI` | URL de retorno de OAuth: `<DASHBOARD_ORIGIN>/calendar/callback`. Misma que se registra en Google. | **Depende del dominio** | No | bot, dashboard-backend, enviador, job-purga |
| `CALENDAR_OAUTH_ENTORNO` | `produccion` en Render. Con `GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION`, hace que el servicio no arranque si desarrollo y producción comparten el cliente OAuth (en `produccion` el client id tiene que estar en la lista; en `desarrollo`, no) | Se escribe a mano: `produccion` | No | bot, dashboard-backend, enviador, job-purga |
| `GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION` | Client ids de Google de producción, separados por comas (no son secretos). Se carga la misma lista en todos los entornos | Google Cloud Console > Credenciales | No | bot, dashboard-backend, enviador, job-purga |
| `DB_STATEMENT_CACHE_SIZE` | `0` para el pooler en modo transacción (el bot, los jobs y el enviador lo fijan en el código) | Fija en el Blueprint | No | dashboard-backend, admin-backend, web-backend |
| `LOGIN_IP_HEADER` | Header del que se toma la IP real del cliente para el límite de intentos de login: `CF-Connecting-IP` (Cloudflare en modo proxy) o `X-Forwarded-For`. **Obligatoria en producción**: sin ella se usa la IP del socket, que detrás de Cloudflare/Render es la del proxy, y el límite por IP cuenta a todos los usuarios juntos. Se lee y valida una sola vez al arrancar (cambiarla requiere reiniciar el servicio); cualquier otro valor hace fallar el arranque. Solo es confiable si el acceso directo a `*.onrender.com` está bloqueado (ver el checklist) | Se carga en el panel de Render (`sync: false`) | No | dashboard-backend, admin-backend, web-backend |
| `LOGIN_PROXIES_CONFIABLES` | Con `X-Forwarded-For`: cuántos proxies propios hay delante de la app (entero >= 1, por defecto 1). No se usa con `CF-Connecting-IP`. **Lo fija Franco el día del deploy** según la cadena real: con `X-Forwarded-For` detrás de Render solo es 1; si además hay Cloudflare delante, 2. Un valor mayor al real deja entrar IPs falsificadas por el cliente; el defecto 1 es el seguro. Se valida al arrancar | Opcional, no está en el Blueprint | No | dashboard-backend, admin-backend, web-backend |
| `LOGIN_LIMITE_IP`, `LOGIN_LIMITE_EMAIL`, `LOGIN_LIMITE_REFRESCO`, `LOGIN_VENTANA_SEG` | Límite de intentos de login por IP (20; una IPv6 cuenta por su /64), de fallos por (email, IP) (5), de refresh por IP (60) y tamaño de la ventana en segundos (900). `LOGIN_LIMITE_EMAIL` además fija el tope de códigos TOTP por usuario (sin importar la IP) y, multiplicado por 4, el umbral de fallos del email desde cualquier IP a partir del cual sus intentos de login hacen fila (un turno cada 3 s). Un valor no numérico o menor que 1 se ignora y se usa el defecto | Opcionales, no están en el Blueprint | No | dashboard-backend, admin-backend |
| `PANEL_LIMITE_PEDIDOS_SESION`, `PANEL_LIMITE_PEDIDOS_NEGOCIO` | Pedidos por minuto a la API autenticada del panel, por sesión (300) y por negocio sumando sus sesiones (900); al pasarlos responde 429 con `Retry-After`. El contador vive en la memoria de cada instancia. Un valor no numérico o menor que 1 impide arrancar | Opcionales, no están en el Blueprint | No | dashboard-backend |
| `REAUTENTICACION_TOTP_SEG` | Antigüedad máxima, en segundos, del último código TOTP verificado para las acciones críticas: en el admin-backend dar de baja o reactivar un negocio, reenviar la invitación del owner, descartar una limpieza de Calendar y resetear el TOTP del owner (entre 30 y 1800); en el dashboard-backend cambiar la propia contraseña (entre 30 y 43200). 300 por defecto; fuera de rango el servicio no arranca | Opcional, no está en el Blueprint | No | admin-backend, dashboard-backend |
| `TURNSTILE_SECRET_KEY` | Clave secreta de Cloudflare Turnstile (captcha del login). **Obligatoria en producción** (con `RENDER` definido): vacía o ausente, el servicio no arranca; solo en desarrollo vacía = Turnstile apagado. En producción el backend también exige que el token se haya generado en el dominio de su frontend (`DASHBOARD_ORIGIN`, `ADMIN_ORIGIN`, `WEB_ORIGIN`) y para el formulario correcto: el widget del frontend declara su `action` (`login`, `aceptar_invitacion`, `recuperar_contrasena`, `nueva_contrasena`, `pedir_codigo`, `denunciar`) y no hace falta configurarla. **Se activa en par** con `VITE_TURNSTILE_SITE_KEY` del frontend correspondiente (ver "Frontends"): si el backend tiene la secret y el frontend no tiene la site key, el frontend no manda token y **nadie puede iniciar sesión** | Cloudflare > Turnstile > widget (un widget por frontend; la secret va al backend de ese frontend) | Sí (`sync: false`) | dashboard-backend, admin-backend, web-backend (la de su widget; obligatoria en producción) |
| `HTTP_MAX_BODY_BYTES` | Límite de tamaño del body (413 si se supera). Por defecto 1048576 (1 MiB); un valor inválido o <= 0 cae al defecto. El web-backend tiene su propio defecto, de 16384 (ver su sección) y rechaza un valor inválido en lugar de caer al defecto | Opcional, no está en el Blueprint | No | bot, dashboard-backend, admin-backend, web-backend |

Sin las tres variables de Google compartidas (`GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_OAUTH_REDIRECT_URI`) y, en el dashboard-backend, `CALENDAR_OAUTH_STATE_SECRET`, conectar calendarios responde 503 en el dashboard y el paso de calendario de la
purga registra `calendar_scrub_failed` (la purga sigue). Sin ellas en el enviador, las reservas de la web de un negocio con Calendar
conectado no llegan al calendario: la fila queda `failed` y visible (`calendar_sync_failed` en `audit_log`). Se necesitan antes de que el
primer tenant conecte su calendario, no para arrancar.

### TLS en la conexión a la base

En producción (Render define `RENDER`, o `CALENDAR_OAUTH_ENTORNO=produccion`) todos los `*_DATABASE_URL` de los servicios
y de los Cron Jobs terminan en `?sslmode=verify-full&sslrootcert=config/supabase-ca.crt`. Cada servicio se niega a
arrancar si su URL no lo trae: con `require` (cifra pero no valida el certificado, y quien se interponga entre Render y
Supabase puede presentar el suyo) o con `verify-ca`, sin `sslrootcert`, con un `sslrootcert` que apunta a un archivo
inexistente, o con `disable`, `allow`, `prefer`, un `sslmode` repetido o el alias `ssl=`. El mensaje nombra la variable y
nunca la URL.

Antes del primer deploy:

1. En Supabase, Project Settings > Database > SSL Configuration, bajar el certificado raíz del proyecto.
2. Guardarlo en el repo como `config/supabase-ca.crt` (es público, no es un secreto) y mergearlo a `main`.
3. En Render, en cada `*_DATABASE_URL` (todas son `sync: false`), reemplazar el final `?sslmode=require` por
   `?sslmode=verify-full&sslrootcert=config/supabase-ca.crt`. La ruta es relativa a la raíz del repo, que es donde corren
   los servicios y los Cron Jobs.

Los scripts operativos que se conectan a la base real (`scripts/setup_proyecto.py` con `SETUP_DATABASE_URL`,
`scripts/reaplicar_borrados.py` y `scripts/rotar_secretos_webhook.py` con sus variables de conexión) exigen lo mismo desde cualquier máquina: URL con
`sslmode=verify-full` y `sslrootcert=<ruta al certificado>`, que debe existir. Sin eso no abren la conexión. Solo la base local de desarrollo (`localhost`, `127.0.0.1`, `::1`, `host.docker.internal`) puede usar
`PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO=1`; con un host remoto o en producción esa variable no vale. El backup
(`BACKUP_DATABASE_URL`, `pg_dump`) también: `backup-base.sh` aborta si la URL no trae `sslmode=verify-full` y un
`sslrootcert` existente; en el workflow, la ruta relativa `config/supabase-ca.crt` apunta al archivo del repo.

Si el certificado rota (Supabase avisa con anticipación), se reemplaza el archivo y se redespliega.

En desarrollo y en los tests siguen valiendo `require`, `verify-ca` y `verify-full` sin `sslrootcert`. La única excepción
es la base local: `PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO=1` (valor exacto) la admite sin TLS. Con `RENDER` definido o
`CALENDAR_OAUTH_ENTORNO=produccion` esa variable hace fallar el arranque aunque la URL ya exija TLS: nunca se carga en
Render.

### Origen exclusivo de Cloudflare

Los cuatro servicios públicos con dominio propio (`turnos-web-backend`, `turnos-dashboard-backend`,
`turnos-admin-backend` y `turnos-bot`) solo atienden
pedidos que traen una cabecera secreta que agrega Cloudflare; el resto recibe 403 sin información. Así nadie puede
llegar directo a `*.onrender.com` ni falsificar `CF-Connecting-IP` para esquivar los topes por IP: esa cabecera de IP
solo se confía en pedidos que pasaron la verificación.

Variables (las dos son `sync: false` en el Blueprint y van en los cuatro servicios, con el mismo valor en cada uno o uno
distinto por servicio si se crean varias reglas):

| Variable | Valor |
|---|---|
| `ORIGEN_CABECERA_NOMBRE` | Nombre de la cabecera, por ejemplo `X-Origen-Verificado` (letras, dígitos y guiones; no puede ser una cabecera estándar como `Host` o `Authorization`) |
| `ORIGEN_CABECERA_SECRETO` | De 32 a 256 caracteres ASCII sin espacios. Generado al azar: `python -c "import secrets; print(secrets.token_urlsafe(32))"` |

Sin las dos (o con un valor inválido) el servicio no arranca. La comparación es en tiempo constante, una cabecera
repetida se rechaza y el secreto no se registra en logs ni en Sentry (la cabecera se quita del pedido antes de las rutas).
`GET /health` y `HEAD /health` quedan exentos porque Render los consulta directo, sin pasar por Cloudflare.

Regla en Cloudflare (Rules > Transform Rules > Modify Request Header, "Set static"): para los hostnames `api.`,
`admin-api.`, `reservas-api.` y `bot.`, poner la cabecera `ORIGEN_CABECERA_NOMBRE` con el valor `ORIGEN_CABECERA_SECRETO`.
Orden de despliegue: primero crear la regla en Cloudflare (inofensiva sin el backend nuevo), después cargar las variables
en Render; con las variables cargadas y sin regla, todo pedido da 403. Para rotar el secreto, cambiar la regla y las
variables juntas: hay una ventana corta con 403.

Regla de WAF para el bot (Security > WAF > Custom rules): el webhook solo lo llama Telegram, así que en `bot.` se
bloquea todo pedido que no sea `POST` a `/api/bot/telegram/*` desde las redes que Telegram publica para los webhooks,
`149.154.160.0/20` y `91.108.4.0/22`. **`GET` y `HEAD` a `/health` quedan exceptuados** para que los chequeos de la
puesta en marcha (paso 12) y el monitor de UptimeRobot (paso 15) lleguen a `https://bot.<dominio>/health`. En la
expresión de la regla (acción Block):
`(http.host eq "bot.<dominio>" and not (http.request.method in {"GET" "HEAD"} and http.request.uri.path eq "/health") and not (http.request.method eq "POST" and starts_with(http.request.uri.path, "/api/bot/telegram/") and (ip.src in {149.154.160.0/20 91.108.4.0/22})))`.
Así un pedido de cualquier otra IP ni llega al servicio, y el filtro del bot (que descarta en memoria lo que no trae el
secreto del webhook con forma válida y limita las consultas a la base de lo que sí pasa) queda como segunda barrera.
Antes de activarla, confirmar las redes vigentes en la documentación de Telegram (Bot API, "Webhooks"). Lo que llega
directo a `bot.onrender.com` recibe 403 por la cabecera de origen, igual que en los otros tres servicios.

El bot responde 401 (con el mismo cuerpo) tanto a un `webhook_key` que no existe como a un secreto ausente o incorrecto, y
también cuando una ráfaga de claves nuevas agota su presupuesto de consultas (siempre 401, sin `Retry-After`, para que
no se distinga una clave válida de una inexistente); Telegram reintenta cualquier respuesta que no sea 2xx.

Local: `scripts/local.py` escribe `ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO=1`, que desactiva la verificación; con `RENDER`
definido o `CALENDAR_OAUTH_ENTORNO=produccion` esa variable hace fallar el arranque. Nunca se carga en Render.

### turnos-bot

| Variable | Para qué | De dónde sale | Secreto |
|---|---|---|---|
| `BOT_DATABASE_URL` | Conexión como `bot_service` (el bot se niega a arrancar con otro rol) | Pooler, rol `bot_service` | Sí |
| `BOT_CLAVE_HMAC` | Clave (al menos 32 caracteres) con la que se seudonimizan el actor y la IP de los eventos de seguridad: nunca salen en claro. **Obligatoria**: sin ella el servicio no arranca en Render. Generada al azar: `python -c "import secrets; print(secrets.token_hex(32))"`, **distinta en cada servicio**. Cargarla **antes del deploy**. Si se cambia, los seudónimos de antes y de después dejan de poder compararse; nada más se rompe | Generada al azar, en el gestor de contraseñas | Sí |
| `ORIGEN_CABECERA_NOMBRE`, `ORIGEN_CABECERA_SECRETO` | Cabecera secreta que agrega Cloudflare a cada pedido; sin ella el bot responde 403 (salvo `GET /health`) y sin las dos no arranca. Ver "Origen exclusivo de Cloudflare" | Generada al azar, en el gestor de contraseñas | Sí |
| `SENTRY_DSN`, `GOOGLE_OAUTH_*`, `HTTP_MAX_BODY_BYTES` | Ver "Compartidas" | | |

El token del bot de Telegram y el `webhook_secret` de cada tenant **no son variables de entorno**: viven cifrados en
el Vault de Supabase (se cargan desde el panel admin; cada uno en su propio secret) y el bot los lee con su rol: el
`webhook_secret` solo lo puede leer el bot.

### turnos-dashboard-backend

| Variable | Para qué | De dónde sale | Secreto |
|---|---|---|---|
| `DASHBOARD_DATABASE_URL` | Conexión como `dashboard_service` | Pooler, rol `dashboard_service` | Sí |
| `DASHBOARD_ORIGIN` | Único origen del dashboard-frontend (CORS y comprobación de origen): `https://app.<dominio>`, sin barra ni ruta | **Depende del dominio** | No |
| `WEB_ORIGIN` | Origen de la web de reservas, con el que se arman los enlaces de los mensajes de WhatsApp: el mismo valor que en el web-backend. Opcional: sin ella se usa `https://agendemos.ar` | **Depende del dominio** | No |
| `DASHBOARD_CLAVE_HMAC` | Clave (al menos 32 caracteres) con la que se seudonimizan el actor y la IP de los eventos de seguridad: nunca salen en claro. También firma (HMAC-SHA256) la huella de los pedidos de las altas con `Idempotency-Key` que se guarda en la base. **Obligatoria**: sin ella el servicio no arranca en Render. Generada al azar: `python -c "import secrets; print(secrets.token_hex(32))"`, **distinta en cada servicio**. Cargarla **antes del deploy**. Si se cambia, los seudónimos de antes y de después dejan de poder compararse y un reintento de un alta de las últimas 24 horas con la misma clave da 409 `clave_reutilizada` (hay que generar otra clave); nada más se rompe | Generada al azar, en el gestor de contraseñas | Sí |
| `SUPABASE_JWKS_URL` | Verificación de JWT con claves asimétricas: `<SUPABASE_URL>/auth/v1/.well-known/jwks.json`, o sea `https://<ref-del-proyecto>.supabase.co/auth/v1/.well-known/jwks.json` | Se carga en el panel de Render | No (`sync: false`) |
| `SUPABASE_JWT_SECRET` | Alternativa a `SUPABASE_JWKS_URL` (HS256) si el proyecto no usa claves asimétricas. **Una u otra, nunca las dos**: dejar vacía `SUPABASE_JWKS_URL` (o quitarla del Blueprint) y cargar esta | Supabase > Settings > JWT | Sí |
| `SUPABASE_JWT_ISSUER` | Emisor esperado del JWT: `<SUPABASE_URL>/auth/v1`, o sea `https://<ref-del-proyecto>.supabase.co/auth/v1`. **Obligatoria** en Render (https): sin ella el servicio no arranca, y un token con otro `iss` o sin `iss` da 401 | Se carga en el panel de Render | No (`sync: false`) |
| `SUPABASE_JWT_AUDIENCE` | Opcional: audiencia esperada (por defecto `authenticated`). Solo se acepta un access token de usuario (`role=authenticated`) | No está en el Blueprint | No |
| `RESEND_API_KEY` | Clave de Resend con la que se envían los emails de la cuenta del panel (el enlace para confirmar un email nuevo, el aviso al email viejo y el aviso de cambio de contraseña; el enlace para recuperar la contraseña lo manda Supabase Auth por su SMTP). **Obligatoria** en Render: sin ella el servicio no arranca. Conviene una clave propia de este servicio | Resend > API Keys | Sí |
| `EMAIL_REMITENTE` | Remitente: una dirección `@agendemos.ar` (o `Nombre <dirección>`) con el dominio verificado en Resend. **Obligatoria** | **Depende del dominio** | No |
| `COOKIE_SECURE` | `true` (fija) | Blueprint | No |
| `COOKIE_SAMESITE` | `strict` (fija); `none` no se admite | Blueprint | No |
| `COOKIE_REFRESH_MAX_AGE` | Vida de la cookie del refresh token en segundos; opcional (por defecto el máximo de la sesión, 7 días en el dashboard y 8 horas en el admin; un valor mayor se recorta a ese máximo) | No está en el Blueprint | No |
| `SESION_ACTIVIDAD_CLAVE` | Clave que firma la cookie de actividad de la sesión: al azar, mínimo 32 caracteres, **distinta en cada servicio**. Obligatoria: sin ella el servicio no arranca en Render. Cargarla **antes del deploy** (ver "Duración de las sesiones") | Se genera y se carga en el panel de Render (`sync: false`) | Sí |
| `CALENDAR_OAUTH_STATE_SECRET` | Clave HMAC que firma el `state` de OAuth (mínimo 16 caracteres; en producción, **mínimo 43 caracteres** —32 bytes aleatorios— y sin patrones repetidos: con una más corta el servicio no arranca). Es de este servicio, que inicia y completa OAuth (firma el `state`, atado al usuario y de un solo uso); el bot y el job de purga no la llevan ni la necesitan | Generada al azar: `python -c "import secrets; print(secrets.token_urlsafe(32))"` | Sí |
| `ORIGEN_CABECERA_NOMBRE`, `ORIGEN_CABECERA_SECRETO` | Ver "Origen exclusivo de Cloudflare". Obligatorias en producción | Nombre elegido por vos; valor generado al azar (ver esa sección) | El secreto: Sí |
| `LOGIN_IP_HEADER`, `LOGIN_PROXIES_CONFIABLES`, `LOGIN_LIMITE_IP`, `LOGIN_LIMITE_EMAIL`, `LOGIN_LIMITE_REFRESCO`, `LOGIN_VENTANA_SEG`, `TURNSTILE_SECRET_KEY`, `HTTP_MAX_BODY_BYTES` | Ver "Compartidas" | | |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `SENTRY_DSN`, `GOOGLE_OAUTH_*`, `DB_STATEMENT_CACHE_SIZE` | Ver "Compartidas" | | |

#### Memoria al convertir logos

El servicio convierte un logo por vez y acepta hasta 2048 px de lado; el panel achica en el navegador lo que mide más
(hasta 4096). Pico medido del proceso al convertir una imagen de 2048 x 2048, con una base de unos 17 MB (Windows, Pillow
12.2.0): WebP con transparencia, unos 96 MB (el peor caso); WebP sin transparencia, 85 MB; JPG, 51 MB; PNG, 39 MB. A eso
hay que sumarle lo que ya usa el servicio: **el día del deploy**, subir un WebP grande con transparencia y mirar la memoria
en las métricas de Render.

**Orden del deploy:** conviene publicar el dashboard-frontend antes que este servicio, pero no es obligatorio (ver
"Orden entre frontends y backends").

### turnos-admin-backend

| Variable | Para qué | De dónde sale | Secreto |
|---|---|---|---|
| `ADMIN_DATABASE_URL` | Conexión como `platform_admin` | Pooler, rol `platform_admin` | Sí |
| `ADMIN_READONLY_DATABASE_URL` | Conexión como `platform_admin_readonly` (solo SELECT): impersonación de solo lectura | Pooler, rol `platform_admin_readonly` | Sí |
| `ADMIN_ORIGIN` | Único origen del admin-frontend: `https://admin.<dominio>` | **Depende del dominio** | No |
| `ADMIN_CLAVE_HMAC` | Clave (al menos 32 caracteres) con la que se seudonimizan el actor y la IP de los eventos de seguridad: nunca salen en claro. **Obligatoria**: sin ella el servicio no arranca en Render. Generada al azar: `python -c "import secrets; print(secrets.token_hex(32))"`, **distinta en cada servicio**. Cargarla **antes del deploy**. Si se cambia, los seudónimos de antes y de después dejan de poder compararse; nada más se rompe | Generada al azar, en el gestor de contraseñas | Sí |
| `RESEND_API_KEY` | Clave de Resend con la que el admin-backend avisa por email al owner cuando se le quita su factor (reset del TOTP) y al administrador cuando agrega un factor propio (aviso de alta de factor). **Obligatoria** en Render: es una defensa de seguridad (el aviso de que se agregó o quitó un factor), y sin ella el servicio no arranca. Conviene una clave propia de este servicio | Resend > API Keys | Sí |
| `EMAIL_REMITENTE` | Remitente de ese aviso: una dirección `@agendemos.ar` (o `Nombre <dirección>`) con el dominio verificado en Resend. **Obligatoria** en Render, junto con `RESEND_API_KEY` | Resend > Domains | No |
| `ADMIN_LIMITE_PEDIDOS_SESION` | Pedidos por minuto de una sesión a la API autenticada de la administración (por defecto, 300); al pasarlos responde 429 con `Retry-After`. El contador vive en la memoria de cada instancia. Un valor no numérico o menor que 1 impide arrancar. Opcional, no está en el Blueprint | Valor elegido por vos | No |
| `SESION_ACTIVIDAD_CLAVE` | Clave que firma la cookie de actividad de la sesión: al azar, mínimo 32 caracteres, **distinta en cada servicio**. Obligatoria: sin ella el servicio no arranca en Render. Cargarla **antes del deploy** (ver "Duración de las sesiones") | Se genera y se carga en el panel de Render (`sync: false`) | Sí |
| `SUPABASE_JWKS_URL` / `SUPABASE_JWT_SECRET`, `SUPABASE_JWT_AUDIENCE`, `SUPABASE_JWT_ISSUER`, `COOKIE_SECURE`, `COOKIE_SAMESITE`, `COOKIE_REFRESH_MAX_AGE` | Igual que en el dashboard-backend | | |
| `ORIGEN_CABECERA_NOMBRE`, `ORIGEN_CABECERA_SECRETO` | Ver "Origen exclusivo de Cloudflare". Obligatorias en producción | Nombre elegido por vos; valor generado al azar (ver esa sección) | El secreto: Sí |
| `LOGIN_IP_HEADER`, `LOGIN_PROXIES_CONFIABLES`, `LOGIN_LIMITE_IP`, `LOGIN_LIMITE_EMAIL`, `LOGIN_LIMITE_REFRESCO`, `LOGIN_VENTANA_SEG`, `TURNSTILE_SECRET_KEY`, `HTTP_MAX_BODY_BYTES` | Ver "Compartidas" | | |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `SENTRY_DSN`, `DB_STATEMENT_CACHE_SIZE` | Ver "Compartidas" | | |

### turnos-web-backend

Backend público de la web de reservas (`agendemos.ar/<slug>`), en `reservas-api.agendemos.ar`. No tiene login de staff ni
`SUPABASE_ANON_KEY` ni ninguna clave de Storage: solo arma la URL pública del logo con `SUPABASE_URL`. Para el acceso de
los clientes con código por email usa Resend, Turnstile y una clave propia de hashes.

| Variable | Para qué | De dónde sale | Secreto |
|---|---|---|---|
| `WEB_DATABASE_URL` | Conexión como `web_reservas` (mínimo privilegio; nunca el dueño de las migraciones) | Pooler, rol `web_reservas` | Sí |
| `WEB_ORIGIN` | Único origen de la web (CORS), sin comodines, `https` salvo hacia una máquina local: `https://agendemos.ar` | **Depende del dominio** | No |
| `SUPABASE_URL` | URL del proyecto, solo para armar la URL pública del logo (bucket `logos`, de solo lectura); sin ella la página del negocio sale sin logo. Se valida: `https`, sin credenciales | Ver "Compartidas" | No |
| `DB_STATEMENT_CACHE_SIZE` | `0` para el pooler en modo transacción | Fija en el Blueprint | No |
| `WEB_CLAVE_HMAC` | Clave (al menos 32 caracteres) con la que se calculan los hashes de email, IP, código y token que se guardan en la base; la base no la ve. Generada al azar: `python -c "import secrets; print(secrets.token_hex(32))"`. Si se cambia, los códigos pendientes dejan de valer | Generada al azar, en el gestor de contraseñas | Sí |
| `TURNSTILE_SECRET_KEY` | Secret del widget de Cloudflare Turnstile de la web, al pedir el código. **Obligatoria en producción** (vacía solo se admite con `WEB_ORIGIN` hacia una máquina local). Va en par con la site key pública del `web-frontend` | Cloudflare > Turnstile > widget de la web | Sí |
| `RESEND_API_KEY` | Clave de Resend con la que se envía el código por email | Resend > API Keys | Sí |
| `EMAIL_REMITENTE` | Remitente: una dirección `@agendemos.ar` (o `Nombre <dirección>`) con el dominio verificado en Resend | **Depende del dominio** | No |
| `ORIGEN_CABECERA_NOMBRE` | Nombre de la cabecera que agrega Cloudflare (ver "Origen exclusivo de Cloudflare"). **Obligatoria**: sin ella el servicio no arranca | Se carga en el panel de Render (`sync: false`) | No |
| `ORIGEN_CABECERA_SECRETO` | Valor secreto de esa cabecera (32 a 256 caracteres); sin ella, 403. **Obligatoria** | Generado al azar, en el gestor de contraseñas; el mismo valor va en la regla de Cloudflare | Sí |
| `LOGIN_IP_HEADER` | Header de la IP real del visitante: `CF-Connecting-IP` en producción (detrás del proxy de Cloudflare). **Obligatoria en producción**: sin ella los topes por IP cuentan a todos juntos. Solo es confiable con el acceso directo a `*.onrender.com` bloqueado (ver el checklist) | Se carga en el panel de Render (`sync: false`) | No |
| `LOGIN_PROXIES_CONFIABLES` | Con `X-Forwarded-For`: cantidad de proxies propios delante del servicio (por defecto 1). No se usa con `CF-Connecting-IP` | Opcional, no está en el Blueprint | No |
| `CODIGOS_LIMITE_EMAIL_HORA` | Códigos que se pueden pedir en 15 minutos para un mismo email en un negocio (por defecto 5, entre 1 y 1000) | Opcional, no está en el Blueprint | No |
| `CODIGOS_LIMITE_EMAIL_TOTAL_HORA` | Códigos que se pueden pedir en 15 minutos para un mismo email sumando todos los negocios (por defecto 10, entre 1 y 1000, nunca menor que `CODIGOS_LIMITE_EMAIL_HORA`: un valor menor impide arrancar) | Opcional, no está en el Blueprint | No |
| `CODIGOS_LIMITE_SERVICIO_HORA` | Códigos que envía el servicio entero por hora, sumando todos los emails, IP y negocios (por defecto 500, entre 1 y 100000); protege la cuota de Resend y, al llenarse, alerta a Sentry | Opcional, no está en el Blueprint | No |
| `CODIGOS_LIMITE_IP_HORA` | Códigos que se pueden pedir por hora desde una misma IP (por defecto 20, entre 1 y 1000) | Opcional, no está en el Blueprint | No |
| `CODIGO_LIMITE_FALLOS_IP` | Intentos fallidos que una misma IP puede gastar sobre el código vigente de un email antes de recibir 429 (por defecto 3, entre 1 y 4: siempre menor que los 5 intentos de cada código; un valor mayor o igual impide arrancar) | Opcional, no está en el Blueprint | No |
| `CODIGO_LIMITE_FALLOS_IP_HORA` | Intentos fallidos que una misma IP puede gastar por hora y negocio sumando todos los emails (por defecto 20, entre 1 y 1000) | Opcional, no está en el Blueprint | No |
| `RESERVAS_LIMITE_IP_HORA` | Reservas que se pueden crear por hora desde una misma IP en un negocio (por defecto 10, entre 1 y 1000) | Opcional, no está en el Blueprint | No |
| `REPORTES_EMAIL_DESTINO` | Casilla de la plataforma que recibe las denuncias de negocios: una dirección `@agendemos.ar` sola (por defecto `seguridad@agendemos.ar`; otra impide arrancar) | Opcional, no está en el Blueprint | No |
| `REPORTES_LIMITE_IP_HORA` | Denuncias que se pueden enviar por hora desde una misma IP, sumando todos los negocios (por defecto 5, entre 1 y 1000) | Opcional, no está en el Blueprint | No |
| `SENTRY_DSN` | Proyecto `turnos-web-backend`; vacío = Sentry apagado | Ver "Compartidas" | Sí |
| `HTTP_MAX_BODY_BYTES` | Tope del cuerpo de una petición (por defecto 16384, entero >= 1; uno inválido impide arrancar) | Opcional, no está en el Blueprint | No |

La secret de Turnstile se carga en par con la site key pública del `web-frontend` (`VITE_TURNSTILE_SITE_KEY`, ver
"Frontends"): el frontend muestra el widget al pedir el código por email y el backend lo exige.

### turnos-enviador

Servicio siempre activo que procesa el outbox de avisos (Telegram y email) y sincroniza Google Calendar de los turnos que cambia la web. Todas las variables se validan al arrancar: una
obligatoria ausente o un valor fuera de rango impide arrancar y el mensaje nombra la variable, nunca su valor.

| Variable | Para qué | De dónde sale | Secreto |
|---|---|---|---|
| `ENVIADOR_DATABASE_URL` | Conexión como `enviador` (también vale el usuario del pooler `enviador.<ref>`; el servicio comprueba el rol efectivo al arrancar y en cada `/health`) | Pooler, rol `enviador` | Sí |
| `RESEND_API_KEY` | Clave de la cuenta de Resend con la que se envían los emails | Resend > API Keys | Sí |
| `EMAIL_REMITENTE` | Remitente: una dirección `@agendemos.ar` (o `Nombre <dirección>`) con el dominio verificado en Resend | **Depende del dominio** | No |
| `SENTRY_DSN` | Proyecto `turnos-enviador` (a crear); sin DSN no hay Sentry | Ver "Compartidas" | Sí |
| `TELEGRAM_API_BASE_URL` | Solo para un simulador local de Telegram (http hacia localhost); en producción se deja sin definir | Opcional, no está en el Blueprint | No |
| `ENVIADOR_INTERVALO_SEG` | Espera entre reclamos con trabajo (por defecto 2 s, entre 0,1 y 60) | Opcional, no está en el Blueprint | No |
| `ENVIADOR_ESPERA_MAXIMA_SEG` | Tope de la espera cuando no hay trabajo (por defecto 10 s) | Opcional, no está en el Blueprint | No |
| `ENVIADOR_LOTE` | Filas por reclamo (por defecto 10, entre 1 y 500) | Opcional, no está en el Blueprint | No |
| `ENVIADOR_CONCURRENCIA` | Filas en simultáneo dentro de un lote (por defecto 5, entre 1 y 50) | Opcional, no está en el Blueprint | No |
| `ENVIADOR_CONCURRENCIA_ENVIOS` | Llamadas externas simultáneas (Telegram, Resend) de todo el lote (por defecto 10, entre 1 y 100) | Opcional, no está en el Blueprint | No |
| `GOOGLE_OAUTH_CLIENT_ID` | Cliente OAuth de Google Calendar (el mismo del dashboard-backend y del bot): con las tres variables de Google el enviador sincroniza el calendario de los turnos que cambia la web. Sin ninguna, queda sin Calendar y una fila de un negocio con Calendar conectado falla de forma visible; con algunas pero no todas, no arranca | Google Cloud Console > Credenciales | No |
| `GOOGLE_OAUTH_CLIENT_SECRET` | Secreto del cliente OAuth de Google (solo refresca tokens: no necesita `CALENDAR_OAUTH_STATE_SECRET`) | Google Cloud Console > Credenciales | Sí |
| `GOOGLE_OAUTH_REDIRECT_URI` | URL de retorno de OAuth: la misma del dashboard-backend (`<DASHBOARD_ORIGIN>/calendar/callback`) | **Depende del dominio** | No |
| `CALENDAR_OAUTH_ENTORNO` | `produccion` en Render (`desarrollo` en cualquier otro lado). Con `GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION` hace que el enviador no arranque si desarrollo y producción comparten el cliente OAuth | Se escribe a mano | No |
| `GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION` | Client ids de Google de producción, separados por comas (la misma lista que el dashboard-backend; no son secretos) | Google Cloud Console > Credenciales | No |
| `ENVIADOR_PLAZO_FILA_SEG` | Tope del envío de una fila (por defecto 300 s; tiene que alcanzar para el peor caso de un canal con reintentos) | Opcional, no está en el Blueprint | No |
| `ENVIADOR_PLAZO_APAGADO_SEG` | Espera a las filas en curso al apagarse (por defecto 20 s); `maxShutdownDelaySeconds` del Blueprint tiene que superarlo más 10 s de margen | Opcional, no está en el Blueprint | No |
| `OUTBOX_ARRIENDO_SEG` | Lo que una fila reclamada queda fuera del alcance de otra instancia (por defecto 900 s; tiene que superar el peor caso del lote) | Opcional, no está en el Blueprint | No |
| `WEB_ORIGIN` | Origen de la web de reservas, con el que se arma el enlace privado del aviso de cambio de persona: el mismo valor que en el web-backend. Opcional: sin ella se usa `https://agendemos.ar` | **Depende del dominio** | No |
| `OUTBOX_MAX_INTENTOS` | Reclamos de una fila antes de dejarla `failed` (por defecto 5, entre 2 y 20) | Opcional, no está en el Blueprint | No |

### turnos-job-purga

| Variable | Para qué | De dónde sale | Secreto |
|---|---|---|---|
| `PURGE_DATABASE_URL` | Conexión como `purge_job` (sin grants sobre tablas, solo funciones) | Pooler, rol `purge_job` | Sí |
| `PURGA_CRON` | Horario crontab UTC del monitor de cron de Sentry (`0 6 * * *`): igual al `schedule` | Fija en el Blueprint | No |
| `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `SENTRY_DSN`, `GOOGLE_OAUTH_*` | Ver "Compartidas" | | |

### turnos-job-vencimiento

| Variable | Para qué | De dónde sale | Secreto |
|---|---|---|---|
| `SCHEDULER_DATABASE_URL` | Conexión como `scheduler_job` | Pooler, rol `scheduler_job` | Sí |
| `VENCIMIENTO_CRON` | Horario crontab UTC del monitor de cron de Sentry (`*/15 * * * *`): igual al `schedule` | Fija en el Blueprint | No |
| `OUTBOX_RETENCION_DIAS` | Días que se conservan las filas ya cerradas del outbox (1 a 365, 30 por defecto) | Opcional | No |
| `SENTRY_DSN` | Ver "Compartidas" (proyecto `turnos-jobs`) | | |

El job solo vence y encola: no envía avisos ni usa credenciales de ningún canal. Los avisos los envía el servicio enviador.

### Frontends (Vercel)

Vite las incrusta en el bundle **al compilar**: son públicas, nunca llevan secretos, y cambiarlas exige un redeploy.
Se cargan en Vercel > Settings > Environment Variables (entorno Production).

**Orden con Turnstile: un frontend se publica antes que el backend que le exige la `action`.** En producción cada backend rechaza un token de Turnstile que no traiga la `action` de su formulario (`login`, `aceptar_invitacion`, `recuperar_contrasena`, `nueva_contrasena`, `pedir_codigo`, `denunciar`) y el hostname de su frontend. Un frontend viejo no declara la `action`: con el backend nuevo delante nadie podría iniciar sesión ni pedir un código. Un frontend nuevo con un backend viejo no rompe nada (el backend viejo ignora la `action`). Por eso se publica primero el frontend (Vercel) y recién después se despliega el backend (Render); lo mismo vale al revertir: primero el backend, después el frontend. Con frontends publicados que ya declaran su `action` esto está cumplido y el orden lo deciden los demás cambios (ver "Orden entre frontends y backends").

Fuera de producción (sin `RENDER`) el backend no compara hostname ni `action`: las claves de prueba de Cloudflare no devuelven el dominio ni la `action` del formulario, así que solo se verifica el token.

| Variable | Para qué | De dónde sale |
|---|---|---|
| `VITE_API_URL` | Origen del backend del frontend: `https://api.<dominio>` (dashboard), `https://admin-api.<dominio>` (admin) o `https://reservas-api.agendemos.ar` (web). Solo el origen, `https` y sin barra final ni ruta; en `web-frontend` el build de Vercel falla si falta o es inválida | **Depende del dominio** |
| `VITE_SENTRY_DSN` | DSN del proyecto `turnos-dashboard-frontend` / `turnos-admin-frontend`; vacío = Sentry apagado. `web-frontend` usa `VITE_API_URL`, esta variable y `VITE_TURNSTILE_SITE_KEY`: mientras no se cree su proyecto de Sentry (a crear), `VITE_SENTRY_DSN` se deja vacía | Sentry > Client Keys |
| `VITE_TURNSTILE_SITE_KEY` | Site key (pública) del widget de Turnstile en el login del frontend (y en aceptar invitación, en el dashboard; en el `web-frontend`, al pedir el código por email para reservar); vacía = no se carga el widget en el dashboard y el admin; el build de producción del `web-frontend` la exige y falla con un mensaje claro si falta (sin ella nadie podría pedir códigos), y en Vercel no admite una clave de prueba de Cloudflare. **Va en par con `TURNSTILE_SECRET_KEY`** del backend de ese frontend: cargar las dos a la vez, y como Vite la incrusta al compilar, hace falta redeploy del frontend | Cloudflare > Turnstile > widget (el de ese frontend) |

### Captcha: excepción de SRI

El único script de un tercero que cargan los frontends es el de Cloudflare Turnstile
(`https://challenges.cloudflare.com/turnstile/v0/api.js`), y va **sin `integrity` (SRI)**, como excepción que el dueño
del producto aceptó el 1/1/2027.
Motivo: Cloudflare lo publica en una dirección fija y lo actualiza sin aviso, y pide cargarlo desde ahí, sin copiarlo ni
cachearlo; con un hash fijo, la primera actualización bloquearía el script y con él el ingreso al panel y el pedido del
código. Lo que acota el riesgo: la CSP de los `vercel.json` solo admite scripts propios y de `challenges.cloudflare.com`.
Se revisa cada 90 días, junto con las claves de servicio (ver "Claves de la Auth Admin API").

### Fuera de los servicios: setup inicial

`scripts/setup_proyecto.py` corre una sola vez desde la máquina de Franco, no en Render:

| Variable | Para qué | Secreto |
|---|---|---|
| `SETUP_DATABASE_URL` | Conexión como dueño de las migraciones (`postgres`): pooler en modo sesión (puerto 5432 del host del pooler, usuario `postgres.<ref>`) o conexión directa si hay IPv6 | Sí |
| `SETUP_PASSWORD_<ROL>` (`BOT_SERVICE`, `DASHBOARD_SERVICE`, `PLATFORM_ADMIN`, `PLATFORM_ADMIN_READONLY`, `PURGE_JOB`, `SCHEDULER_JOB`, `WEB_RESERVAS`, `ENVIADOR`) | Contraseña de cada rol de login (o `--pedir-passwords`) | Sí |

## Claves de la Auth Admin API: una por servicio

Tres servicios usan la Auth Admin API de Supabase: dashboard-backend (invitar staff y cambiar el email de acceso de quien lo confirmó), admin-backend (invitar al owner
de un tenant nuevo) y job-purga (eliminar cuentas y borrar el logo del negocio en Storage). Todos leen la misma variable, `SUPABASE_SERVICE_ROLE_KEY`, pero
**cada uno con una clave secreta propia** (`sb_secret_…`), para poder revocar la de uno sin afectar a los otros. Esa
clave habilita toda la Auth Admin API (cambiar contraseñas, borrar factores MFA, generar links de login de cualquier
usuario, incluido el admin de plataforma); el riesgo del dashboard está aceptado y explicado en `ARCHITECTURE.md` §3.7.
El bot y el job de vencimiento no llevan ninguna. En `local/` se usa una sola clave para todo (es desarrollo).

**Crear una clave por servicio.** En el panel de Supabase del proyecto, en la sección de API keys, crear tres secret
keys con nombres que identifiquen al servicio (por ejemplo `dashboard-backend`, `admin-backend`, `job-purga`). Cada
valor se copia una sola vez, directo al panel de Render del servicio correspondiente (variable
`SUPABASE_SERVICE_ROLE_KEY`) o al gestor de contraseñas; nunca por chat ni en un archivo versionado. Los nombres exactos
de las pantallas pueden cambiar: si no coinciden, buscar en la documentación de Supabase "API keys" / "secret keys".

**Rotar una clave** (periódicamente, y de inmediato ante sospecha de filtración):

1. Crear en Supabase una secret key nueva para ese servicio.
2. Cargarla en `SUPABASE_SERVICE_ROLE_KEY` del servicio en el panel de Render y redeployar solo ese servicio.
3. Comprobar que lo que usa la clave funciona (invitar a un usuario de prueba; para el job, una corrida manual: que elimina las cuentas y, si el negocio tiene logo, que borra el logo en el bucket `logos`).
4. Recién entonces revocar/eliminar la clave anterior de ese servicio en Supabase. Las de los otros servicios no se tocan.

**Revisión periódica, cada 90 días** (la primera, el día del deploy; es la frecuencia que el dueño del producto decidió
el 1/1/2027 para las claves de servicio, ver [`seguridad/claves.md`](seguridad/claves.md)). Son claves de larga vida, así que además de rotarlas se
comprueba en el panel de Supabase que hay una sola por servicio, con su nombre, y se revoca la que nadie usa; que la clave
sigue cargada solo en los tres servicios de arriba; y que el riesgo aceptado del dashboard sigue siendo aceptable. Se anota
la fecha y el resultado. En la misma revisión se mira si Cloudflare ya permite usar SRI en el captcha (ver "Frontends").

Ante un compromiso confirmado del dashboard-backend: revocar su clave primero (la invitación de staff queda caída hasta
cargar una nueva) y revisar los usuarios y factores MFA recientes en Supabase Auth.

## Dominio y cookies

Las cookies de sesión son `Secure` y `SameSite=Strict`: frontend y backend tienen que ser el **mismo sitio** (mismo
dominio registrable). `*.vercel.app` y `*.onrender.com` son sitios distintos, así que **no sirven**: hace falta
dominio propio antes del primer deploy. El dominio del producto es **`agendemos.ar`** (registrado en NIC Argentina; un
dominio por producto). Los subdominios son de **un solo nivel** (`app.`, no `app.algo.`): los cubre el certificado
gratuito de Cloudflare. Su zona en Cloudflare y los registros de abajo se crean el día del deploy, con la cuenta de Franco.

| Qué | Nombre | Apunta a | Proxy de Cloudflare |
|---|---|---|---|
| web-frontend (la web de reservas, `agendemos.ar/<slug>`) | `agendemos.ar` (la raíz) | Vercel: el registro que indique Vercel para el dominio raíz (A, o CNAME aplanado) | **No** (solo DNS) |
| dashboard-frontend | `app.agendemos.ar` | Vercel (CNAME) | **No** (solo DNS) |
| admin-frontend | `admin.agendemos.ar` | Vercel (CNAME) | **No** (solo DNS) |
| dashboard-backend | `api.agendemos.ar` | Render (dominio personalizado del servicio) | Sí |
| admin-backend | `admin-api.agendemos.ar` | Render | Sí |
| web-backend | `reservas-api.agendemos.ar` | Render | Sí: la IP real del cliente llega en `CF-Connecting-IP` |
| bot | `bot.agendemos.ar` | Render (el webhook de Telegram apunta acá) | Sí |

El enviador no tiene dominio: nadie lo llama, solo se consulta su `/health` desde Render y desde el monitor externo.

Los frontends van sin proxy (Vercel ya pone su propio CDN y certificado); los backends van detrás del proxy de
Cloudflare, que es lo que permite el WAF y el rate limiting. Valores que se derivan: `DASHBOARD_ORIGIN=https://app.agendemos.ar`,
`ADMIN_ORIGIN=https://admin.agendemos.ar`, `WEB_ORIGIN=https://agendemos.ar`,
`GOOGLE_OAUTH_REDIRECT_URI=https://app.agendemos.ar/calendar/callback`, `VITE_API_URL` según la tabla. Lo que importa es
el dominio registrable común y que cada origen sea uno solo. El proxy de Cloudflare delante de los backends (WAF, rate
limiting) es un paso aparte, con su propia aprobación.

### Cloudflare: HTTPS y TLS

El mismo día en que se crean los registros, en el panel de Cloudflare, dentro de la zona `agendemos.ar`:

1. SSL/TLS > Overview: modo de cifrado **Full (strict)**. Cloudflare habla con Render por HTTPS y exige un certificado
   válido. "Flexible" deja ese tramo sin cifrar y "Full" (sin strict) acepta cualquier certificado. Activarlo después de
   que Render muestre el certificado de cada dominio como emitido; si no, el sitio responde con un error 525 o 526.
2. SSL/TLS > Edge Certificates: activar **Always Use HTTPS**.
3. En la misma pantalla, **Minimum TLS Version**: **TLS 1.2**.

Cómo comprobar (con `api.`, y repetir con `admin-api.`, `reservas-api.` y `bot.`):

Los pedidos son `GET` (`/health` no acepta `HEAD`, así que `curl -I` daría 405):

- `curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' http://api.agendemos.ar/health` imprime `301` y una
  dirección que empieza con `https://`.
- `curl -s -o /dev/null -w '%{http_code}\n' https://api.agendemos.ar/health` imprime `200` (un error de certificado da `000`).
- `curl -s -o /dev/null -w '%{http_code}\n' --tlsv1.1 --tls-max 1.1 https://api.agendemos.ar/health` imprime `000`: **falla**. Algunas versiones de `curl` ya no saben
  hablar TLS 1.1 y fallan solas: confirmar además en la pantalla del paso 3 que dice 1.2.

### Rate limiting sobre los endpoints públicos

Los endpoints de la web de reservas (`reservas-api.agendemos.ar`) son públicos y sin sesión, y el login del panel y el del
administrador y el webhook del bot también reciben tráfico de Internet, así que el límite por IP lo pone el edge de
Cloudflare además de los topes de cada servicio. Se crea el día del deploy, en Cloudflare > Security > WAF > Rate limiting
rules. La cuenta de Cloudflare es de plan Free, que admite **una sola regla** de rate limiting, con la IP como única
característica de conteo: por eso va **una regla combinada** que cubre los tres frentes.

- **Expresión** (se pega en "Edit expression"):
  `(http.host eq "reservas-api.agendemos.ar") or (http.host in {"api.agendemos.ar" "admin-api.agendemos.ar"} and starts_with(http.request.uri.path, "/auth/")) or (http.host eq "bot.agendemos.ar" and starts_with(http.request.uri.path, "/api/bot/telegram/"))`
- **Conteo:** por IP (`ip.src`, o `CF-Connecting-IP`). **Umbral inicial: 100 pedidos en 10 segundos** (el período más
  largo que admite el plan Free es 10 segundos). **Acción:** bloquear y responder 429, **durante 10 segundos** (el único
  valor de bloqueo que admite el plan Free).
- **Qué cubre:** toda la API de la web de reservas, el login y `/auth/*` del panel del negocio y del administrador (incluida
  la recuperación de contraseña) y el webhook del bot. **No cubre** el resto de la API autenticada del panel.
- **Webhook del bot:** Telegram envía desde pocas IPs; el umbral es holgado a propósito para no cortarle mensajes a
  negocios reales. Si en el piloto aparece un 429 sobre el webhook, subir el umbral antes de bajarlo.
- Los umbrales son un punto de partida: se ajustan con datos del piloto, de los que hoy no hay ninguno medido.
- Se verifica con un bucle de `curl` que supere el umbral sobre cada uno de los tres frentes y devuelva 429, y comprobando
  que el tráfico legítimo sigue pasando. Las reglas más estrictas por ruta requieren subir de plan y quedan como mejora.

El backend no confía en la IP de `CF-Connecting-IP` hasta que el acceso directo a `*.onrender.com` esté bloqueado (ver
el checklist).

### Email de contacto comercial: `hola@agendemos.ar`

La landing publica `hola@agendemos.ar` como contacto para los negocios que quieran sumarse (constante única en
`apps/web-frontend/src/contacto.ts`). **Esa casilla todavía no existe**: hay que crear su reenvío a una casilla
existente, en el primer deploy y antes de abrir la landing al público. Resend solo **envía**; para **recibir** correo en
`agendemos.ar` se usa **Cloudflare Email Routing** (decisión de Franco): reenvía `hola@` y `seguridad@` a una casilla
existente, sin crear casillas nuevas. **Previsto para el día del deploy, todavía no configurado**: en la zona de
Cloudflare, Email > Email Routing, activar el servicio (agrega los MX y el TXT de recepción), verificar la casilla de
destino y crear las dos direcciones. Compatibilidad con los registros de Resend, a confirmar ese día:

- Resend normalmente pide su SPF y MX en un subdominio de envío (no en la raíz), por lo que no pisarían los MX de
  recepción de la raíz. **A confirmar el día del deploy** con lo que muestre el panel de Resend.
- Una zona admite **un solo** registro SPF (TXT) por nombre: si el proveedor de recepción exige un `include:` en el SPF
  de la raíz, se agrega al registro existente, no se crea un segundo. **A confirmar** con el proveedor elegido.
- Los MX de recepción van en la raíz, en solo DNS (sin proxy). Se prueba enviando un correo a `hola@agendemos.ar` desde
  una casilla ajena y comprobando que llega y que el SPF/DKIM de los envíos de Resend siguen en `pass`.

La casilla de seguridad `seguridad@agendemos.ar` (donde se reportan vulnerabilidades; constante `EMAIL_SEGURIDAD` en
`apps/web-frontend/src/contacto.ts`, repetida en `SECURITY.md` y en `apps/web-frontend/public/.well-known/security.txt`)
se crea igual que `hola@`: reenvío de Cloudflare Email Routing a una casilla existente, antes de abrir la
web al público, porque `SECURITY.md` y `security.txt` la publican como canal de reporte. Se prueba igual: un mensaje
enviado a `seguridad@agendemos.ar` desde una casilla ajena tiene que llegar.

### Email: SPF y DKIM de Resend

Todos los emails del producto salen por Resend con remitente `@agendemos.ar` (`EMAIL_REMITENTE` del enviador, que solo
acepta ese dominio). Para que lleguen, el dominio se verifica en Resend (Domains > Add domain) y los registros que Resend
muestra se crean en la zona de Cloudflare, todos en modo **solo DNS** (sin proxy): el registro SPF (TXT, con
`include:` de Resend), el de DKIM (los CNAME o el TXT que indique Resend) y, si Resend lo pide, el MX del subdominio de
envío. No se copian valores de esta página: los da el panel de Resend en el momento. Se comprueba con un envío de prueba
a una casilla ajena y mirando en el encabezado del mensaje que SPF y DKIM dan `pass`. Los emails de Supabase Auth
(invitaciones y recuperación de contraseña) también salen por Resend, por el SMTP propio de "Supabase Auth" (ver esa sección), con el mismo dominio.
**Ese SMTP está a configurar** (hoy no hay una configuración documentada) y se recomienda que use una **clave de API de
Resend propia para el SMTP**, distinta de las `RESEND_API_KEY` de los servicios: así cada una se rota y se revoca por separado
sin cortar el otro flujo (ver "Rotación de las credenciales nuevas"). Esa clave se carga solo en el panel de Supabase
(Authentication > Emails > SMTP Settings), nunca en Render ni en el repo.

#### DMARC

SPF dice qué servidores pueden enviar en nombre del dominio y DKIM firma cada mensaje. DMARC le dice a la casilla que
recibe qué hacer cuando ninguno de los dos coincide, y manda informes. Sin DMARC, cualquiera puede enviar correos que
parezcan salir de `agendemos.ar`.

1. Crear en Cloudflare Email Routing el reenvío `dmarc@agendemos.ar` a una casilla existente, igual que `hola@`. Ahí
   llegan los informes (archivos adjuntos, normalmente uno por día y por proveedor de correo).
2. En Cloudflare > DNS > Records > Add record: tipo `TXT`, nombre `_dmarc`, contenido
   `v=DMARC1; p=none; rua=mailto:dmarc@agendemos.ar`. Con `p=none` no se rechaza nada: solo se informa.
3. Dos semanas después, con los envíos propios (Resend y Supabase Auth) en `dmarc=pass`, cambiar `p=none` por
   `p=quarantine` (lo dudoso va a correo no deseado) y, dos semanas más tarde sin quejas, por `p=reject`. Dejar
   `p=none` para siempre no protege de nada.

Cómo comprobar los tres (en una terminal; los nombres de los registros de Resend son los que muestra su panel):

- SPF: `nslookup -type=TXT <nombre-del-SPF-que-muestra-Resend>` devuelve un texto que empieza con `v=spf1`. En la raíz
  (`nslookup -type=TXT agendemos.ar`) puede haber **como mucho uno** que empiece así.
- DKIM: `nslookup -type=TXT <nombre-del-DKIM-que-muestra-Resend>` (o `-type=CNAME` si Resend pide un CNAME) devuelve el
  valor del panel.
- DMARC: `nslookup -type=TXT _dmarc.agendemos.ar` devuelve la línea del paso 2.
- Los tres juntos: enviar una invitación y un código de reserva a una casilla ajena, abrir el mensaje, pedir ver el
  original (en Gmail, "Mostrar original") y confirmar `spf=pass`, `dkim=pass` y `dmarc=pass`.

#### Claves de Resend: solo de envío

Son cinco claves: la `RESEND_API_KEY` de `turnos-dashboard-backend`, `turnos-admin-backend`, `turnos-web-backend` y
`turnos-enviador` (una distinta por servicio) y la del SMTP de Supabase. Cada una se crea en Resend > API Keys con el
permiso **Sending access** (no "Full access") y, si el panel lo ofrece, limitada al dominio `agendemos.ar`.
Así una clave filtrada puede enviar correo, pero no leer envíos, cambiar el dominio ni crear otras claves. Se comprueba
pidiendo algo que no sea enviar: `read -rs RESEND_KEY` (pegar la clave; no queda en el historial) y después
`curl -s https://api.resend.com/domains -H "Authorization: Bearer $RESEND_KEY"` tiene que responder un error de permiso,
no la lista de dominios. Cerrar la terminal al terminar.

### Conexión de Google Calendar

`GOOGLE_OAUTH_REDIRECT_URI` apunta a la **página del dashboard** (`https://app.<dominio>/calendar/callback`), no al
backend: esa página lee `code` y `state` de la URL y hace un `POST /calendar/callback` al dashboard-backend con la
cookie de sesión (por eso funciona con `SameSite=Strict`, sin cambiar la cookie). Solo ese POST, protegido por el
chequeo de `Origin`, completa la conexión. El `GET /calendar/callback` del backend no escribe nada ni llama a Google:
solo redirige al dashboard. El `state` va firmado, atado al usuario que inicia la conexión y es de un solo uso (un
`state` reusado o de otro usuario se rechaza como `state_invalido`).

**Conexiones guardadas antes de pedir `view_bookings`.** Migrar no retira la conexión de quien hoy no tiene ese permiso:
solo se retira cuando se le quita después. Si la base ya tiene conexiones reales, se revisan antes de desplegar y se
desconectan desde el panel las que no correspondan.

**Desconectar el calendario o borrar a un profesional.** El dashboard-backend borra la conexión de la base y, en la
misma transacción, anota la revocación en `calendar_retiros`; el enviador (que necesita la configuración de Google) la
ejecuta contra `https://oauth2.googleapis.com/revoke`. El permiso que se pide es `calendar.events` y `openid`. Si Google
no responde bien (red, 5xx u otro error distinto de 400), se reintenta hasta 10 intentos o 24 horas (un 400 se toma
como permiso ya revocado y cierra el retiro sin reintentar); agotados, el token se borra y queda una
fila `google_calendar_revocation_failed` en `audit_log`, sin el token, y un aviso en Sentry. Para cerrar ese acceso a
mano, la persona entra a su cuenta de Google > Seguridad > Aplicaciones con acceso a tu cuenta, elige la aplicación y
quita el acceso; también puede hacerlo quien administra la plataforma desde el cliente OAuth de Google.

## Supabase Auth

La configuración de Auth del proyecto hosteado tiene que coincidir con la que se prueba en local. `supabase/config.toml`
versiona la parte reproducible; el resto se carga a mano en el panel del proyecto (Authentication). Ojo con
`supabase config push`: sube también los valores locales (`site_url` y redirects de `127.0.0.1`), que en producción
serían incorrectos; si se usa, revisar el diff que muestra antes de confirmar. Lo más simple es cargar a mano y
comparar con este cuadro.

| Qué | Cómo debe quedar | Origen |
|---|---|---|
| Auth Hook `custom_access_token_hook` | Activado: Authentication > Hooks > Custom Access Token > tipo Postgres, función `public.custom_access_token_hook`. Es el que agrega al JWT `tiene_negocio`, `is_owner`, `is_platform_admin` y `has_mfa` (no el negocio: cada pedido del panel lo declara con `X-Negocio-Id` y se valida en vivo); sin él, nadie puede entrar. La función la crean las migraciones (`supabase db push`) | `config.toml` (`[auth.hook.custom_access_token]`); en el hosteado se activa a mano o con `config push` |
| Plantilla de invitación | Authentication > Emails > Invite user, asunto `Te invitaron a Turnos` y el contenido de `supabase/templates/invite.html`, que arma el enlace `{{ .SiteURL }}/invitacion#token_hash={{ .TokenHash }}&type=invite` (el token va en el fragmento, que no llega a los servidores; los mails ya enviados con `?token_hash=` siguen sirviendo; cargar esta plantilla recién con el dashboard-frontend que lee el fragmento ya desplegado). Usa `{{ .TokenHash }}` (el frontend lo canjea en `/invitacion`) y no el enlace de confirmación prearmado, para que un escáner de correos no consuma el enlace antes que la persona | `config.toml` (`[auth.email.template.invite]`) y el archivo; en el hosteado se copia a mano |
| Plantilla de recuperación de contraseña | Authentication > Emails > Reset Password, asunto `Recuperá tu contraseña de Turnos` y el contenido de `supabase/templates/recovery.html`, que arma el enlace `{{ .SiteURL }}/recuperar/nueva#token_hash={{ .TokenHash }}` (el token va en el fragmento, que no llega a los servidores). No usar `{{ .ConfirmationURL }}`: llevaría a Supabase y un escáner de correos gastaría el enlace | `config.toml` (`[auth.email.template.recovery]`) y el archivo; en el hosteado se copia a mano |
| Vida de los enlaces de email | Authentication > Providers > Email > Email OTP Expiration: 3600 segundos (vale para la invitación y para la recuperación) | `config.toml` (`[auth.email] otp_expiry`); en el hosteado, a mano |
| Site URL | `https://app.<dominio>` (el dashboard-frontend: es el host al que apunta `{{ .SiteURL }}` en la invitación y en la recuperación de contraseña, así que el enlace siempre lleva al dashboard). Nunca `localhost` | **A mano** (depende del dominio) |
| URLs de redirección permitidas | `https://app.<dominio>` y `https://admin.<dominio>`, y nada más (sin comodines abiertos ni `localhost`) | **A mano** (depende del dominio) |
| MFA TOTP | Enrolar y verificar habilitados (Authentication > Multi-Factor) | `config.toml` (`[auth.mfa.totp]`) |
| Signup | **Desactivado** (`enable_signup = false`): solo se entra por invitación. Verificar también que no haya providers sociales ni login anónimo habilitados | `config.toml` |
| Política de contraseñas | Mínimo 12 caracteres y **sin reglas de composición** (`password_requirements` vacío): las frases largas valen. La lista de contraseñas comunes la aplican los backends antes de llamar a Supabase (también en la invitación); una contraseña de más de 72 bytes se reduce de forma determinista antes de llegar a Supabase, no se rechaza | `config.toml` (`minimum_password_length`, `password_requirements`) |
| Protección de contraseñas filtradas (HaveIBeenPwned) | Activada (Authentication > Attack Protection). Depende del plan de Supabase (hoy, Pro o superior): si el plan no la ofrece, queda como riesgo aceptado hasta subir de plan | **A mano**; no se versiona |
| Rotación del refresh token y detección de reuso | Rotación activada y ventana de reuso de 10 segundos: un refresh token reusado fuera de esa ventana invalida la familia de sesiones | `config.toml` (`enable_refresh_token_rotation`, `refresh_token_reuse_interval`) |
| Duración del access token | 3600 s: cada backend recuerda en memoria las sesiones que cerró y rechaza su access token hasta `exp`; esa lista no se comparte entre réplicas (con más de una, un logout atendido por una no corta el access en las otras: el refresh sí queda revocado en Supabase) | `config.toml` (`jwt_expiry`) |
| SMTP propio | Authentication > Emails > SMTP Settings con un proveedor propio (remitente de `<dominio>`, SPF y DKIM configurados). **El SMTP por defecto de Supabase solo entrega a miembros del equipo del proyecto** y con un tope muy bajo: sin SMTP propio, las invitaciones a staff y owners de tenants y los enlaces para recuperar la contraseña nunca llegan | **A mano**; las credenciales SMTP no se versionan |
| Límite de envíos de email | Authentication > Rate Limits: el tope de emails por hora, bastante por encima del uso esperado (invitaciones y recuperaciones de todos los negocios juntos). Si se alcanza, las invitaciones fallan y quien invita puede deducir que un email ya tenía cuenta ([`seguridad/modelo-amenazas.md`](seguridad/modelo-amenazas.md), "Límites conocidos sin ratificar por el dueño") | **A mano**; el valor se fija y se anota el día del deploy |

### Duración de las sesiones y qué pasa al desplegar

| Superficie | Vence a las | Y como máximo a las |
|---|---|---|
| Web de reservas (clientes) | 14 días sin uso | 30 días desde que se creó |
| Dashboard | 12 horas sin uso | 7 días desde el ingreso |
| Admin | 30 minutos sin uso | 8 horas desde el ingreso |

El dashboard y el admin guardan en la cookie `__Host-dash_actividad` / `__Host-adm_actividad` cuándo empezó la sesión y cuándo se usó por
última vez, firmada con HMAC-SHA256 con la clave `SESION_ACTIVIDAD_CLAVE` de cada servicio (más el nombre de la cookie, así que
la de un servicio no vale en el otro). **Paso previo al deploy:** generar una clave al azar de al menos 32 caracteres por
servicio (`python -c "import secrets; print(secrets.token_urlsafe(32))"`), distinta en dashboard y admin, y cargarla en
el panel de Render antes de desplegar: en producción el servicio no arranca sin ella. Se rota cada 90 días
([`seguridad/claves.md`](seguridad/claves.md)). Rotarla corta todas las sesiones de
ese servicio (vuelven a ingresar) e invalida las cookies `dash_dispositivo` / `adm_dispositivo` (dispositivo conocido, 90 días, firmadas con la misma clave): quien entra después pierde su carril en la fila del login hasta volver a entrar con la contraseña. Una sesión vencida recibe 401 `no_autenticado`, se le borran las cookies y se cierra en Supabase. El access
token (hasta 1 hora, `jwt_expiry`) sigue siendo válido para quien lo mande como `Authorization` sin pasar por la cookie.

**Nombres de las cookies:** todas las de sesión (`__Host-dash_*`, `__Host-adm_*` y `__Host-web_sesion_*`) llevan el prefijo
`__Host-`: el navegador solo las acepta con `Secure`, `Path=/` y sin `Domain`, así que cada backend las fija en su propio
host (`api.<dominio>`, `admin-api.<dominio>`, `reservas-api.<dominio>`) y ningún otro subdominio de `<dominio>` puede
plantarlas ni pisarlas. Por eso la cookie de refresco ya no está limitada a `/auth` (el prefijo exige `Path=/`). Con
`COOKIE_SECURE=false` (solo desarrollo local sobre http) los nombres van sin prefijo.

**La cookie de actividad es obligatoria y va ligada a la sesión:** además de la firma con `SESION_ACTIVIDAD_CLAVE`, lo
firmado incluye el `session_id` que Supabase pone en el access token (el mismo durante toda la vida de la sesión, aunque
el token se renueve). Una sesión del dashboard o del admin sin la cookie (ausente, ilegible, con la firma inválida,
firmada con otra clave o **firmada para otra sesión**, aunque sea de la misma cuenta) no vale: recibe 401
`no_autenticado`, se le borran las cookies y se cierra en Supabase. Lo mismo vale para `/auth/refrescar` (compara la
cookie con la sesión que Supabase acaba de renovar, y si no coincide la cierra) y para `/auth/mfa/verificar`, también con
`Authorization` explícito. Por eso quitar la cookie, reenviar una vencida o acompañar un refresh token robado con la
cookie de otro login no reinicia los límites de arriba. Si Supabase emitiera un token sin `session_id`, la sesión no se
abre (502). Las sesiones de la web de reservas ya tenían estas duraciones desde la migración `20260103004890`.

**Límite de vida de la sesión en Supabase Auth (defensa en profundidad):** configurar en Authentication > Sessions
(depende del plan, hoy Pro o superior) un máximo de vida de la sesión (*time-box*) de **7 días** y un tiempo de
inactividad de **12 horas**, que son los topes del dashboard (el admin, más estricto, lo corta la propia app a los 30
minutos y las 8 horas). Así un refresh token robado también vence del lado de Supabase aunque no pase por la app. Si el
plan no lo ofrece, queda como riesgo aceptado hasta subir de plan; el control de la app sigue rigiendo.

Después de configurarlo: invitar a una cuenta de prueba que no sea del equipo de Supabase y comprobar que llega el correo,
que el enlace abre `/invitacion` en el dashboard y que se puede elegir contraseña y enrolar el MFA. Con esa cuenta,
probar también «Olvidé mi contraseña»: que llega el correo, que el enlace abre `/recuperar/nueva`, que pide el código
de verificación, que la contraseña nueva sirve para ingresar y que llega el aviso del cambio.

### Vías directas de Supabase Auth

Los navegadores nunca hablan con Supabase, pero su API de Auth sigue publicada para quien tenga la clave anónima, que es
pública por diseño. Por ahí no rigen los topes por IP y por email, Turnstile ni la lista de contraseñas comunes, que son
de nuestros backends. La app no usa el pedido de código (`/otp`) ni el enlace mágico, y de `PUT /user` solo usa el cambio
de contraseña (el email lo cambia con la Auth Admin API).

**El día del deploy**, con cuentas de prueba propias (una sin segundo factor y otra con él), cerrar cada vía o dejar
anotado qué se pudo hacer. Nada de esto está comprobado todavía en el proyecto hosteado.

| Vía | Cómo cerrarla | Cómo probarla |
|---|---|---|
| Código (`/otp`) y enlace mágico | Ver si el panel permite apagarlos sin apagar el ingreso con email y contraseña. Si no, en Authentication > Emails, dejar la plantilla **Magic Link** sin enlace ni código (las de invitación y recuperación no se tocan) | Pedir un código y un enlace para la cuenta de prueba: el email no tiene que traer nada con lo que ingresar. Con un email sin cuenta, no se crea ninguna |
| Cambio de email (`PUT /user`) | Activar "Secure email change" y dejar la plantilla **Change Email Address** sin enlace ni código (la app no la usa) | Con la sesión de la cuenta de prueba, pedir el cambio: el email de la cuenta no cambia. Después, cambiarlo desde el panel tiene que seguir funcionando |
| Cambio de contraseña y de otros datos (`PUT /user`) | Ver qué ofrece el panel para exigir volver a autenticarse ("Secure password change"). La app cambia la contraseña por esta misma vía: no dejarlo activado sin la prueba de la derecha | Con la opción activada, cambiar la contraseña desde el panel con una sesión de más de 24 horas y aceptar una invitación: las dos cosas tienen que funcionar |
| Cuenta con segundo factor | No hay nada que cargar | Con una sesión que solo pasó la contraseña, comprobar que no se puede cambiar ni el email ni la contraseña |

Además, anotar los límites por IP que figuran en Authentication > Rate Limits. **No activar el CAPTCHA de Supabase Auth**
sin cambiar antes el código: nuestros backends no le envían el token, así que el ingreso dejaría de funcionar. Lo que no se
pueda cerrar queda escrito en [`seguridad/modelo-amenazas.md`](seguridad/modelo-amenazas.md).

## API de datos de Supabase: esquemas expuestos

La app no usa la API de datos de Supabase (PostgREST ni GraphQL): los servicios se conectan directo a Postgres con sus roles propios. Los roles que esa API usa, `anon` (público) y `authenticated` (sesiones de Supabase Auth), **no tienen ningún privilegio** sobre `public`: ni el esquema, ni tablas, ni funciones, ni tipos, ni privilegios por defecto (PUBLIC también cuenta). Lo garantiza el pgTAP `supabase/tests/turnos_92_anon_authenticated_sin_privilegios.sql`, que recorre los esquemas de `[api] schemas` de `supabase/config.toml` y falla si aparece cualquier objeto nuevo con acceso para esos roles. Si se agrega un esquema a esa lista, se agrega también a la del pgTAP (un test de Python lo verifica).

Qué tiene que verse en el panel del proyecto hosteado (Project Settings > Data API, o API Settings > **Exposed schemas**):

- Lo mínimo es lo de `config.toml`: `public` y `graphql_public`. No se agregan otros esquemas.
- Mejor aún, dejar la lista **vacía de `public`** o desactivar la Data API, ya que nadie la usa: aunque los roles no tienen privilegios, un esquema expuesto de menos es una superficie de menos. Tocarlo no rompe nada de la app.
- `graphql_public` es administrado por Supabase (su función `graphql` conserva EXECUTE para `anon` y `authenticated` y no se puede revocar desde una migración): es la única excepción del test, y no expone datos porque esos roles no pueden leer ninguna tabla.
- Verificación manual después de cambiar algo en el panel: `curl -s "$SUPABASE_URL/rest/v1/tenants?select=id" -H "apikey: $SUPABASE_ANON_KEY"` responde error de permisos (`42501`), nunca filas.

## Bucket `logos` de Storage

El logo de cada negocio vive en el bucket `logos` de Supabase Storage (`<tenant_id>/logo-<id>.<png|jpg|webp>`, un nombre único por subida), **público de solo lectura**: cualquiera puede leer el archivo, pero subir y borrar exige la clave. Solo el dashboard-backend sube y borra el logo, y el job-purga lo borra al purgar un negocio, ambos con `SUPABASE_SERVICE_ROLE_KEY`. El web-backend arma la URL pública con `SUPABASE_URL` (no secreta) y no tiene ningún secreto de Storage: no sube, no borra ni firma nada. El bucket y la clave son requisito de la purga de un negocio con logo. **El bucket se crea (público) antes de habilitar el logo** y se prueba la lectura anónima, sin ninguna clave: `curl -sI "$SUPABASE_URL/storage/v1/object/public/logos/<tenant_id>/logo-<id>.png"` responde 200 con un logo ya subido. **No lo crea ninguna migración**: el CI levanta Supabase sin
`storage-api`, así que el esquema `storage` no existe ahí. Se crea una sola vez, el día del deploy, en el panel
(Storage > New bucket: nombre `logos`, **Public bucket encendido** (solo lectura anónima; escribir sigue exigiendo la clave), File size limit `1 MB`, Allowed MIME types
`image/png, image/jpeg, image/webp`) o con la API de Storage:

```
curl -X POST "$SUPABASE_URL/storage/v1/bucket" \
  -H "Authorization: Bearer $SUPABASE_SERVICE_ROLE_KEY" -H "Content-Type: application/json" \
  -d '{"id":"logos","name":"logos","public":true,"file_size_limit":1048576,"allowed_mime_types":["image/png","image/jpeg","image/webp"]}'
```

Sin el bucket, subir o borrar el logo responde 503 `almacenamiento_no_disponible`, y la purga de un negocio con logo no pasa a `purged` hasta que el bucket existe: el job termina con código 1 y el monitor en fallo, y reintenta en cada corrida (un 404 del objeto dentro de un bucket que existe cuenta como éxito; un 404 con el bucket inexistente, no). En el entorno local
(`scripts/local.py`) `storage-api` está omitido (`SUPABASE_OMITIDOS`), así que esos endpoints también responden 503
ahí: es esperado.

## Gastos, alertas y análisis de seguridad

### Topes y alertas de gasto

El código limita cuánto se puede pedir, pero la factura la corta cada proveedor. Antes de abrir al público, entrar a la
facturación de cada cuenta y dejar **un tope de gasto** donde exista y, si no, **una alerta por email**. Los nombres de
los menús cambian: buscar lo que dice la columna del medio. Si el plan contratado no ofrece ninguna de las dos cosas,
anotarlo y revisar la factura una vez por mes.

| Proveedor | Qué buscar en su panel | Qué se cobra de más |
|---|---|---|
| Render | Billing: "spend limit" o alertas de uso | tráfico de salida y minutos de build |
| Vercel | "Spend Management" o alertas de uso | tráfico y builds |
| Supabase | "Spend Cap" de la organización (dejarlo activado) | base, almacenamiento y tráfico por encima del plan |
| Cloudflare (R2) | Billing y Notifications: alerta de facturación o de uso de R2 | espacio y operaciones del bucket de backups |
| Resend | Usage: el límite del plan y si permite cobrar excedentes | emails enviados |
| Sentry | Subscription: presupuesto "on-demand" o "pay-as-you-go" en cero, y protección contra picos | eventos por encima del plan |
| GitHub | Billing: "Budgets" o límite de gasto de Actions | minutos y almacenamiento de artefactos |
| Google Cloud | Billing: "Budgets & alerts" (si el proyecto tiene facturación) y las cuotas de la API de Calendar | uso de APIs |
| UptimeRobot | plan contratado | nada en el plan gratuito |

Cómo comprobar: guardar una captura de cada pantalla con el tope o la alerta puestos, con la fecha, y confirmar que el
email de las alertas es una casilla que se lee.

### Reglas de alerta de Sentry

En Sentry, organización `nesso-jx`, sección Alerts, crear para **cada** proyecto (los del paso 3 del primer deploy y los
de los frontends), con aviso por email:

1. Un problema nuevo (la primera vez que aparece un error).
2. Un problema resuelto que vuelve a aparecer.
3. Un pico: más de 20 eventos en una hora (ajustar con el uso real).
4. Los dos monitores de cron (`purga-diaria-tenants` y `vencimiento-turnos`): aviso si falla o si no se ejecuta.

Además, en la configuración de cada proyecto, dejar activado el filtrado de datos sensibles ("Data Scrubbing") y
desactivado el guardado de direcciones IP. Cómo comprobar: provocar un error de prueba en cada proyecto y ver que llega
el email; abrir ese evento y confirmar que no muestra emails, teléfonos ni IP.

## Antes de una migración destructiva

Es destructiva toda migración que borre una tabla, una columna o filas (`drop`, `delete`, `truncate`), que cambie el tipo
de una columna o que reescriba datos existentes. Una migración aplicada no se deshace: **sin una copia del mismo día no
se aplica** a una base con datos.

1. Actions > "Backup externo" > Run workflow (rama `main`) y esperar a que termine en verde.
2. Comprobar en el bucket que hay un objeto nuevo `base-<fecha y hora de hoy>.dump.age` con un tamaño parecido al de los
   anteriores (no unos pocos bytes).
3. Anotar el nombre del objeto en el registro de deploys, junto a la migración.
4. Recién entonces, `supabase db push --dry-run` y `supabase db push`.

Si el backup externo todavía no está configurado, se configura primero (sección "Backup externo"). En el primer deploy,
con la base vacía, no hay nada que respaldar.

## Activar a mano en GitHub

Lo que el repo no puede activar solo:

- **Protección de `main` y análisis de seguridad.** Hoy el repo es público y la regla "Proteger main" (Settings > Rules >
  Rulesets) está activa: exige PR y los checks de tests, lint, pgTAP, integración y secretos. **No** exige todavía
  "Análisis de seguridad del código" ni "Inventario de dependencias (SBOM)": esos dos se cumplen por proceso (no se
  mergea con ninguno en rojo). Antes del primer deploy el repo pasa a privado, y en este orden:
  1. Contratar GitHub Pro. En GitHub Free un repo privado pierde la protección de ramas.
  2. Settings > General > "Change repository visibility": pasarlo a privado.
  3. Settings > Rules > Rulesets > "Proteger main": comprobar que sigue en "Active".
  4. En esa misma regla, "Require status checks to pass": agregar "Análisis de seguridad del código" y "Inventario de
     dependencias (SBOM)", con las PR abiertas ya actualizadas con `main`.
  5. Comprobar: `gh repo view --json visibility` dice `PRIVATE` y la regla lista los dos checks nuevos.
- **Inventario de dependencias (SBOM).** No hay que activar nada: cada corrida del CI deja el artefacto `sbom` (Actions >
  la corrida > Artifacts), con los paquetes de Python y de los tres frontends en formato CycloneDX. Se guarda 90 días;
  al desplegar, bajar el de esa versión y guardarlo junto al registro de deploys.

**Cómo aceptar un falso positivo.** El log del check imprime, por cada hallazgo, una línea lista para pegar en
`.github/sast-excepciones.json`: falta completar el `motivo`, que tiene que decir por qué ese caso concreto no es un
riesgo. No hay forma de excluir una carpeta o una regla entera, y los comentarios `nosemgrep` no tienen efecto. Las
reglas y la herramienta están fijadas en `.github/workflows/ci.yml` (`REGLAS_COMMIT` y `SEMGREP_IMAGEN`): se actualizan
a mano, en una PR propia.

## Checklist del día del deploy

Lo que no se resuelve en código y hay que verificar con el sistema real antes de abrir al público. Cada punto se marca
con la evidencia (salida del `curl`, captura del panel), no de memoria. Los valores y la configuración de Auth están
en "Variables de entorno por servicio" y "Supabase Auth".

**Antes de desplegar esta versión (arranque de `dashboard-backend` y `admin-backend`)**

- [ ] `SUPABASE_JWT_ISSUER` cargada a mano en el panel de Render del `dashboard-backend` y del `admin-backend` (`<SUPABASE_URL>/auth/v1`, https; no se sincroniza desde el blueprint). Sin ella los dos servicios no arrancan, y un token con otro `iss` o sin `iss` da 401.
- [ ] `CALENDAR_OAUTH_STATE_SECRET` del `dashboard-backend` revisada: en producción tiene que tener al menos 43 caracteres y no ser un patrón repetido. Si la actual es más corta (por ejemplo `token_hex(16)`), rotala antes del deploy con `python -c "import secrets; print(secrets.token_urlsafe(32))"`: con una clave más corta el servicio no arranca. Rotarla invalida solo los `state` en vuelo (conexiones de Calendar que se estaban haciendo en ese momento, de 10 minutos de vida).

**Perímetro (Cloudflare, requiere dominio propio)**

- [ ] Turnstile: los tres backends (`dashboard-backend`, `admin-backend`, `web-backend`) tienen cargada `TURNSTILE_SECRET_KEY` (obligatoria: sin ella no arrancan) y cada frontend tiene `VITE_TURNSTILE_SITE_KEY` del mismo widget. El widget de Cloudflare permite el dominio del frontend (el backend rechaza un token generado en otro dominio). Probar el login y el pedido de código en producción.

- [ ] El bucket público `logos` existe (ver "Bucket `logos` de Storage"): subir un logo desde el dashboard responde 200.
- [ ] Los registros de `api.`, `admin-api.`, `reservas-api.` y `bot.` están en modo proxy (nube naranja) y las respuestas
  traen el header `cf-ray`: `curl -s -D - -o /dev/null https://api.<dominio>/health | grep -i cf-ray`. Los de la raíz, `app.` y `admin.`
  (Vercel) y los de Resend (SPF/DKIM) están en solo DNS.
- [ ] La regla combinada de rate limiting (reservas-api, `/auth/*` de los dos paneles y webhook del bot) está creada (ver
  "Rate limiting sobre los endpoints públicos") y superar el umbral devuelve 429 en cada frente.
- [ ] El acceso directo a `*.onrender.com` está bloqueado: Cloudflare agrega un header con un valor secreto (Transform
  Rules, ver "Origen exclusivo de Cloudflare") y el servicio rechaza con 403 lo que llega sin él. Con el webhook ya
  registrado, `curl -si -X POST https://bot.<dominio>/api/bot/telegram/x` desde una IP que no es de Telegram da 403 (regla de WAF). Verificar que
  `curl -si https://<servicio>.onrender.com/<cualquier ruta salvo /health>` devuelve 403 (`/health` queda exento: Render lo consulta
  directo) en los servicios que pasan por Cloudflare (`api.`, `admin-api.`, `reservas-api.` y `bot.`). **Excepción
  explícita: `turnos-enviador`.** No tiene dominio propio ni pasa por Cloudflare, no usa la IP del cliente para nada, y
  su `/health` se consulta por su URL `onrender.com`, tanto desde Render como desde el monitor externo; ese 200 es lo
  esperado. Esto es lo que hace confiable a `LOGIN_IP_HEADER`: si se puede entrar sin pasar por Cloudflare, el header de IP
  se puede falsificar.
- [ ] `LOGIN_IP_HEADER=CF-Connecting-IP` cargada en dashboard-backend, admin-backend y web-backend (sin ella el límite por IP cuenta a
  todos juntos). Probar: los intentos fallidos desde una IP no bloquean a otra.
- [ ] Si el header de IP es `X-Forwarded-For` en vez de `CF-Connecting-IP`, `LOGIN_PROXIES_CONFIABLES` cargada con la
  cadena real: 1 detrás de Render solo, 2 si además hay Cloudflare delante. Comprobar con intentos fallidos desde dos IP
  distintas que el límite cuenta cada una por separado y que una IP falsificada en el header no evade el límite. Opcional:
  `LOGIN_LIMITE_REFRESCO` (60 por IP y ventana) si el valor por defecto no sirve para el tráfico real.
- [ ] Regla de rate limit del edge: la regla combinada única del plan Free creada y verificada (ver "Rate limiting sobre los
  endpoints públicos"): superar el umbral devuelve 429 con un bucle de `curl` en `reservas-api`, en `/auth/` de `api.` y
  `admin-api.` y en el webhook del bot, y el tráfico legítimo sigue pasando.
- [ ] Turnstile con claves reales: `TURNSTILE_SECRET_KEY` en el backend y `VITE_TURNSTILE_SITE_KEY` en Vercel del frontend
  correspondiente, **las dos a la vez** y con el redeploy del frontend. Probar el login en cada frontend. Con solo la
  secret nadie puede iniciar sesión.
- [ ] Alta de negocios en el piloto: el alta la revisa el equipo de la plataforma durante el piloto. Ningún negocio
  aparece en `agendemos.ar/<slug>` sin que se haya visto su nombre y su slug; la lista de slugs reservados es la segunda
  barrera, no la primera.
- [ ] Solo los puertos previstos abiertos: de cara a internet, 443 (y 80 solo para redirigir a HTTPS) a través de
  Cloudflare. Comprobar con un escaneo de puertos al dominio.
- [ ] **Obligatorio**: en Supabase (Project Settings > Database) activar "Enforce SSL on incoming connections" y las
  *Network Restrictions* con las IP de salida de Render (región Virginia) y la IP desde donde corre el backup (o un
  runner con IP fija). El *project ref* es público (está en la CSP de los frontends), así que sin esto el pooler acepta
  conexiones de cualquier IP y en claro. Comprobar con una captura del panel y con una conexión desde una IP ajena
  (`psql "host=<pooler> sslmode=require user=x"`), que tiene que rechazarse por red; y otra con `sslmode=disable`, que
  tiene que rechazarse por SSL.
  **Antes de activar las restricciones:** el workflow "Backup externo" corre hoy en runners de GitHub, que no tienen IP
  fija, así que con las restricciones puestas no podría conectarse. Hay que resolver desde dónde corre el backup (runner
  con IP fija u otra máquina con IP propia) y comprobarlo con una corrida en verde.

**Frontends (Vercel)**

- [ ] Los tres frontends se publicaron **antes** de desplegar los backends (ver "Frontends (Vercel)": el backend de producción exige la `action` y el hostname del widget).
- [ ] Headers verificados en vivo con curl sobre el dominio real de los tres frontends: `curl -sI https://app.<dominio>/`,
  `curl -sI https://admin.<dominio>/` y `curl -sI https://<dominio-de-la-web>/` traen `Strict-Transport-Security`
  (`max-age=31536000; includeSubDomains`), `X-Content-Type-Options: nosniff`, `X-Frame-Options`, `Referrer-Policy` y
  `Content-Security-Policy` con `base-uri 'none'`, `object-src 'none'` y `frame-ancestors 'none'`. Los headers viven solo
  en cada `vercel.json`: si un frontend se publica en otro hosting, hay que trasladarlos allí y repetir la comprobación.
- [ ] La CSP del dashboard-frontend (`apps/dashboard-frontend/vercel.json`) trae `img-src 'self' data: blob:` más el host
  del proyecto de Supabase (`https://<proyecto>.supabase.co`): `blob:` permite la vista previa del logo antes de subirlo y
  el host es de donde el bucket público `logos` sirve el logo guardado. Comprobarlo con `curl -sI https://app.<dominio>/` y,
  en el navegador, que `/apariencia` muestra el logo guardado y la vista previa de un archivo elegido, sin errores de CSP
  en la consola. Si el proyecto de Supabase cambia, se actualiza ese host. El admin-frontend no lo lleva ni lo necesita.
- [ ] La CSP de los tres frontends es estricta y está fijada por test (`src/seguridad.test.ts`), sin `unsafe-inline` ni
  `unsafe-eval`, y `connect-src` solo admite el backend de cada uno (`https://api.agendemos.ar` en el dashboard,
  `https://admin-api.agendemos.ar` en el admin, `https://reservas-api.agendemos.ar` en la web) y la ingesta de Sentry
  (`https://*.ingest.us.sentry.io`). Si el dominio de un backend cambia, se actualiza en `vercel.json` y en ese test, y se
  comprueba en la consola del navegador que el login y el envío de errores a Sentry siguen funcionando.

**Backends (Render)**

- [ ] `COOKIE_SECURE=true` y `COOKIE_SAMESITE=strict` en dashboard-backend y admin-backend (vienen fijas en el
  Blueprint: confirmar en el panel que no se pisaron) y que la cookie del refresh sale con `Secure` y `SameSite=Strict`.
- [ ] Auto-Deploy desactivado en los siete servicios (cinco web services y los dos Cron Jobs).
- [ ] Claves `sb_secret_` separadas por servicio: cada servicio que usa la Auth Admin API (dashboard-backend,
  admin-backend, job-purga) con su propia secret key de Supabase en `SUPABASE_SERVICE_ROLE_KEY`, para poder revocar una
  sin afectar a las otras; el bot y el job de vencimiento no llevan ninguna.
- [ ] Las contraseñas de los 8 roles de login son distintas, largas y están solo en el gestor de contraseñas y en el
  panel de Render.
- [ ] El enviador está desplegado y sano antes de depender de él: `turnos-enviador` en verde en Render, `/health` responde
  200 (el servicio no tiene dominio: se mira desde Render y desde el monitor) y una fila de prueba del outbox pasa de
  `pending` a `sent`. Sin el enviador, los avisos por email y los de fichas con varios canales quedan `pending`.
- [ ] `turnos-enviador` con el plazo de apagado del Blueprint (`maxShutdownDelaySeconds: 60`): un redeploy no deja filas
  a medias (las filas en curso se devuelven a `pending`).
- [ ] `reservas-api.<dominio>`: `GET /health` responde 200, el origen `WEB_ORIGIN` es exactamente `https://agendemos.ar`
  (sin barra) y un pedido desde otro origen no recibe cabeceras de CORS.
- [ ] Los servicios instalan desde `requirements.lock` (ver "Lock de dependencias", donde también está cómo
  regenerarlo); `requirements-dev.lock` es solo del CI y del desarrollo local.

**Auditoría de dependencias**

- `.github/workflows/auditoria-dependencias.yml` audita los locks de Python (`pip-audit`) y los de npm (`npm audit`) en cada PR y una vez por semana. Bloquean las vulnerabilidades altas y críticas (en Python, todas) que no tengan una excepción vigente en `.github/auditoria-excepciones.json`.
- Cada excepción exige `id`, `motivo` y `vence` (YYYY-MM-DD, hasta 90 días adelante). Al vencer, el job falla: se sube la versión afectada (lo preferible), o se renueva con el motivo actualizado, o se quita.
- Excepción vigente: CVE-2026-137940 (GHSA-rr9w-vmjp-9cg9) de Pillow, sin arreglo publicado, que afecta solo a `PIL.ImageMath`. El repo usa solo `Image` e `ImageOps` para el logo y `tests/test_pillow_sin_imagemath.py` falla si algún código importa `ImageMath`. Vence el 2027-03-15: al renovarla, se revisa antes si Pillow ya publicó el arreglo.
- `.github/workflows/scorecard.yml` corre OpenSSF Scorecard cada semana; el informe queda como artefacto de la corrida (se ve en Actions).
- Instalación sin scripts: los frontends usan `npm ci --ignore-scripts`. Los únicos paquetes con script de instalación en los lockfiles son `esbuild` (trae su binario como paquete opcional por plataforma; el script solo lo valida) y `fsevents` (solo macOS, no se instala en Linux). Con la opción, lint, typecheck, tests y build de los tres frontends pasan; `tests/test_auditoria_dependencias.py` falla si aparece otro paquete con script de instalación sin revisar.
- Cuarentena de versiones: `cooldown` de 7 días en `dependabot.yml` (las actualizaciones de seguridad no esperan) y `min-release-age=7` en el `.npmrc` de cada frontend (npm 11.10 o superior; las anteriores lo ignoran).

**Supabase**

- [ ] Configuración de Auth del proyecto hosteado cargada y verificada según "Supabase Auth" (Auth Hook, plantilla de
  invitación, Site URL y redirects, MFA, signup desactivado, contraseñas, reuso de refresh token).
- [ ] Vías directas de Auth cerradas o probadas, con el resultado anotado (ver "Vías directas de Supabase Auth").
- [ ] SMTP propio configurado y una invitación de prueba recibida por una cuenta ajena al equipo.
- [ ] El bucket `logos` existe y es público de solo lectura: un logo subido desde el dashboard se lee **sin clave**
  (`curl -sI` a la URL pública responde 200) y sin la clave no se puede escribir ni borrar.
- [ ] Las migraciones nuevas se aplicaron en orden (ver el paso 1 del primer deploy) y `supabase db push --dry-run` ya
  no lista pendientes. Después del primer deploy, cada una lleva un número mayor que la última aplicada en producción.
- [ ] Límite de envíos de email de Supabase Auth fijado por encima del uso esperado y anotado.

**Email (Resend)**

- [ ] El dominio `agendemos.ar` figura como verificado en Resend, con SPF y DKIM en `pass` en un mensaje real de prueba
  recibido por una casilla ajena. Cada `RESEND_API_KEY` (una distinta por servicio) está solo en el panel de Render de
  `turnos-dashboard-backend`, `turnos-admin-backend`, `turnos-web-backend` y `turnos-enviador`.
- [ ] La casilla `hola@agendemos.ar` (o su reenvío) está creada y un mensaje enviado desde una casilla ajena llega; los
  MX de recepción de la raíz no rompen el SPF ni el DKIM de Resend (a confirmar el día del deploy). En la landing, el
  botón "Sumar mi negocio" y el email escrito debajo abren el cliente de correo con esa dirección.
- [ ] La casilla `seguridad@agendemos.ar` (o su reenvío) está creada, como `hola@`, y un mensaje enviado desde una
  casilla ajena llega (es el canal de reporte de `SECURITY.md` y de `/.well-known/security.txt`).

**Bot de Telegram**

- [ ] "Allow Groups" apagado en BotFather (`/mybots` > bot > Bot Settings > Allow Groups), para que no se pueda agregar el
  bot a grupos.
- [ ] El webhook apunta a `https://bot.<dominio>/api/bot/telegram/<webhook_key>` con `secret_token` (paso 14 del primer
  deploy; si hay negocios con un secreto de menos de 64 caracteres, antes se corre
  `scripts/rotar_secretos_webhook.py`) y `getWebhookInfo` no muestra errores.

**Limpieza de variables viejas**

- [ ] `CALENDAR_OAUTH_STATE_SECRET` borrada a mano de Render en `turnos-bot` y en `turnos-job-purga`, si alguna vez se cargó ahí: solo la usa el dashboard-backend y en esos dos servicios no tiene ningún uso.

**Monitoreo**

- [ ] Monitor de `GET /health` (UptimeRobot, alerta por email) en todos los servicios web (todos Starter: bot, dashboard-backend, admin-backend, web-backend y enviador). Probado que la alerta llega.
- [ ] Sentry recibe un error de prueba de cada proyecto y el monitor de cron de la purga queda creado.
- [ ] El plan de Sentry admite el segundo monitor de cron (`vencimiento-turnos`, junto al de la purga) y queda creado.
  `VENCIMIENTO_CRON` en el job de vencimiento es igual al `schedule` de `render.yaml` (`*/15 * * * *`); si se cambia uno,
  se cambia el otro.

**Correo, HTTPS, gastos y backup (comprobaciones de las secciones de arriba)**

- [ ] `nslookup -type=TXT _dmarc.agendemos.ar` devuelve el registro DMARC y un mensaje real da `spf=pass`, `dkim=pass` y
  `dmarc=pass`.
- [ ] Las cinco claves de Resend (las de los cuatro servicios y la del SMTP de Supabase) son de **Sending access** y pedir la lista de dominios falla.
- [ ] Cloudflare en **Full (strict)**, con Always Use HTTPS y TLS mínimo 1.2, comprobado con `curl`.
- [ ] Cada proveedor con tope de gasto o alerta por email, con captura fechada.
- [ ] Reglas de alerta de Sentry creadas y un error de prueba recibido por email.
- [ ] Intentar borrar un backup con el token del workflow falla (regla de bloqueo del bucket).

**Cuentas de los proveedores**

- [ ] Segundo factor activado y comprobado en la cuenta de Franco de cada proveedor: Render, Vercel, Cloudflare, Supabase, GitHub, Resend, Sentry, UptimeRobot y Google Cloud (Security o Account settings de cada uno; entrar en una ventana privada y confirmar que pide el segundo código). Los códigos de recuperación quedan en el gestor de contraseñas. Hasta hacerlo, esto es lo previsto, no un hecho.

**Backup externo**

- [ ] El workflow "Backup externo" está hoy **deshabilitado**. Environment `backup` creado (solo `main`), rol `backup_dump` creado, secrets `BACKUP_*` cargados en el environment, workflow habilitado
  (`gh workflow enable "Backup externo"`), reglas de bloqueo ("Bucket lock") y de ciclo de vida de 30 días activas en el bucket de R2 y una corrida
  manual en verde con su objeto cifrado en el bucket (ver "Backup externo"). Restauración de prueba hecha. Todo esto
  **antes de abrir a clientes**.

## Primer deploy, paso a paso

Requisitos: dominio `agendemos.ar` con su zona en Cloudflare; cuentas de Render, Vercel, Sentry y Resend listas; CLI de
Supabase con sesión (`supabase login`). El orden importa: cada paso depende de los anteriores.

1. **Migraciones en producción.** `supabase link --project-ref <ref-del-proyecto>` y, antes de aplicar nada,
   `supabase db push --dry-run` para ver qué va a aplicar (pide la contraseña de la base; no se escribe en archivos). Tres
   migraciones están numeradas **antes** de otras que ya existen en el historial: `20260103004000`, `20260103004100` y
   `20260103004350`. La CLI rechaza por defecto aplicar una migración local anterior a la última ya aplicada en la base
   remota ("Found local migration files to be inserted before the last migration on remote database"). Si el dry-run las
   rechaza, se repite con `supabase db push --dry-run --include-all` y, si lista exactamente las pendientes esperadas,
   se aplica con `supabase db push --include-all`. En una base nueva (todo pendiente) basta `supabase db push`. **El
   cambio de `purge_tenant_data` y el job de purga se despliegan juntos**: la versión vieja del job no entiende la
   respuesta nueva de la función, así que la migración y el redeploy de `turnos-job-purga` van en la misma ventana y sin
   una purga en el medio (en el primer deploy no hay versión vieja: el job nace con la versión nueva).
   **La migración `20260103004600` borra las columnas `channel` y `channel_user_id` de `end_customers`** (el
   canal vive solo en `canales_cliente`), la función `reclamar_avisos_telegram` y el trigger que copiaba el canal, y no se
   puede deshacer: antes se hace un backup. Aborta sin borrar nada, con la cantidad de fichas afectadas, si alguna ficha
   con canal viejo no tiene su fila en `canales_cliente`. `supabase db push` aplica **todas** las pendientes juntas, y el
   código nuevo necesita las anteriores, así que hay dos casos:
   - **Primer deploy, base vacía.** No hay datos ni servicios viejos: se aplican todas con `supabase db push` **antes**
     de desplegar el código, y la verificación de esta migración no encuentra nada que perder.
   - **Base con datos y servicios viejos corriendo.** Hay que aplicar primero todas las anteriores a esta, desplegar el
     código nuevo (ya no lee las columnas) y recién después aplicar esta. La CLI no tiene un parámetro para parar en una
     migración concreta (a confirmar con `supabase db push --help` de la versión instalada), así que el procedimiento es:
     desde un checkout del commit anterior al merge de esta migración (que no tiene el archivo `20260103004600`) correr
     `supabase db push --dry-run` y después `supabase db push`; desplegar los servicios; y, desde `main` ya con la
     migración, `supabase db push --dry-run` (debe listar `20260103004600` y las posteriores) y `supabase db push`.
2. **Cuenta del dueño y setup.** Crear en Supabase (Authentication > Users) la cuenta del primer administrador de la
   plataforma, y correr, con las contraseñas de los 8 roles generadas al azar en el gestor de contraseñas:
   `SETUP_DATABASE_URL=<...> python scripts/setup_proyecto.py --email <email> --pedir-passwords`. Inserta el primer
   `platform_admins`, siembra la clave `channel_user_hmac_key` en el Vault (si ya existe no la rota) y asigna las
   contraseñas de `bot_service`, `dashboard_service`, `platform_admin`, `platform_admin_readonly`, `purge_job`,
   `scheduler_job`, `web_reservas` y `enviador`. Con esas contraseñas se arman las cadenas de conexión del pooler.
3. **Sentry.** Tener a mano los DSN de los proyectos de la organización `nesso-jx`: `turnos-bot`,
   `turnos-dashboard-backend`, `turnos-admin-backend`, `turnos-web-backend`, `turnos-jobs` y `turnos-enviador` (a crear).
4. **Bucket `logos` de Storage, público.** Crearlo (ver "Bucket `logos` de Storage") **antes de habilitar el logo** en
   cualquier negocio, y probar la lectura anónima con `curl`.
5. **Resend.** Crear la cuenta, agregar el dominio `agendemos.ar`, cargar en Cloudflare (solo DNS) los registros SPF y DKIM
   que muestra el panel y esperar a que figure verificado (ver "Email: SPF y DKIM de Resend"). Generar cuatro claves de
   API solo de envío, una para cada servicio que envía (dashboard-backend, admin-backend, web-backend y enviador; las
   carga Franco en el panel de Render, nunca por chat). Si se va a usar Resend para las invitaciones de Supabase Auth, generar **otra** clave para ese SMTP y cargarla solo en el panel de Supabase.
   **Casilla de contacto.** Crear con Cloudflare Email Routing el reenvío de `hola@agendemos.ar` a una casilla existente (ver "Email de contacto
   comercial") y comprobar que recibe un mensaje de prueba, sin romper los registros de Resend. Hacer lo mismo con
   `seguridad@agendemos.ar` (casilla de reporte de vulnerabilidades): crearla o reenviarla y probarla con un mensaje
   desde una casilla ajena.
6. **Render.** New > Blueprint, repo `turnos-saas`, rama `main`: crea los 5 web services y los 2 Cron Jobs. Render pide
   cada variable `sync: false`; se cargan con las tablas de arriba (las que dependen del dominio, con el dominio ya
   decidido). Confirmar que todos los servicios quedaron con Auto-Deploy desactivado. El primer build se dispara al
   crear el Blueprint; las siguientes veces, a mano.
7. **El enviador, sano antes de depender de él.** Antes de abrir la web al público, esperar a que `turnos-enviador`
   termine su deploy, comprobar que `/health` responde 200 y que procesa una fila de prueba. Sin el enviador desplegado,
   los avisos por email y los de las fichas con varios canales quedan `pending` y nadie los envía.
8. **Dominios de los backends.** En cada servicio de Render con dominio (`api.`, `admin-api.`, `reservas-api.`, `bot.`),
   agregar su dominio personalizado y crear el CNAME en Cloudflare que Render indica (verificación y certificado).
9. **Vercel.** Un proyecto por frontend (Root Directory `apps/dashboard-frontend`, `apps/admin-frontend` y `apps/web-frontend`; el resto
   viene de `vercel.json`). En dashboard, admin y web: cargar `VITE_API_URL`, `VITE_SENTRY_DSN` y `VITE_TURNSTILE_SITE_KEY` y asignar el dominio
   (`app.` / `admin.`). En `web-frontend`: `VITE_API_URL=https://reservas-api.agendemos.ar` (obligatoria), `VITE_SENTRY_DSN` (opcional) y el dominio raíz `agendemos.ar`. Después, el
   primer deploy a producción de cada uno (`vercel deploy --prod` o desde el panel: el deploy al push está desactivado).
   `web-frontend` todavía no se desplegó.
10. **Cloudflare DNS y perímetro.** Los registros de los frontends y los de Resend en "solo DNS" (sin proxy); los de los
    backends, con proxy. La regla de rate limiting combinada (reservas-api, `/auth/*` de los paneles y webhook del bot) y el
    bloqueo del acceso directo a `*.onrender.com` según el checklist.
11. **Google OAuth.** Registrar `GOOGLE_OAUTH_REDIRECT_URI` como URI de redirección autorizada en el cliente OAuth. Un cliente OAuth por entorno (tipo "Aplicación web"): el de producción lleva como única URI de redirección autorizada la `GOOGLE_OAUTH_REDIRECT_URI` exacta (https, sin comodines) y el de desarrollo, la suya de `localhost`. Cargar `CALENDAR_OAUTH_ENTORNO=produccion` y `GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION=<client id de producción>` en los cuatro servicios; si desarrollo reutiliza el cliente de producción, el servicio no arranca.
12. **Comprobar.** `GET https://api.<dominio>/health`, `https://admin-api.<dominio>/health`,
    `https://reservas-api.<dominio>/health` y `https://bot.<dominio>/health` responden 200. Iniciar sesión en cada
    frontend. Disparar a mano un Cron Job de cada tipo desde Render y ver que termina en verde.
13. **CSP del dashboard-frontend.** Verificar que la CSP ya trae `blob:` en `img-src` (vista previa del logo) y que
    `connect-src` apunta al dominio real del backend (ver el checklist).
14. **Webhook de Telegram** (una vez por tenant, después de cargar su integración desde el panel admin, que genera el
    `webhook_key` y guarda `bot_token` y `webhook_secret` en el Vault). Desde una terminal, sin dejar el token en el
    historial:
    `read -rs BOT_TOKEN` y `read -rs WEBHOOK_SECRET`, y luego
    `curl -sS "https://api.telegram.org/bot${BOT_TOKEN}/setWebhook" --data-urlencode "url=https://bot.<dominio>/api/bot/telegram/<webhook_key>" --data-urlencode "secret_token=${WEBHOOK_SECRET}"`.
    Verificar con `getWebhookInfo`.

    **Secretos de webhook de menos de 64 caracteres.** El bot responde 401 si el `webhook_secret` guardado tiene menos
    de 64 caracteres, y la carga del panel solo acepta de 64 a 256. Un negocio cargado antes de ese mínimo tiene su bot
    sin recibir nada. En lugar de registrar a mano el webhook de esos negocios, correr una vez, desde la raíz del repo y
    con el entorno del proyecto instalado, `scripts/rotar_secretos_webhook.py`:

    - Variables de entorno (nunca por argumento; el valor no pasa por el chat): `ROTAR_WEBHOOK_ADMIN_URL` (cadena de
      conexión del rol `platform_admin`) y `ROTAR_WEBHOOK_BOT_URL` (la del rol `bot_service`, que es el único con
      permiso para leer el secreto vigente de cada negocio). Usar la cadena del pooler, igual que los servicios, con `?sslmode=verify-full&sslrootcert=config/supabase-ca.crt`: el
      script se niega a conectar sin eso (ver "TLS en la conexión a la base").
    - Simulación primero: `python scripts/rotar_secretos_webhook.py --url-bot https://bot.<dominio>` lista cada negocio
      afectado con el largo de su secreto y no cambia nada. Con cero negocios afectados termina con éxito y no hay nada
      más que hacer.
    - Aplicar: el mismo comando con `--aplicar`. Para cada negocio genera un secreto aleatorio de 86 caracteres, lo guarda
      en el Vault y registra el webhook con `setWebhook` (`url` y `secret_token`). Si Telegram falla, el secreto anterior
      queda como estaba y el negocio figura como fallido; los demás siguen. Un negocio por vez, con un candado que evita
      que dos corridas rotén el mismo.
    - Es idempotente: no vuelve a tocar a quien ya tiene 64 o más, así que ante un fallo se corrige la causa (token
      revocado, Telegram caído) y se vuelve a correr el mismo comando. Código de salida 0 sin fallas, 1 si alguno falló,
      2 por un error de uso o de configuración.
    - La salida (JSON en stdout) trae cantidades y, por negocio, el id, el largo anterior y el motivo del fallo; nunca el
      secreto anterior, el nuevo ni el token del bot.
    - Después, `getWebhookInfo` de cada bot rotado no debe mostrar errores, y un mensaje de prueba al bot debe responder.
    - **Si `setWebhook` tiene éxito pero falla el `COMMIT` de la rotación** (la conexión se cae justo después de que
      Telegram aceptó el secreto nuevo): Telegram queda con el secreto nuevo y la base con el viejo, así que el bot
      responde 401 a cada update de ese negocio hasta que se repita la rotación. El negocio figura como fallido en la
      salida y el código de salida es 1. Se resuelve volviendo a correr el mismo comando con `--aplicar`: como el
      secreto guardado sigue siendo el corto, el script lo rota de nuevo (genera otro secreto, lo guarda y llama a
      `setWebhook` otra vez), y Telegram y la base vuelven a coincidir. Telegram reintenta durante un tiempo
      las entregas rechazadas, pero las que venzan antes de esa corrida se pierden. Si el comando sigue
      fallando, revisar la conexión a la base y que el token del bot siga vigente, y verificar con `getWebhookInfo`.
15. **Monitores.** UptimeRobot: un monitor HTTP sobre `/health` (alerta por email) en cada servicio web (todos Starter): bot, dashboard-backend,
    admin-backend, web-backend y enviador (éste se consulta por su URL de Render, sin dominio propio). Sentry: el monitor de
    cron `purga-diaria-tenants` se crea solo en la primera corrida de la purga (el job lo declara en su check-in); lo
    mismo el de `vencimiento-turnos` (cada 15 minutos). Revisar antes que el plan de Sentry permita el segundo monitor.
    Render: confirmar que las notificaciones de fallo de ejecución de los Cron Jobs llegan por email.
16. **Backup externo (antes de abrir a clientes).** El workflow "Backup externo" está deshabilitado hasta este paso. Hacer el
    alta de la sección "Backup externo" (bucket de R2, claves de age, reglas de bloqueo y de ciclo de vida de 30 días), crear el environment `backup` y el rol `backup_dump`, cargar los secrets `BACKUP_*`
    en el environment con `gh secret set --env backup`, habilitarlo con `gh workflow enable "Backup externo"`, correrlo a mano (Actions > Backup
    externo > Run workflow) y comprobar que termina en verde y que hay un objeto cifrado en el bucket. No se abre a
    clientes sin esta copia comprobada.

## Rotación de las credenciales nuevas

Cada cuánto se cambia cada una está en [`seguridad/claves.md`](seguridad/claves.md): las claves de servicio, cada 90
días.

No todas se rotan igual. Las claves de API (Resend) y las de Turnstile permiten crear la nueva, cargarla, comprobar y
recién después revocar la anterior. **Las contraseñas de los roles de base de datos no**: no hay dos contraseñas
vigentes a la vez. Ningún valor pasa por el chat ni se versiona.

### Contraseñas de `web_reservas` y `enviador` (con corte)

`scripts/setup_proyecto.py` asigna la contraseña con `alter role ... with password`: **la anterior deja de valer en el
acto**. Desde ese momento las conexiones nuevas con la cadena vieja fallan, hasta que la variable del servicio en Render
tenga la cadena nueva y el servicio se haya redeployado. Las conexiones que el pool ya tenía abiertas pueden seguir
funcionando un rato, pero no se cuenta con eso. El script necesita `SETUP_DATABASE_URL` (la conexión del dueño de las
migraciones) y el `--email` **del administrador de plataforma ya cargado** (el mismo del primer deploy). No se usa el de otra
persona: el script inserta esa cuenta en `platform_admins` si todavía no está, así que con el email de otra persona le
daría administración de la plataforma.

Durante la ventana de corte el web-backend responde 503 y el enviador no reclama filas (quedan
`pending` y se retoman solas al volver). Para acortarla:

1. Generar la contraseña nueva en el gestor de contraseñas y armar de antemano la cadena de conexión completa.
2. Elegir un horario de poco tráfico y tener abierto el panel de Render del servicio, en la pantalla de la variable.
3. Correr `SETUP_DATABASE_URL=<...> python scripts/setup_proyecto.py --email <email> --pedir-passwords` contestando solo
   la de ese rol (vacío = no cambiar).
4. Sin demora, pegar la cadena nueva en `WEB_DATABASE_URL` o `ENVIADOR_DATABASE_URL` y guardar (Render redeploya al
   guardar el cambio de una variable; si no lo hiciera, disparar el deploy a mano). La ventana dura desde el paso 3
   hasta que el deploy nuevo responde `/health` 200; es de minutos.
5. Comprobar `/health` y, en el web-backend, la página de un negocio; en el enviador, una fila del outbox que pasa de
   `pending` a `sent`.

Las contraseñas de los demás roles se rotan igual y con el mismo corte en su servicio.

### Claves de API (sin corte)

| Credencial | Dónde vive | Cómo se rota |
|---|---|---|
| `RESEND_API_KEY` de `turnos-dashboard-backend`, `turnos-admin-backend`, `turnos-web-backend` y `turnos-enviador` | Panel de Render de cada uno (una clave distinta por servicio) | Crear una clave nueva **solo de envío** en Resend, cargarla en Render, redeployar solo ese servicio, comprobar un envío de prueba (dashboard: el enlace para confirmar un email nuevo; admin: el aviso de alta de un factor; web: el código de acceso; enviador: un aviso) y recién entonces revocar la anterior en Resend. No toca el SMTP de Supabase si éste usa su propia clave |
| Clave de Resend del SMTP de Supabase (a configurar; recomendada propia, solo de envío) | Panel de Supabase (Authentication > Emails > SMTP Settings) | Crear otra clave en Resend, cambiarla en Supabase, invitar a una cuenta de prueba y comprobar que llega, y recién entonces revocar la anterior. **Si en cambio se decide reutilizar una de esas claves, Supabase entra en su rotación**: hay que actualizar también el SMTP de Supabase antes de revocar la anterior, o las invitaciones dejan de salir |
| `WEB_CLAVE_HMAC` | Panel de Render del web-backend | Con corte breve: al cambiarla, los códigos pendientes dejan de valer (la persona pide otro). Cargar la nueva, redeployar el servicio y comprobar que un código nuevo se pide y se canjea. No hay dos claves vigentes a la vez |
| Claves de Turnstile | `TURNSTILE_SECRET_KEY` en el backend (hoy en el web-backend, el dashboard-backend y el admin-backend) y la site key pública del frontend de ese widget en Vercel (`VITE_TURNSTILE_SITE_KEY`, también en el `web-frontend`) | Se rotan **en par** (ver "Frontends"). Mientras backend y frontend no tengan el mismo widget el flujo protegido falla (el login, o el pedido del código en la web), así que se prepara todo y se hace de una vez; **a confirmar en el panel de Cloudflare** si la secret anterior sigue vigente un tiempo tras rotarla. Cargar la secret en el backend, la site key en Vercel, redeploy del frontend y probar el flujo que protege |

La clave de la Auth Admin API sigue el procedimiento de su sección. Ante la sospecha de filtración de cualquiera de ellas,
se rota de inmediato sin esperar al calendario.

## Desplegar y revertir

- **Desplegar una versión:** merge a `main` (PR con CI en verde) y, recién después, deploy manual: Render > servicio >
  Manual Deploy > "Deploy latest commit" (o `render deploys create <service-id>`); Vercel: `vercel deploy --prod` o
  Redeploy desde el panel. Las migraciones van antes que el código que las necesita (`supabase db push`). Desde que exista
  la base de producción, **toda migración nueva lleva un número mayor que la última aplicada ahí** (se ve con
  `supabase migration list`): si una rama trae uno menor, se renumera antes de integrarla. Un cambio de `purge_tenant_data` y el
  redeploy de `turnos-job-purga` van juntos, en la misma ventana. El enviador se redeploya sin cortar filas: se apaga
  ordenadamente y las filas en curso se devuelven a `pending`.
  **Token de reclamo del outbox** (migración `20260103005230`): la migración solo agrega funciones y deja las anteriores
  (`complete_notification_outbox` y `registrar_entrega_outbox`, sin token) con su EXECUTE para el enviador, así que el
  enviador anterior sigue funcionando entre la migración y su redeploy. Orden: migración, redeploy del enviador y,
  con el enviador nuevo ya sano, una migración posterior de limpieza que le quite ese EXECUTE al enviador y elimine
  `registrar_entrega_outbox`. Hasta esa limpieza, el rol `enviador` conserva esas dos vías sin token.
- **Revertir:** Render > servicio > Events/Deploys > "Rollback" al deploy anterior; Vercel > Deployments > "Promote to
  Production" sobre el anterior. Una migración ya aplicada no se revierte sola: se corrige con otra migración.

### Orden entre frontends y backends

Vercel y Render se despliegan por separado, así que entre uno y otro conviven una versión nueva y una anterior. **En el
primer deploy no importa:** se sigue "Primer deploy, paso a paso" y todavía no hay nadie usando el sistema. Después, el
orden depende de lo que traiga la versión respecto de la publicada:

| Qué trae la versión | Primero | Qué pasa en la ventana si se hace al revés |
|---|---|---|
| El panel usa un campo o una ruta nueva del backend | Render | Esa función del panel falla o queda apagada hasta desplegar el backend |
| El backend exige del panel algo que el anterior no manda (un campo obligatorio) | Vercel | El panel anterior recibe un rechazo en esa función hasta publicar el nuevo |
| El backend exige una `action` de Turnstile que el frontend anterior no declara | Vercel | Nadie puede ingresar ni pedir un código hasta publicar el frontend |
| El tope del logo baja a 2048 px y el panel pasa a achicar | Vercel | Subir un logo de 2049 a 4096 px da "El servidor no pudo procesar la imagen" y no se guarda nada; el resto anda |

**Si una versión trae cambios que piden órdenes opuestos, no hay forma de cumplirlos todos.** Se decide por el daño: la
`action` de Turnstile manda sobre el resto (deja a todos afuera); si no está en juego, primero Render, y se acepta que la
función que queda en falta (por ejemplo, subir un logo grande) falle hasta publicar en Vercel, minutos después. Los dos
despliegues se hacen seguidos y con poco tráfico. Una pestaña que ya estaba abierta sigue con el panel anterior hasta
recargarse.

Antes de desplegar, mirar qué cambió desde la versión publicada (las descripciones de los PR dicen cuándo piden un orden).

### Procedimiento de rollback

1. **Render** (cada servicio por separado): panel > servicio > Events/Deploys > el deploy anterior que estaba sano >
   "Rollback". Por CLI: `render deploys list <service-id>` para ubicarlo y `render deploys rollback <service-id>`.
2. **Vercel** (cada frontend): panel > Deployments > el deploy de producción anterior > "Promote to Production". Por
   CLI: `vercel rollback`.
3. Verificar el arranque del servicio revertido (sección "Verificación de arranque") y anotar el rollback en el registro.
4. Si el deploy fallido incluía una migración, no se deshace: se corrige con una migración nueva antes de volver a
   desplegar el código.

### Registro de deploys

Cada deploy y cada rollback se anota en un registro único (un issue fijado del repo, o un archivo en el gestor de
documentos del equipo) con: fecha y hora, servicio, commit desplegado, deploy anterior (al que se vuelve si hay
rollback), quién lo ejecutó, migraciones aplicadas y resultado de la verificación de arranque. Los historiales de
Render (Events/Deploys) y Vercel (Deployments) son la fuente de los datos; el registro propio conserva el contexto y
el motivo de cada reversión.


## Backup externo

**Estado actual: el workflow está deshabilitado** (fallaba todas las noches porque todavía no está configurado el
almacenamiento) y no hay ninguna copia externa hasta que se complete el alta de abajo, antes de abrir a clientes.
Si la base se pierde y no hay ningún respaldo utilizable, ver
[el runbook de incidentes](seguridad/runbook-incidentes.md#sin-ningún-respaldo-utilizable).

Además de los backups de Supabase (§3.7 de `ARCHITECTURE.md`), el workflow `.github/workflows/backup.yml`, una vez
habilitado, saca todas las
noches (05:17 UTC; también se puede lanzar a mano desde Actions) un `pg_dump` de la base, lo **cifra con age** dentro del
runner y sube solo el archivo cifrado a un bucket de Cloudflare R2 (API compatible con S3) que es propio, fuera de
Supabase. El dump nunca toca el disco sin cifrar y no se guarda como artefacto del workflow. Usa el cliente de Postgres
17 (la versión del proyecto), `--no-owner --no-privileges` y `--exclude-schema=vault`.

**Los secretos de Vault no se recuperan con este backup**: el esquema `vault` se excluye a propósito (las credenciales
de `tenant_integrations` no deben salir de Supabase ni quedar en otro lado). Tras restaurar en una base nueva, las
credenciales de integraciones se vuelven a cargar y la clave HMAC se regenera con `scripts/setup_proyecto.py`.

### Secrets del environment `backup` (nombres; los valores los carga quien administra el repo)

Los seis secrets viven en un **environment** de GitHub llamado `backup`, no entre los secrets del repositorio: un
secret de repositorio lo puede leer cualquier workflow de cualquier rama (con el repo público, un paso agregado en una
rama que lo imprima codificado lo expone), mientras que los de un environment con restricción de ramas solo los recibe
una corrida de `main`. El job de `backup.yml` declara `environment: backup`; `.github/scripts/politica_workflows.py`
(corrido por el CI) falla si otro workflow menciona `secrets.BACKUP_*` o si un job los usa sin ese environment.

| Secret | Qué es |
|---|---|
| `BACKUP_DATABASE_URL` | Conexión a la base para el dump con el rol propio `backup_dump` (ver "Rol de dump"): pooler de Supabase en **modo sesión** (puerto 5432, usuario `backup_dump.<ref>`; los runners de GitHub no tienen IPv6, así que la conexión directa no sirve). **Nunca `postgres`**. La URL lleva `?sslmode=verify-full&sslrootcert=config/supabase-ca.crt` (sin eso el backup aborta). No usar el pooler en modo transacción (6543): `pg_dump` falla ahí |
| `BACKUP_AGE_PUBLIC_KEY` | Clave **pública** de age (`age1...`). La privada la guarda solo quien restaura, fuera del repo y de GitHub; el script rechaza cualquier valor que no empiece con `age1` |
| `BACKUP_BUCKET` | Nombre del bucket de R2 |
| `BACKUP_ENDPOINT` | Endpoint S3 de la cuenta: `https://<id-de-cuenta>.r2.cloudflarestorage.com` |
| `BACKUP_ACCESS_KEY_ID` | Id de la clave de API de R2 |
| `BACKUP_SECRET_ACCESS_KEY` | Secreto de la clave de API de R2 |

Cada secret se carga en una terminal aparte con `gh secret set NOMBRE --env backup`, que pide el valor sin dejarlo en el
historial (nunca pegarlo en un chat ni pasarlo como argumento). Sin `--env backup` el secret quedaría a nivel
repositorio, que es justo lo que se evita.

### Environment `backup` y rol de dump (una sola vez, el día del deploy)

Lo hace quien administra el repo y la base; el repo ya trae el workflow listo y no crea ni modifica nada de esto solo.

1. **Environment**: GitHub > Settings > Environments > New environment > `backup`. En "Deployment branches and tags"
   elegir **Selected branches and tags** y agregar solo `main`. Opcional: "Required reviewers" con quien administra el
   repo, para que cada corrida (también la nocturna) espere una aprobación; si se activa, la corrida programada queda
   pendiente hasta que se apruebe. Verificar con `gh api repos/<dueño>/<repo>/environments/backup` que
   `deployment_branch_policy.custom_branch_policies` es `true` y que la única regla es `main`.
2. **Rol de dump** (Supabase > SQL Editor, con el rol `postgres`). Contraseña larga y al azar generada en un gestor de
   contraseñas y pegada directo en el editor; nunca en un chat:

```sql
-- BYPASSRLS es obligatorio: las tablas tienen RLS (varias con FORCE) y pg_dump corre con row_security=off,
-- así que sin él aborta con error en la primera tabla protegida.
create role backup_dump login bypassrls password '<contraseña-larga-al-azar>';

-- El dump cubre todos los esquemas menos vault (public, auth, storage, etc.): lectura en cada uno.
do $$
declare s text;
begin
  for s in
    select nspname from pg_namespace
    where nspname <> 'vault' and nspname <> 'information_schema' and nspname not like 'pg\_%'
  loop
    execute format('grant usage on schema %I to backup_dump', s);
    execute format('grant select on all tables in schema %I to backup_dump', s);
    execute format('grant select on all sequences in schema %I to backup_dump', s);
  end loop;
end $$;

alter default privileges in schema public grant select on tables to backup_dump;
alter default privileges in schema public grant select on sequences to backup_dump;
```

   El rol no tiene acceso a `vault` (el dump ya lo excluye) ni es miembro de otro rol. Este SQL **no se probó** contra
   una base real: algunos esquemas gestionados por Supabase (por ejemplo `auth` o `storage`) pueden rechazar el `grant`
   desde `postgres`; en ese caso el error aparece en el SQL Editor y hay que resolverlo antes de habilitar el workflow.
   Si cambia el conjunto de esquemas del dump, se vuelve a correr el bloque `do`. La restauración de prueba (paso 7 del
   alta) confirma que el dump está completo.
3. Si alguna vez se cargó la contraseña de `postgres` como `BACKUP_DATABASE_URL`, **rotar la contraseña de `postgres`** en
   Supabase y borrar el secret viejo del repositorio (`gh secret delete BACKUP_DATABASE_URL`).
4. Cargar los seis secrets en el environment (`gh secret set NOMBRE --env backup`) y comprobar con
   `gh secret list --env backup` que están los seis y con `gh secret list` que **no** queda ninguno `BACKUP_*` a nivel
   repositorio.

### Alta (una sola vez, el día del deploy)

1. Crear la cuenta de Cloudflare R2 y un bucket **privado** (sin dominio público ni acceso anónimo).
2. Crear un token de API de R2 con permiso **Object Read & Write** limitado a **ese bucket** (nunca un permiso "Admin",
   que además deja cambiar las reglas del bucket). Anotar el id de acceso, el secreto y el endpoint. R2 no ofrece un
   permiso que deje subir sin poder borrar: el borrado se impide con la regla de bloqueo del paso 5, y hasta crearla el
   token puede borrar. Para restaurar, crear aparte y solo cuando haga falta un token **Object Read only**.
3. Generar el par de claves de age en una máquina de confianza, en una carpeta **fuera del repo**:
   `age-keygen -o clave-backup.txt`. Imprime la clave
   pública (`age1...`). Guardar `clave-backup.txt` (la privada) en un gestor de contraseñas y en una copia offline;
   **sin ella los backups no se pueden abrir**, y no debe estar nunca en el repo ni en GitHub. Una vez guardada, borrar
   el archivo de la carpeta donde se generó.
4. Cargar los seis secrets de la tabla en el environment `backup` con `gh secret set NOMBRE --env backup` (ver "Environment `backup` y rol de dump").
   Habilitar el workflow, que hoy está deshabilitado: `gh workflow enable "Backup externo"`.
5. **Bloqueo y retención de 30 días** (R2 > bucket > Settings; el workflow no borra nada):
   - **Bloqueo** (buscar "Bucket lock"): una regla sobre el prefijo `turnos-saas/` que impida borrar o sobrescribir
     durante 30 días. Es lo que protege las copias si el token del workflow se filtra.
   - **Retención**: Object lifecycle rules > agregar regla "Delete uploaded objects after" **30 días** sobre el mismo
     prefijo. El bloqueo tiene prioridad, así que cada copia se borra recién cuando vence.
   - Comprobar: que las dos reglas aparecen activas y, después de la corrida del paso 6, intentar borrar ese objeto
     desde una terminal con las credenciales del token en el entorno (`aws s3 rm s3://<bucket>/<objeto> --endpoint-url
     <endpoint>`). **Tiene que fallar.** Si lo borra, el bloqueo no está puesto: corregirlo y repetir la corrida. Pasados
     31 días, revisar que las copias viejas ya no están.
6. Lanzar el workflow a mano (Actions > Backup externo > Run workflow) y comprobar que termina en verde y que aparece un
   objeto `turnos-saas/AAAA/MM/base-<fecha>.dump.age` en el bucket.
7. Hacer una restauración de prueba (siguiente sección) contra una base descartable antes de dar el backup por bueno.

Si el workflow falla, GitHub avisa por email a quien editó por última vez el cron; conviene revisar la pestaña Actions
tras la primera semana. GitHub desactiva los workflows programados de un repositorio sin actividad durante 60 días:
reactivarlo desde Actions si pasara.

### Restaurar desde el backup externo

**Los datos reales nunca se restauran en una máquina local** (ni en una base local, ni en Docker, ni en la computadora
de desarrollo), tampoco "para probar" o "para revisar un dato". Contienen datos personales de clientes de los negocios.
El destino es siempre una base hosteada, nueva y privada, que se elimina al terminar si era una prueba. Para desarrollar
se usan datos inventados.

1. Bajar el objeto **cifrado** del bucket (consola de R2, o `aws s3 cp s3://<bucket>/turnos-saas/AAAA/MM/<archivo>.dump.age .
   --endpoint-url <endpoint>` con las credenciales del token de solo lectura en el entorno).
2. Crear la base de destino: un proyecto de Supabase nuevo, con Postgres 17.
3. Descifrar y restaurar en un solo paso, sin escribir el dump sin cifrar en el disco, con un `pg_restore` de versión 17
   o superior: `age --decrypt -i clave-backup.txt <archivo>.dump.age | pg_restore --no-owner --no-privileges --dbname
   "<url-de-la-base-nueva>"`. En una terminal Git Bash o Linux (PowerShell altera los datos que pasan por `|`). Si la base
   ya trae esquemas de Supabase, los errores de objetos que "ya existen" en `auth`/`storage` son esperables.
4. Aplicar las migraciones pendientes si el backup es anterior a la última (`supabase db push`), volver a cargar los
   secretos de Vault y las credenciales de integraciones, y correr `scripts/setup_proyecto.py` para los roles de login
   y la clave HMAC.
5. Seguir el procedimiento posterior a una restauración de `ARCHITECTURE.md` §6.5 (reaplicar anonimizaciones y purgas
   registradas después del punto de restauración) con `scripts/reaplicar_borrados.py`, tal como lo describe
   [`docs/restaurar-backup.md`](restaurar-backup.md). La lista de borrados se exporta **antes** de restaurar.
6. Borrar el archivo cifrado y la copia de la clave privada usados. Si era una prueba, eliminar el proyecto de Supabase
   de destino y anotar la fecha y el resultado.

## Planes de Render y región

Todos los servicios web van en Starter (siempre encendidos, sin suspensión por inactividad ni tope de horas del plan Free):
bot, dashboard-backend, admin-backend, web-backend y enviador. Por eso UptimeRobot puede vigilar los cinco sin agotar horas.
Render y Supabase quedan en EE.UU. este: el proyecto de Supabase de producción se crea en `us-east-1` (North Virginia).
Monitorear los cinco servicios Starter no consume horas gratuitas: el plan Starter no tiene tope de horas.

### Migrar el proyecto Supabase de São Paulo a `us-east-1`

Aplica mientras el proyecto de producción siga en South America (São Paulo) y todavía no tenga datos reales de
clientes. Si ya los tuviera, antes de empezar se hace un backup (ver "Backup externo") y se planifica una ventana
de corte: este procedimiento crea un proyecto vacío y no copia datos. `<ref-del-proyecto-viejo>` es el del proyecto de
São Paulo y `<ref-del-proyecto>` el del nuevo; el ref cambia, así que todo lo que lo contiene se actualiza.

1. **Crear el proyecto** en Supabase (New project) con región East US (North Virginia, `us-east-1`), un nombre
   distinto del viejo y la contraseña de la base generada al azar en el gestor de contraseñas. Anotar el `<ref-del-proyecto>`
   (Settings > General). **Desactivar la Data API (PostgREST)**, igual que en el proyecto viejo.
2. **Migraciones.** `supabase link --project-ref <ref-del-proyecto>` y seguir el paso 1 de "Primer deploy, paso a
   paso" (base vacía: `supabase db push --dry-run` y después `supabase db push`). Verificar con `supabase migration list`
   que local y remoto coinciden.
3. **Roles y primer administrador.** Crear la cuenta del primer administrador en Authentication > Users y correr
   `SETUP_DATABASE_URL=<...> python scripts/setup_proyecto.py --email <email> --pedir-passwords` (paso 2 de "Primer
   deploy"): asigna las contraseñas de los 8 roles de login y siembra `channel_user_hmac_key` en el Vault. Las
   contraseñas son **nuevas**: las del proyecto viejo no sirven.
4. **Auth.** Reconstruir la configuración del cuadro de "Supabase Auth" (Auth Hook `custom_access_token_hook`, plantilla de
   invitación, Site URL, URLs de redirección, MFA TOTP, signup desactivado, política de contraseñas, protección de
   contraseñas filtradas, SMTP propio). Los usuarios no se copian: se vuelven a crear o invitar en el proyecto nuevo.
   Las claves de la Auth Admin API (secret keys) y las de Storage son nuevas: se generan en Settings > API Keys y se
   cargan en Render (ver "Claves de la Auth Admin API: una por servicio").
5. **Bucket `logos`.** Crearlo en el proyecto nuevo, público, con los mismos límites (ver "Bucket `logos` de Storage") y
   probar la lectura anónima. Los logos del proyecto viejo no se migran; si hubiera, se vuelven a subir.
6. **Variables de Render.** En cada servicio que las tenga, actualizar: `SUPABASE_URL`
   (`https://<ref-del-proyecto>.supabase.co`), `SUPABASE_JWKS_URL` (`<SUPABASE_URL>/auth/v1/.well-known/jwks.json`),
   `SUPABASE_JWT_ISSUER` (`<SUPABASE_URL>/auth/v1`), las claves de API (`SUPABASE_ANON_KEY` en dashboard-backend y admin-backend, y `SUPABASE_SERVICE_ROLE_KEY`,
   una distinta en dashboard-backend, admin-backend y job-purga) y todos los `*_DATABASE_URL`: el host del pooler de `us-east-1` y el usuario `<rol>.<ref-del-proyecto>`, con
   las contraseñas del paso 3 y `?sslmode=verify-full&sslrootcert=config/supabase-ca.crt`. Después, redeploy manual de
   cada servicio.
7. **CSP de los frontends.** `apps/dashboard-frontend/vercel.json` y `apps/web-frontend/vercel.json` permiten en
   `img-src` el host `<ref-del-proyecto-viejo>.supabase.co` (los logos). Reemplazarlo en ambos por el
   `<ref-del-proyecto>.supabase.co` nuevo (un host exacto: no se usa un comodín `*.supabase.co`, que dejaría cargar
   imágenes de cualquier proyecto de Supabase), actualizar la CSP esperada en `apps/dashboard-frontend/src/seguridad.test.ts` y
   `apps/web-frontend/src/seguridad.test.ts`, correr `npm test` en cada app y desplegar los dos frontends. Si no se
   hace, los logos quedan bloqueados.
8. **Backup.** Recrear el rol `backup_dump` en el proyecto nuevo (ver "Environment `backup` y rol de dump") y actualizar en
   el environment `backup` el secret `BACKUP_DATABASE_URL` (host del pooler de `us-east-1`, usuario `backup_dump.<ref-del-proyecto>`)
   con `gh secret set BACKUP_DATABASE_URL --env backup`. Correr el workflow a mano y comprobar que termina en verde.
9. **Verificar y dar de baja el proyecto viejo.** `GET /health` de los cinco servicios responde 200, se puede iniciar
   sesión en el dashboard y el admin, y el logo de un negocio de prueba se ve. Recién entonces se pausa y se elimina el
   proyecto de São Paulo en Supabase (Settings > General). Los Telegram webhooks y las credenciales de integraciones de los
   negocios se cargan de nuevo desde el panel admin (el Vault no migra).

## Verificación de arranque

Qué se comprobó y cómo repetirlo. El script `scripts/verificar_arranque.py` lee `render.yaml`, completa las
variables `sync: false` con valores de prueba locales (contraseñas de los roles al azar, orígenes `localhost`),
levanta cada web service con su `startCommand` real (con un puerto libre en lugar de `$PORT`), consulta `GET /health`
(espera 200) y ejecuta cada Cron Job (`python -m jobs_purga`, `python -m jobs_vencimiento`), que contra una base sin
trabajo tienen que terminar con código 0. Necesita Supabase local levantado (`supabase start`) y las dependencias
instaladas.

- **En el CI** (job `Tests de integración Python (Supabase local)`, Python 3.12): el job instala el proyecto con
  `pip install -r requirements-build.lock`, `pip install -r requirements.lock` y `pip install --no-deps --no-build-isolation .` (sin `-e`, igual que el `buildCommand` de Render) en un virtualenv limpio, comprueba desde otro
  directorio que se puedan importar los módulos de arranque de los servicios y los jobs, sus paquetes compartidos y todos los `platform_*`, y corre el script con el
  intérprete de ese virtualenv. Se eligió el CI porque la máquina local tiene Python 3.10 (el proyecto pide 3.11+) y
  `pip install .` solo se puede probar con una versión soportada.
- **En local** (Python 3.10, sin instalar el proyecto): `python scripts/verificar_arranque.py --desde-fuentes` usa las
  mismas raíces de paquete que `pytest`. Requiere `uvicorn` importable.

La salida de cada corrida con los siete servicios queda en el job de integración del CI.

La prueba con `pip install .` en un virtualenv limpio (Python 3.12) solo corre en el CI: ahí queda su salida.

## Lock de dependencias

Hay dos locks, ambos con `==` y hashes, para Python 3.12 en Linux (lo que usan Render, por `PYTHON_VERSION` en
`render.yaml`, y el CI):

- `requirements.lock`: solo runtime (`[project].dependencies` y sus transitivas). Es lo que instala Render
  (`pip install -r requirements-build.lock && pip install -r requirements.lock && pip install --no-deps --no-build-isolation .`); producción no lleva pytest, ruff ni otras
  herramientas de desarrollo. El paso "Instalar como en Render" del CI instala solo este archivo.
- `requirements-build.lock`: solo el backend de build (`setuptools`), con hash. Render y el paso "Instalar como en Render"
  del CI lo instalan antes que el de runtime y construyen con `--no-build-isolation`, así que el build no baja nada de
  PyPI sin hash. Se actualiza a mano (versión y hashes del wheel y del sdist: `pip download setuptools==X --no-deps` y
  `pip hash <archivo>`); la versión tiene que cumplir el `requires` de `[build-system]` en `pyproject.toml`.
- `requirements-dev.lock`: runtime + dev (`[project.optional-dependencies].dev`). Se genera con `-c requirements.lock`,
  así que las versiones de runtime son idénticas a las de producción. Lo instalan los jobs de Python del CI y el
  desarrollo local (`pip install -r requirements-dev.lock && pip install --no-deps -e .`).

Regenerarlos (al agregar o cambiar una dependencia en `pyproject.toml`, o para actualizar versiones), desde la raíz y con
cualquier Python que tenga `uv` (no hace falta que sea 3.12: el destino se fija con las opciones). El orden importa:
primero el de runtime, después el de dev:

```
python -m pip install uv
uv pip compile pyproject.toml --python-version 3.12 --python-platform linux --generate-hashes --no-header -o requirements.lock
uv pip compile pyproject.toml --extra dev -c requirements.lock --python-version 3.12 --python-platform linux --generate-hashes --no-header -o requirements-dev.lock
```

Para actualizar una sola dependencia se agrega `--upgrade-package <nombre>` al primer comando (y se regenera el segundo).
Se commitean ambos archivos en el mismo PR; `tests/test_despliegue.py` falla si una dependencia directa de runtime no
queda fijada con hash, si una herramienta de desarrollo aparece en `requirements.lock`, o si las versiones de runtime
difieren entre los dos locks. Si cambia `PYTHON_VERSION` (Render) o la versión de Python del CI, se cambia
`--python-version` y se regeneran.

### Dependabot y los locks con hashes

Decisión: los locks se mantienen a mano. Dependabot (ecosistema `pip`) solo lee `pyproject.toml`; no sabe regenerar
`requirements.lock` ni `requirements-dev.lock` (salen de `uv pip compile`, no de un `requirements.in`/`pip-compile` ni de un
`uv.lock`), así que una PR suya que solo toque `pyproject.toml` deja los locks desalineados con lo que se instala en Render
y en el CI. Por eso `.github/dependabot.yml` agrupa las minor y patch en una sola PR por ecosistema (las major van sueltas)
y el procedimiento para la PR de `pip` es:

1. No mergearla tal cual. Traer su rama y, desde la raíz, regenerar ambos locks en ese orden:
   `uv pip compile pyproject.toml --python-version 3.12 --python-platform linux --generate-hashes --no-header --upgrade -o requirements.lock`
   y después el comando de `requirements-dev.lock` de arriba (con `-c requirements.lock`, también con `--upgrade`).
2. Commitear `pyproject.toml`, `requirements.lock` y `requirements-dev.lock` juntos en la misma PR y esperar el CI en verde.
3. Si los locks cambian dependencias que Dependabot no tocó, es esperable (transitivas); si algo falla, se deja esa
   dependencia afuera con `--upgrade-package` en vez de `--upgrade`.

Las PRs de `github-actions` y `npm` no tienen este problema: Dependabot actualiza los workflows (siempre con el SHA fijado
y el comentario de versión) y los `package-lock.json` por su cuenta.
