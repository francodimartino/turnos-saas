# admin-frontend

SPA (Vite + React + TypeScript, sin SSR) del panel de administración de la plataforma (ARCHITECTURE.md §4.1, §5.4).

## Fuente única y plantilla

Esta carpeta es la única fuente del frontend admin: los cambios se hacen acá. `platform/admin-frontend-template` es una
copia exacta (sin `node_modules` ni `dist`) que se regenera con `python scripts/sincronizar_admin_frontend.py`; un
test de pytest falla en el CI si difieren, así que no se edita a mano. Al aprovisionar un producto nuevo se copia la
plantilla y desde ahí evoluciona por separado. No comparte paquetes con el dashboard: los frontends son independientes. Se despliega en Vercel, en un proyecto
distinto del dashboard (ARCHITECTURE.md §5.3).

Trae el esqueleto, el login contra `admin-backend`, el enrollment y la verificación de MFA TOTP, las rutas protegidas y
el marco con cierre de sesión. Las pantallas de administración se registran en `src/layout/secciones.ts` y `App.tsx`.

## Pantallas

| Ruta | Qué hace |
|---|---|
| `/tenants`, `/tenants/nuevo` | Negocios: lista con filtro por estado (badges) y alta con el email del dueño (`ok` / `invite_pendiente`). |
| `/tenants/:id` | Ficha del negocio: acciones permitidas según el estado (§2.2: `active`, `suspended`, `inactive`; `purged` es terminal y no ofrece ninguna), baja con confirmación fuerte (explica el período de gracia y la purga y pide escribir la dirección web), reenvío de la invitación pendiente (el email queda en el backend, no se vuelve a pedir; si el email tiene una cuenta ya confirmada, se le suma el negocio sin invitación nueva y la pantalla lo dice, igual que en el alta; si nunca la confirmó, recibe la invitación), facturación manual (`paid_until`, `billing_notes`; vaciar un campo lo borra) y carga de la credencial de Telegram (solo escritura: el campo se vacía y el valor nunca se muestra) y cambio de la dirección web del negocio, el `slug` (`POST /tenants/{id}/slug`, no disponible en `purging` ni `purged`): pide confirmación que avisa que el link viejo sigue redirigiendo al nuevo durante 180 días (ARCHITECTURE.md §2.12) y muestra un mensaje propio por cada error del backend (`slug_invalido`, `slug_reservado`, `slug_en_uso`, `slug_sin_cambio`, `cambio_slug_concurrente`, `purga_en_curso`, `transicion_invalida`, `tenant_no_encontrado`), sin repetir lo que se escribió; tras el éxito la ficha se recarga con el slug nuevo. |
| `/tenants/:id/auditoria` | Visor de `audit_log` con filtros de acción, actor y rango de fechas. |
| `/tenants/:id/impersonar` | Consulta de soporte de **solo lectura**: pide el motivo y muestra una franja fija "Solo lectura · {negocio}" con "Volver a la ficha" y "Cambiar el motivo", sin controles de escritura; las vistas se piden por POST porque cada una deja `audit_log`. |
| `/avisos-con-fallas` | Avisos con fallas (`/notificaciones` redirige acá): notificaciones fallidas o atascadas, con filtro y columna de canal (`telegram`, `whatsapp`, `email`; un canal desconocido se muestra tal cual) y limpiezas de Google Calendar fallidas (estas no dependen del canal). Al cambiar de canal no quedan a la vista los datos del anterior. |
| `/configuracion` | `platform_settings` (período de gracia de la baja). |

Todas las fechas se muestran en hora de Buenos Aires (`src/formato.ts`). Los componentes que usan 2 o más pantallas viven
en `src/compartido/`; el resto queda junto a su pantalla.

## Comandos

```
npm ci            # instala con el lockfile (versiones fijas)
npm run dev       # servidor de desarrollo en http://localhost:5173
npm run lint      # eslint
npm run typecheck # tsc --noEmit
npm run build     # typecheck + build de producción en dist/
npm test          # vitest (componentes con Testing Library)
npm run api:generar   # regenera src/api/generado/contrato.ts desde contratos/admin-backend.openapi.json
npm run api:verificar # falla si ese archivo no coincide con el contrato
```

Requiere Node 22 (la versión que usan el CI y Vercel; se fija en `engines`). Las pruebas piden 22.22.2 o más (en la línea 24, 24.15 o más): es el mínimo de jsdom.


## Tipos de la API

Los tipos de `src/api/*` salen del contrato OpenAPI del backend (`contratos/admin-backend.openapi.json`, que regenera
`python scripts/contrato_openapi.py`), no se escriben a mano. `openapi-typescript` (versión exacta en `devDependencies`)
genera `src/api/generado/contrato.ts`, que se versiona y no se edita. Al cambiar una ruta o un modelo del backend:
regenerar el contrato y después `npm run api:generar`; el test `src/api/contrato.test.ts` (y por lo tanto el CI) falla si
el archivo quedó desactualizado. En el código se usan como `Esquemas["TenantAdmin"]` (`src/api/tipos.ts`); un campo
renombrado en el contrato rompe `npm run typecheck`. Las respuestas sin cuerpo (204) usan `solicitarSinContenido`.

