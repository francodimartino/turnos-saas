# Inventario de claves y credenciales

Todas las claves que el sistema usa, dónde vive cada una, qué pasa si se filtra y cómo se rota y se revoca. **Ningún
valor se escribe en el repositorio, en un chat ni en un ticket**: viven en el panel de variables de Render, en los
secretos de GitHub, en el Vault de Supabase o en el gestor de contraseñas de Franco, que es el responsable de todas.

Frecuencia de rotación: las claves de servicio (base de datos, emails, copias de seguridad y demás credenciales que se
cambian sin perder datos) se revisan y cambian **cada 90 días** (decisión del dueño del producto del 1/1/2027). Las que quedan fuera de ese plazo dicen por qué en su
fila. **Ante la sospecha de una filtración se rota enseguida, sin esperar al calendario**, siguiendo [`runbook-incidentes.md`](runbook-incidentes.md). Los pasos detallados de cada
rotación están en [`docs/deploy.md`](../deploy.md) ("Rotación de las credenciales nuevas" y "Claves de la Auth Admin API:
una por servicio").

Dos formas de rotar:

- **Sin corte:** se crea la nueva, se carga, se comprueba y recién entonces se revoca la anterior.
- **Con corte:** no hay dos valores vigentes a la vez; hay una ventana corta de error entre el cambio y el redeploy.

> Que las cuentas de los paneles tengan segundo factor y que las claves estén en el gestor de contraseñas es lo
> **previsto**: se confirma el día del deploy (`docs/deploy.md`); hasta entonces no se da por hecho.

## Variables de los servicios de Render

Las que no son secretas (`SUPABASE_URL`, los orígenes, `EMAIL_REMITENTE`, `LOGIN_IP_HEADER`, el nombre de la cabecera de
origen, los identificadores de Google y `CALENDAR_OAUTH_ENTORNO`) no figuran: no dan acceso a nada. Un test comprueba que
toda variable secreta de `render.yaml` está en esta tabla.

| Variable | Qué protege | Servicios | Cómo se rota | Frecuencia | Revocación |
|---|---|---|---|---|---|
| `BOT_DATABASE_URL` | Acceso a la base con el rol `bot_service` | bot | Con corte: nueva contraseña del rol con `scripts/setup_proyecto.py`, cargar la cadena y redeployar | Cada 90 días | Cambiar la contraseña del rol invalida la anterior en el acto |
| `DASHBOARD_DATABASE_URL` | Rol `dashboard_service` | dashboard-backend | Igual | Cada 90 días | Igual |
| `ADMIN_DATABASE_URL` | Rol `platform_admin`: escritura de plataforma | admin-backend | Igual | Cada 90 días | Igual |
| `ADMIN_READONLY_DATABASE_URL` | Rol `platform_admin_readonly` | admin-backend | Igual | Cada 90 días | Igual |
| `WEB_DATABASE_URL` | Rol `web_reservas` | web-backend | Con corte; el web-backend responde 503 durante la ventana | Cada 90 días | Igual |
| `ENVIADOR_DATABASE_URL` | Rol `enviador` | enviador | Con corte; las filas quedan pendientes y se retoman | Cada 90 días | Igual |
| `PURGE_DATABASE_URL` | Rol `purge_job` | job-purga | Con corte | Cada 90 días | Igual |
| `SCHEDULER_DATABASE_URL` | Rol `scheduler_job` | job-vencimiento | Con corte | Cada 90 días | Igual |
| `BOT_CLAVE_HMAC` | Seudónimos de los eventos de seguridad del servicio | bot | Con corte lógico: los seudónimos nuevos no se pueden comparar con los viejos; nada más se rompe | Solo ante sospecha (no se adelanta: cambiarla deja sin comparar los seudónimos anteriores) | Reemplazar el valor y redeployar |
| `DASHBOARD_CLAVE_HMAC` | Ídem | dashboard-backend | Ídem | Solo ante sospecha (no se adelanta: cambiarla deja sin comparar los seudónimos anteriores) | Ídem |
| `ADMIN_CLAVE_HMAC` | Ídem | admin-backend | Ídem | Solo ante sospecha (no se adelanta: cambiarla deja sin comparar los seudónimos anteriores) | Ídem |
| `WEB_CLAVE_HMAC` | Hashes de email, IP, código y token de sesión de la web | web-backend | Con corte: los códigos pendientes dejan de valer y las sesiones activas se pierden; cada persona pide otro código | Solo ante sospecha (cambiarla corta las sesiones y anula los códigos pendientes) | Reemplazar el valor y redeployar |
| `SESION_ACTIVIDAD_CLAVE` | Cuatro usos, todos en `apps/shared/turnos_sesion/cookies.py`: (1) firma la cookie de actividad de la sesión; (2) deriva la clave de la cookie de dispositivo conocido (`dash_dispositivo` y `adm_dispositivo`, 90 días), que lleva una huella HMAC del email y la contraseña; (3) deriva la clave de la cookie de la invitación canjeada; (4) deriva la clave (`sesion_recuperacion`) de la cookie `__Host-dash_recuperacion`, que guarda 15 minutos los tokens `access` y `refresh` de una recuperación de contraseña sin terminar, en base64 y **sin cifrar**: la firma solo impide falsificarla, no leerla. Distinta en cada servicio. **Si se filtra:** quien tenga la clave y una cookie de dispositivo puede probar contraseñas sin conexión (`huella_credencial`) y fabricar una cookie de recuperación pendiente, que solo sirve si además tiene los tokens de una sesión de recuperación real y para el mismo enlace; ver el runbook | dashboard-backend, admin-backend | Con corte: las sesiones abiertas piden volver a entrar, todos los dispositivos conocidos pierden su carril en la fila del login hasta volver a entrar con la contraseña las invitaciones canjeadas a medias hay que reiniciarlas y las recuperaciones de contraseña a medias, también (hay que pedir otro enlace) | Cada 90 días (cambiarla no pierde datos: corta las sesiones abiertas y lo descrito en la columna anterior) | Reemplazar el valor y redeployar. **Ante una filtración, rotarla enseguida y, si pudo haber cookies de dispositivo expuestas, cambiar también las contraseñas de las cuentas afectadas** |
| `SUPABASE_ANON_KEY` | Clave anónima del proxy de login; es pública por diseño, pero no se versiona | dashboard-backend, admin-backend | Crear la nueva en Supabase, cargarla, redeployar y revocar la anterior | Cada 365 días (es pública por diseño) | Revocar en el panel de Supabase |
| `SUPABASE_SERVICE_ROLE_KEY` | **Toda** la Auth Admin API (cambiar contraseñas, borrar factores MFA, generar enlaces de acceso) y el bucket de logos. Una clave `sb_secret_` distinta por servicio | dashboard-backend, admin-backend, job-purga | Sin corte: crear la nueva con el nombre del servicio, cargarla, redeployar solo ese servicio, probar (invitar a un usuario de prueba; correr el job a mano) y revocar la anterior | Cada 90 días | Revocar la clave de ese servicio en Supabase; las de los demás no se tocan |
| `SUPABASE_JWT_ISSUER` | Emisor esperado del JWT (`<SUPABASE_URL>/auth/v1`); no es secreto, pero sin él el servicio no arranca y un token de otro emisor se rechaza | dashboard-backend, admin-backend | Solo cambia si cambia el proyecto de Supabase | Cuando cambie (no es secreto; lo fija el proveedor) | No aplica |
| `SUPABASE_JWKS_URL` | URL de las claves públicas que verifican el JWT; no es secreta pero cambiarla mal rompe el login | dashboard-backend, admin-backend | Se actualiza si Supabase cambia las claves de firma | Cuando Supabase rota (no es secreta; depende del proveedor) | No aplica |
| `RESEND_API_KEY` | Envío de emails con el dominio `agendemos.ar` | dashboard-backend, admin-backend, web-backend, enviador | Sin corte: una clave de Resend distinta por servicio; crear, cargar, redeployar, enviar una prueba y revocar la anterior | Cada 90 días | Revocar la clave en Resend |
| `TURNSTILE_SECRET_KEY` | Verificación del captcha | web-backend, dashboard-backend, admin-backend | En par con la site key pública de cada frontend (`VITE_TURNSTILE_SITE_KEY` en Vercel); se prepara todo y se cambia de una vez | Cada 90 días | Rotar el widget en Cloudflare |
| `ORIGEN_CABECERA_SECRETO` | Que solo Cloudflare pueda hablar con los backends públicos | bot, web-backend, dashboard-backend, admin-backend | Con corte corto: cambiar la regla de Cloudflare y las variables a la vez; durante la ventana hay 403 | Cada 90 días | Cambiar el valor en la regla y en Render |
| `CALENDAR_OAUTH_STATE_SECRET` | Firma del estado del flujo OAuth de Google | dashboard-backend | Con corte: los flujos de conexión a medias fallan y se reintentan | Cada 90 días | Reemplazar el valor y redeployar |
| `GOOGLE_OAUTH_CLIENT_SECRET` | Cliente OAuth de producción de Google | bot, dashboard-backend, enviador, job-purga | Sin corte: agregar el secreto nuevo en Google Cloud, cargarlo en los cuatro servicios, redeployar y borrar el viejo | Cada 90 días | Borrar el secreto en Google Cloud. Los tokens de cada conexión se pueden revocar desde la cuenta de Google del negocio |
| `SENTRY_DSN` | Permite enviar eventos a un proyecto de Sentry. No da lectura; un DSN filtrado permite meter ruido | bot, dashboard-backend, admin-backend, web-backend, enviador, job-purga, job-vencimiento | Generar una clave nueva del proyecto en Sentry y cargarla | Solo ante sospecha (no da acceso a ningún dato: solo permite enviar eventos) | Desactivar la clave en Sentry |

## Credenciales fuera de los servicios

| Credencial | Dónde vive | Qué protege | Cómo se rota | Frecuencia | Revocación |
|---|---|---|---|---|---|
| Clave privada de age | Gestor de contraseñas y copia sin conexión | Descifrar el backup externo (previsto: el workflow del backup externo está deshabilitado) | Generar un par nuevo, actualizar `BACKUP_AGE_PUBLIC_KEY`; los backups viejos se siguen abriendo con la clave vieja, que se conserva mientras duren (30 días) | Cada 365 días (descifra los backups ya guardados: cambiarla obliga a conservar la anterior) | No se revoca: se deja de cifrar con su par público y se destruye cuando vence el último backup que abre |
| `BACKUP_AGE_PUBLIC_KEY` | Secretos del environment `backup` de GitHub (previsto: se cargan al completar el alta del backup) | Cifrar el backup (no es secreta) | Al rotar el par | Con la clave privada (no es secreta) | Reemplazar |
| `BACKUP_ACCESS_KEY_ID` y `BACKUP_SECRET_ACCESS_KEY` | Secretos del environment `backup` de GitHub | Subir al bucket de R2 (previsto). El token es Object Read & Write y en R2 eso permite también borrar objetos; lo impide durante 30 días el bucket lock del alta (`docs/deploy.md`) | Sin corte: crear el token nuevo limitado al bucket, cargar con `gh secret set NOMBRE --env backup` y borrar el anterior | Cada 90 días | Borrar el token en Cloudflare |
| `DOCKERHUB_USERNAME` y `DOCKERHUB_TOKEN` | Secretos de GitHub (opcionales) | Login a Docker Hub del CI para evitar límites de descarga de imágenes; sin ellos el CI sigue | Crear un token nuevo de solo lectura en Docker Hub, `gh secret set` y borrar el anterior | Cada 90 días | Borrar el token en Docker Hub |
| `BACKUP_ENDPOINT`, `BACKUP_BUCKET` | Secretos del environment `backup` de GitHub | Ubicación del backup, previsto (no secretos fuertes) | Si se cambia de bucket | Cuando cambie (no son secretos fuertes) | No aplica |
| `BACKUP_DATABASE_URL` | Secreto del environment `backup` de GitHub | Lectura de toda la base para el volcado (previsto), incluido el esquema `auth`. **Rol: `backup_dump`** (login, `BYPASSRLS`, solo `select` en todos los esquemas menos `vault`; `docs/deploy.md`, "Environment `backup` y rol de dump"). **Nunca `postgres`**. Pooler en modo sesión (usuario `backup_dump.<ref>`) con `sslmode=verify-full` | Con corte para el workflow: `alter role backup_dump password '<nueva>'` en el SQL Editor de Supabase y `gh secret set BACKUP_DATABASE_URL --env backup` | Cada 90 días | `alter role backup_dump nologin` (o `drop role`, tras revocar sus privilegios) en Supabase: corta el acceso en el acto. Es de las primeras a revocar ante una fuga (ver el runbook) |
| Contraseña del dueño de las migraciones (`SETUP_DATABASE_URL`) | Gestor de contraseñas, solo en la máquina de Franco; nunca en Render | Aplicar migraciones y crear roles | Cambiar la contraseña en Supabase | Cada 90 días | Idem |
| Clave de Resend del SMTP de Supabase (previsto: el SMTP se configura en el deploy) | Panel de Supabase | Invitaciones y emails de Auth | Sin corte: crear otra en Resend, cambiarla en Supabase, probar y revocar la anterior | Cada 90 días | Revocar en Resend |
| Token del bot de Telegram de cada negocio | Vault de Supabase | Operar el bot del negocio | Pedir uno nuevo al `BotFather` y cargarlo desde el panel de administración (exige reautenticación TOTP) | Solo ante sospecha (lo emite Telegram y el cambio depende del negocio) | Revocar el token en `BotFather` |
| Secreto del webhook de cada negocio | Vault de Supabase | Que solo Telegram hable con el bot | `scripts/rotar_secretos_webhook.py` | Cada 90 días | El script registra el nuevo secreto ante Telegram; el anterior deja de valer |
| Token de la conexión de Google Calendar de cada negocio | Vault de Supabase | Escribir en el calendario del negocio | El negocio reconecta; se vuelve a pedir autorización | Cuando el negocio lo decida (lo autoriza cada persona en Google) | Desconectar desde el panel del negocio (no revoca el permiso en Google mientras la persona tenga Calendar conectado en otro de sus negocios) o revocar el acceso en su cuenta de Google |
| Clave HMAC de la base (Vault, `channel_user_hmac_key`) | Vault de Supabase | Pseudónimos que la base calcula al anonimizar una ficha (permiten el recontacto) | **Hoy no hay un procedimiento de rotación.** `scripts/setup_proyecto.py` la siembra solo si no existe y nunca rota una existente; rotarla a mano es irreversible para el recontacto de las fichas ya anonimizadas, y la base se niega a calcular pseudónimos si en Vault hay más de una clave con ese nombre (`ARCHITECTURE.md` §2.3). Ante una filtración la decisión de reemplazarla es de Franco y requiere definir antes el procedimiento | Solo ante sospecha (cambiarla rompe el recontacto de las fichas ya anonimizadas) | No hay una revocación automatizada: no asumir que se rotó por correr `setup_proyecto.py` |
| Contraseña y segundo factor de la cuenta del administrador de plataforma | Gestor de contraseñas y app autenticadora | Control total de la plataforma | Cambiar la contraseña y volver a enrolar el factor | Cada 180 días (cuenta de una persona, no clave de servicio) | Desde el panel de Supabase (Authentication, usuario del administrador): cambiar la contraseña, borrar sus factores MFA y cerrar sus sesiones. **`docs/reset-totp-owner.md` no sirve para esta cuenta**: solo resetea el factor de un owner (responde 409 `usuario_no_es_owner` para otra cuenta) y exige una sesión `aal2` del propio administrador, que es justo lo que está en duda. No hay un endpoint propio para resetear al administrador |
| Cuentas de los paneles de Render, Vercel, Cloudflare, Supabase, GitHub, Resend, Sentry, UptimeRobot y Google Cloud | Cuenta de Franco, con segundo factor previsto en todas (a confirmar en el deploy) | Administración de toda la infraestructura | Cambiar la contraseña; revisar las sesiones y las claves de API activas | Cada 180 días (cuentas de una persona, no claves de servicio) | Cerrar todas las sesiones y revocar los tokens personales desde el panel |
| Códigos de recuperación de los segundos factores | Gestor de contraseñas | Recuperar el acceso a las cuentas | Regenerar al usarlos | Al usarlos (solo sirven una vez) | Regenerar el juego completo |

## Reglas

1. **Una clave, un servicio.** Los servicios no comparten claves salvo que no se pueda evitar (el cliente OAuth de
   Google). Eso permite revocar una sin afectar a las otras.
2. **Cada rotación se anota**: fecha, qué clave, quién la hizo y si hubo corte.
3. **Ensayo.** La primera rotación de cada tipo se hace como ensayo, cronometrada, y se anota cuánto duró el corte. Lo
   aprendido se vuelve a escribir acá.
4. **Nunca por el chat.** Si un valor pasó por una conversación, un ticket o un log, se rota como si estuviera filtrado.
5. **Al incorporar a una persona con acceso**, se revisa esta tabla y se le da solo lo mínimo; al retirarla, se rota todo lo
   que conocía.