## Regla central: el navegador nunca habla con Supabase

Login, MFA y todos los datos van contra `admin-backend` (ARCHITECTURE.md §3.1.5), que hace de proxy de Supabase Auth.
Acá no hay SDK ni claves de Supabase. Lo hacen cumplir una regla de ESLint (`no-restricted-imports` sobre
`@supabase/*`) y `src/seguridad.test.ts` (dependencias, imports, `localStorage`/`sessionStorage` y variables `VITE_`).
Lo único que se guarda en `localStorage` es la marca al azar del aviso entre pestañas (`src/api/avisoDeSesion.ts`):
no dice quién ingresó ni salió (ARCHITECTURE.md, «Varias pestañas»).

| Variable | Uso |
|---|---|
| `VITE_API_URL` | URL del `admin-backend`. |
| `VITE_SENTRY_DSN` | DSN de Sentry (público por diseño). Vacío = Sentry apagado. |
| `VITE_TURNSTILE_SITE_KEY` | Site key pública de Cloudflare Turnstile. Vacía = login sin captcha (no se carga el widget ni se envía `turnstile_token`). Con valor, el login bloquea el envío hasta resolver el desafío; la CSP de `vercel.json` permite `challenges.cloudflare.com` solo en `script-src` y `frame-src`. |

## Sesión

El backend entrega la sesión en cookies `HttpOnly`, `SameSite=Strict` (`__Host-adm_acceso`, `__Host-adm_refresco`); el JavaScript solo
hace `fetch(..., { credentials: "include" })` (`src/api/cliente.ts`) y nunca ve un token. Frontend y backend deben ser
del mismo sitio, y el backend valida el `Origin` (CSRF). "Quién soy" sale de `GET /auth/sesion` (en memoria): `user_id`, `aal` y
`factor_mfa_id`, el factor TOTP verificado de la cuenta (o `null`). Si el access token venció se renueva con
`POST /auth/refrescar` y se reintenta una vez.
Que la sesión venza limpia lo mismo que cerrarla. Un pedido que salió antes de salir, de perder la sesión o de ingresar
(`contarSesiones`, `src/api/cliente.ts`) no se renueva, no se reenvía ni se repite, y su respuesta se descarta.
Mientras se ingresa o se sale ningún 401 lanza un refresco. Tras renovar, y antes de reenviar, se pregunta de quién es la
sesión: si es de otra persona (ingresó en otra pestaña), no se reenvía y la pestaña carga la sesión nueva.
Si no se puede averiguar (429, error del servidor, sin conexión o respuesta ilegible), la comprobación queda pendiente:
no sale ningún pedido de la sesión hasta confirmarlo, y no se da la sesión por perdida.
Si la pestaña no sabe de quién es la sesión, tras renovar repite las lecturas pero no lo que escribe.
Un 429 (`demasiados_pedidos`) no cierra la sesión: al cargarla se avisa y se deja reintentar; con el panel abierto, la
pantalla muestra el aviso.

## Flujo de autenticación (ARCHITECTURE.md §3.6)

`POST /auth/login` devuelve `siguiente_paso`: `listo`, `verificar_mfa` (con `factor_id`) o `enrolar_mfa`. La MFA TOTP es
obligatoria para todo administrador: `RutaProtegida` solo deja ver el panel con `aal2`. Una cuenta que no es de la
plataforma recibe 403 `sin_acceso_admin`: en el login se muestra el mensaje y, si la sesión ya existía, la guardia
muestra "Sin acceso" en lugar del panel. La barrera real es el backend; esto es la experiencia de usuario. El `factor_id` del paso `verificar_mfa` solo vive en
memoria, así que tras recargar la página el panel toma el factor de `factor_mfa_id` de `/auth/sesion` (`SesionContext`):
por eso la reautenticación funciona sin volver a iniciar sesión. Una cuenta sin factor verificado no puede reautenticar
y el diálogo le pide cerrar sesión y volver a ingresar.

## Textos en español y errores

El texto que manda el backend nunca se muestra: `src/compartido/mensajesDeError.ts` da un mensaje propio por código de error
(y los formularios agregan los suyos). La auditoría traduce acción y entidad con `src/compartido/nombresAuditoria.ts` (el detalle se muestra como «etiqueta: valor»); un código
sin nombre se muestra tal cual y `tests/test_auditoria_nombres_visibles.py` falla. Un código de error o una acción nueva del
backend se agrega en esos archivos.

## Reautenticación con código TOTP

Las acciones críticas piden un código TOTP reciente además de la sesión `aal2`. Desde las pantallas se piden así: dar de
baja y reactivar un negocio, reenviar la invitación, descartar una limpieza de Google Calendar, cambiar el slug (la dirección web), cargar la
credencial del bot de Telegram, editar los settings y restablecer el código de verificación de un dueño (ver "Restablecer el código de verificación de los dueños").

Cuando el código reciente no está, el servidor responde 403 `reautenticacion_requerida` y no ejecuta nada. El panel
(`src/auth/Reautenticacion.tsx`, hook `useReautenticar`) abre un diálogo que pide el código, lo verifica con
`POST /auth/mfa/verificar` y repite la acción una sola vez. El factor sale de `factor_mfa_id` de `/auth/sesion`, también después de recargar la página. Si la persona cierra el diálogo, la acción no se repite y la
pantalla avisa que quedó cancelada. Varias acciones que fallan a la vez comparten un único diálogo, y sin sesión activa no se
abre. El código solo vive en el diálogo mientras se escribe: no se guarda.

## Restablecer el código de verificación de los dueños

La ficha del negocio tiene la sección "Segundo factor" (lista de `GET /tenants/{id}/owners`): cada dueño (`owner`) con cuenta tiene su botón `Reiniciar segundo factor` (`src/paginas/tenants/SeccionResetTotp.tsx`), una de las acciones con confirmación y reautenticación TOTP. Al pulsarlo se abre una confirmación que muestra el nombre y el email del dueño, avisa de que se cierran todas sus sesiones y de que el reset vale para la cuenta entera (también en otros negocios donde se use), y pide un motivo obligatorio (1 a 500 caracteres, queda en la auditoría). Al confirmar llama a `POST /tenants/{id}/owner/reset-totp` con el `usuario_id` de ese dueño; si el servidor responde 403 `reautenticacion_requerida`, se abre el diálogo de reautenticación común y, con el código verificado, se reintenta una sola vez. Cancelar la confirmación o la reautenticación no resetea nada. El botón queda deshabilitado mientras corre la llamada y el resultado (o un mensaje propio por código de error) se muestra sin recargar; si la cuenta está en más negocios, el resultado dice cuántos, sin nombrarlos. Un dueño sin cuenta (invitación pendiente) se lista sin botón, y la sección no aparece en negocios en purga. Si el servidor falla a medias (`auth_no_disponible`, `sesiones_no_cerradas_tras_borrar`) el mensaje avisa de que el resultado puede ser parcial y que hay que reintentar.

## Sentry sin datos personales

`src/observabilidad/sentry.ts`: `dataCollection` con todo apagado (usuario, cookies, headers, cuerpos, query), sin trazas y un `beforeSend` que elimina usuario, request,
breadcrumbs y extras, y redacta emails y teléfonos (ARCHITECTURE.md §6.1).

## Despliegue

`vercel.json` reescribe las rutas a `index.html` y agrega cabeceras de seguridad (CSP, `nosniff`, `X-Frame-Options`,
`Referrer-Policy`). En Vercel: framework Vite, directorio raíz `apps/admin-frontend`, variables
`VITE_API_URL`, `VITE_SENTRY_DSN` y, si se usa captcha, `VITE_TURNSTILE_SITE_KEY`. La CSP es la misma política estricta de la web, sin `unsafe-inline` ni `unsafe-eval` (`src/seguridad.test.ts` fija el texto exacto): el propio origen, el backend (`https://admin-api.agendemos.ar`) y la ingesta de Sentry (`https://*.ingest.us.sentry.io`) en `connect-src`, y Turnstile solo en `script-src` y `frame-src`.

**Sin patrones XSS ni navegación armada con datos** (ARCHITECTURE.md §3.8): las reglas de eslint (`no-restricted-syntax` y `no-restricted-globals`) y `src/seguridadXss.test.ts` (recorre las fuentes y prueba una lista de fragmentos de ataque; una vía nueva se agrega ahí) rechazan: `dangerouslySetInnerHTML`, `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval`, `new Function` y `javascript:`; un `href` JSX que no sea un literal ni un `mailto:` con una constante; el `to` de `<Link>`, `<NavLink>` y `<Navigate>` y el argumento de `navigate()` que no sean un literal o una plantilla que empiece con `/` (excepciones declaradas en `eslint.config.js`: `s.ruta`, `destinoMfa` y `rutaDe(...)`); un spread de props sobre `a`, `form`, `<Link>`, `<NavLink>` y `<Navigate>`; una propiedad `href` en un objeto (spread JSX, `createElement`); asignar `.href` o `location` (también con `['href']` o `['location']`); `setAttribute`; `open`, `location.assign` y `location.replace`; y `open`, `location`, `self`, `top` y `parent` como globales. Este frontend no tiene un módulo de navegación externa: ningún archivo usa `open` ni `location`, salvo leer `window.location` o llamar a `reload()`. Límites: no se detecta una plantilla `/${x}` cuyo `x` empiece con `/` (los `x` son ids y slugs del propio sitio) ni el acceso al objeto global por un alias que no sea `window`, `self`, `globalThis`, `top`, `parent` o `document`.
