# dashboard-frontend

SPA de Vite + React + TypeScript (sin SSR) del panel de cada negocio. Se despliega en Vercel (ARCHITECTURE.md §5.3).
Esta primera versión trae el esqueleto, el login, la verificación y el alta de MFA TOTP, la aceptación de invitación,
las rutas protegidas y el marco con navegación filtrada por permisos. Las pantallas de negocio se suman después.

## Comandos

```
npm ci            # instala con el lockfile (versiones fijas)
npm run dev       # servidor de desarrollo en http://localhost:5173
npm run lint      # eslint
npm run typecheck # tsc --noEmit
npm run build     # typecheck + build de producción en dist/
npm test          # vitest (componentes con Testing Library)
npm run api:generar   # regenera src/api/generado/contrato.ts desde contratos/dashboard-backend.openapi.json
npm run api:verificar # falla si ese archivo no coincide con el contrato
```

Requiere Node 22 (la versión que usan el CI y Vercel; se fija en `engines`).

## Tipos de la API

Los tipos de `src/api/*` salen del contrato OpenAPI del backend (`contratos/dashboard-backend.openapi.json`, que
regenera `python scripts/contrato_openapi.py`), no se escriben a mano. `openapi-typescript` (versión exacta en
`devDependencies`) genera `src/api/generado/contrato.ts`, que se versiona y no se edita. Al cambiar una ruta o un
modelo del backend: regenerar el contrato y después `npm run api:generar`; el test `src/api/contrato.test.ts` (y por
lo tanto el CI) falla si el archivo quedó desactualizado. En el código se usan como `Esquemas["ServicioOut"]`
(`src/api/tipos.ts`); cualquier campo renombrado en el contrato rompe `npm run typecheck`. Las respuestas sin cuerpo
(204) usan `solicitarSinContenido`.

## Turnos y cambios de horario

- `/turnos`: agenda por día o semana, solicitudes pendientes de aprobación y packs. Gestionar turnos (aprobar, rechazar,
  mover, cancelar, completar, crear) requiere `approve_bookings`; sin ese permiso la pantalla es de solo lectura.
- Cambios de horario pendientes (`approve_bookings`; la sección no existe sin ese permiso): lista los turnos que tienen un
  cambio por resolver (`GET /turnos?cambio_pendiente=true`, sin rango de fechas) con el horario actual, el propuesto y
  cuándo vence, en hora de Buenos Aires. La agenda y los pendientes muestran el mismo detalle en el turno afectado.
  "Aprobar cambio de horario" y "Rechazar cambio de horario" piden confirmación y llaman a
  `POST /turnos/{id}/cambio/aprobar` y `/rechazar`. Un cambio vencido (venció, el horario propuesto ya pasó o el turno
  original ya empezó: la misma regla del servidor, `cambioVencido` en `fechas.ts`) se distingue y solo admite rechazar.
- El estado "en vuelo" se comparte por turno entre todas las listas de la pantalla (`paginas/turnos/enVuelo.tsx`): un turno
  que aparece en la agenda, en los pendientes y en los cambios de horario tiene deshabilitados todos sus botones, en cada
  lista donde aparece, mientras una de sus acciones espera al servidor; ni un segundo clic ni otra lista pueden lanzar una
  segunda acción sobre ese turno. Las acciones de otros turnos no se bloquean. Si el turno cambia por una recarga (por
  ejemplo el cambio se resolvió desde otra lista), la confirmación que había quedado abierta se descarta.
- Los 409 `cambio_no_pendiente` y `cambio_vencido` vuelven a pedir las listas y dejan el mensaje arriba de la pantalla,
  porque la fila puede desaparecer; `horario_ocupado`, `operacion_concurrente`, 403, 404 y 422 se muestran en la fila.
- Al aprobar o rechazar un cambio se confirma arriba de la pantalla ("Cambio de horario aprobado." o "Cambio de horario
  rechazado."). Las demás acciones no agregan una confirmación propia.
- Tras cualquier acción sobre un turno se muestra, si corresponde, qué pasó con Google Calendar y con el aviso al cliente
  (`aviso` de la respuesta). Con `programado` (se envía al instante) y `no_aplica` no hay texto. `pendiente_de_envio` dice
  que el aviso quedó en cola, sin envío inmediato (no afirma cuántos canales tiene el cliente ni cuándo se manda);
  `error`, `sin_integracion`, `cliente_anonimizado` y `sin_canal` tienen su propio texto. Los textos salen de
  `avisoDeResultado` (`paginas/turnos/errores.ts`) y `errores.test.ts` comprueba que cada estado siga existiendo en el backend.

- `/cancelar-por-email`: cancelación en bloque de los turnos futuros de un cliente por su email (`approve_bookings`).
  Primero cuenta (`POST /turnos/cancelar-por-email` sin `confirmar`) y muestra la cantidad; para confirmar pide un
  motivo y manda esa `cantidad_esperada` (409 `cantidad_distinta` si cambió). Cancela de a 50 como máximo por pedido y
  avisa cuántos faltan. El cliente recibe un aviso por pedido, con los turnos cancelados en ese pedido.

## Clientes, equipo y Google Calendar

- `/clientes` (`view_bookings`): lista y ficha. Desde 900 px la ficha va al costado de la lista; más angosto es una
  pantalla aparte con "‹ Clientes". `?cliente=<id>` abre una ficha.
  - Lista: el buscador busca solo, 250 ms después de la última tecla (o con Enter). Cada fila muestra el teléfono y un
    dato de visitas, en este orden: "viene el …", "no vuelve hace … semanas", "vino el …", "todavía no vino"
    (`paginas/clientes/fechas.ts`). La API no informa el total: con exactamente 50 clientes igual aparece "Siguientes".
  - Ficha: contacto, canales, datos adicionales (`end_customer_extra_fields` de los ajustes del local), visitas, "viene
    cada" (con menos de tres visitas, "—"), última vez, packs de sesiones y próximo turno. Asignar un pack requiere
    `approve_bookings`. La lista general de packs sigue en `/turnos`.
  - Alta y edición (`manage_customers`), unión y anonimización se abren en hojas: se cierran con Escape, con su botón o
    tocando el velo (no con un pedido en curso) y devuelven el foco a lo que las abrió.
  - Unir con otra ficha (`manage_customers`): se busca la otra, se elige cuál queda (la abierta viene marcada) y se
    confirma. La otra ficha queda anonimizada.
  - Anonimizar (`delete_customers`): irreversible; se confirma escribiendo ANONIMIZAR (y, según la cuenta, con la
    contraseña actual o un código TOTP). Después se vuelve a la lista.
  - Cargas: bloques a los 300 ms. Errores de lectura: "Algo se trabó." con "Reintentar". Si no se sabe si algo se guardó
    (sin conexión o falla del servidor): "No se guardó. Probá de nuevo.", sin borrar lo escrito.
  - Un error de campo marca el campo y le da el foco. Después de guardar, asignar un pack, unir o anonimizar, el foco
    queda en algo que no desaparece (buscador, nombre de la ficha o la confirmación).
- `/equipo` (`manage_staff`): activar/desactivar; invitar, editar permisos y dar/quitar owner solo lo ve el owner.
  El catálogo de permisos con su descripción está en `src/paginas/staff/catalogoPermisos.ts`.
- Google Calendar por profesional, en `/profesionales`. La vuelta de Google puede llegar a
  `/profesionales?google_calendar=<resultado>&profesional=<id>` (redirect del backend) o a `/calendar/callback`
  (`GOOGLE_OAUTH_REDIRECT_URI` apuntando al dashboard), que canjea `code`/`state` con `POST /calendar/callback` y vuelve
  a `/profesionales`; así las cookies pueden ser `SameSite=Strict`.

## Apariencia y avisos al negocio

- `/apariencia` (`manage_schedule`, oculta sin ese permiso): logo, colores y plazo de cancelación, con vista previa.
  - Logo: `POST` y `DELETE /local/logo`. El archivo se valida antes de enviarlo (PNG, JPG o WebP por tipo MIME **y**
    extensión, hasta 1 MB = 1 048 576 bytes, sin SVG); el backend vuelve a validar por los bytes. El cuerpo viaja como
    binario (`solicitar(..., { binario })`), no multipart. `GET /local/settings` y las respuestas de subir y quitar el
    logo traen `logo_url`, la URL pública del logo guardado (`null` si no hay logo o no se pudo armar): la vista previa
    la muestra al entrar, al recargar y tras subir, reemplazar o quitar. Un archivo elegido que todavía no se subió se
    previsualiza antes con un `blob:` local. Si la imagen no carga, o hay logo guardado pero sin URL, la vista previa
    avisa que hay un logo guardado en vez de mostrar una imagen rota. Guardar colores o plazo no cambia el logo
    mostrado; `logo_ruta` sigue en los settings y es lo que indica que hay un logo guardado.
  - Colores (`#RRGGBB`, vacío = sin color propio) y plazo de cancelación (entero de 0 a 720 horas, vacío = 2 horas):
    `PATCH /local/apariencia`, que solo recibe lo que cambió (`null` borra la clave). `logo_ruta` no se edita por
    `PATCH /local/settings` (422 `logo_no_editable`).
  - Los mensajes de error se arman por código (`mensajes.ts`), nunca con el texto del backend.
- `/avisos` (`manage_staff`, oculta sin ese permiso): quién del equipo recibe los avisos del negocio y por qué canal
  (`GET` y `PUT /local/avisos`). Los cambios de varias personas viajan en un solo pedido (así se puede pasar el aviso de
  una persona a otra); "Volver al default" borra la configuración propia de esa persona. WhatsApp se muestra
  deshabilitado con su aclaración: el backend lo rechaza (`canal_no_disponible`).

## Datos del local y mi cuenta

- `/local` (`manage_schedule`; solo lectura sin ese permiso): datos de contacto y horarios. El campo de anticipación
  máxima de reserva (`booking_max_advance_days`: entero de 1 a 365 días, 90 por defecto) lo edita solo el owner, con
  `PATCH /local/settings`; el backend la devuelve siempre en `GET` y `PATCH`, y un valor inválido es 422
  `anticipacion_maxima_invalida`.
- `/cuenta` (cualquier persona con sesión): cambiar la propia contraseña (`POST /cuenta/contrasena`) y el email
  (`POST /cuenta/email`; el enlace de confirmación llega al email nuevo y abre `/cuenta/confirmar-email`, que llama a
  `POST /cuenta/email/confirmar`). Ambos piden reautenticación: el owner o una sesión `aal2` manda su contraseña actual
  y un código TOTP reciente (sin él, 403 `reautenticacion_requerida`: no se navega a `/mfa/verificar`, se abre el diálogo de
  `useReautenticar` (`src/auth/Reautenticacion.tsx`), que verifica el código con `POST /auth/mfa/verificar` y reintenta
  una sola vez; si se cancela, no se hace el cambio); el staff sin segundo factor confirma solo con su contraseña actual. Al cambiar la contraseña se cierran las
  demás sesiones.

## Regla central: el navegador nunca habla con Supabase

Todo (login, MFA, invitación, datos) va contra `dashboard-backend` (ARCHITECTURE.md §3.1.5), que hace de proxy de
Supabase Auth. En este paquete no hay SDK de Supabase ni claves de Supabase. Lo hace cumplir:

- una regla de ESLint (`no-restricted-imports` sobre `@supabase/*`), y
- `src/seguridad.test.ts`, que falla si aparece una dependencia o un import de Supabase, un uso de
  `localStorage`/`sessionStorage` o una variable `VITE_` que no sea una de las permitidas.

Las únicas variables de entorno son públicas (Vite las incrusta en el bundle; nunca van secretos):

| Variable | Uso |
|---|---|
| `VITE_API_URL` | URL del `dashboard-backend`. |
| `VITE_SENTRY_DSN` | DSN de Sentry (público por diseño). Vacío = Sentry apagado. |
| `VITE_TURNSTILE_SITE_KEY` | Site key pública de Cloudflare Turnstile. Vacía = sin widget (login, invitación y recuperación de contraseña no mandan `turnstile_token`). |

## Dónde vive el token de sesión (decisión)

**En ningún lugar al que llegue el JavaScript.** El backend entrega la sesión en cookies `HttpOnly`, `Secure`,
`SameSite=Strict` (`__Host-dash_acceso` y `__Host-dash_refresco`) y nunca en el cuerpo de una respuesta. El frontend solo hace
`fetch(..., { credentials: "include" })` (`src/api/cliente.ts`). Consecuencias:

- No se guarda nada de la sesión en `localStorage` ni en `sessionStorage`: un XSS no puede robar el token. Las dos
  únicas cosas que se guardan no son credenciales: el negocio de la pestaña (`sessionStorage`,
  `src/api/negocioActivo.ts`) y la invitación que falta aceptar (`localStorage` con caducidad,
  `src/auth/invitacionPendiente.ts`). Cerrar sesión borra las dos.
- El estado de "quién soy" (`user_id`, `tenant_id`, `is_owner`, `aal`, `permisos` y `factor_mfa_id`) se pide a
  `GET /auth/sesion` al cargar la app y se mantiene en memoria. Con `factor_mfa_id` se puede confirmar una acción
  crítica con el código TOTP también después de recargar. Si el access token venció, se renueva con `POST /auth/refrescar` y se reintenta una vez.
- El paso de MFA pendiente tras el login o al cambiar de negocio (enrolar o verificar y el `factor_id`) también vive
  solo en memoria: si se recarga la página en medio del flujo, se pierde. Se descarta además al salir de esas pantallas,
  al entrar a un negocio y al perderse la sesión; con sesión abierta, las dos pantallas tienen un enlace para volver.
- Frontend y backend tienen que ser del mismo sitio (por ejemplo `panel.ejemplo.com` y `api.ejemplo.com`), si no el
  navegador no envía la cookie `SameSite=Strict`. El backend también exige que `DASHBOARD_ORIGIN` sea exactamente el
  origen de esta app (CORS con credenciales y comprobación de `Origin` en los métodos que escriben).
- Un 401 sin posibilidad de renovar equivale a sesión cerrada: se vuelve a `/login`.

## Flujo de autenticación y MFA (ARCHITECTURE.md §3.6)

`POST /auth/login` y `POST /auth/invitacion/aceptar` devuelven `siguiente_paso`:

- `listo`: se consulta `/auth/sesion` y se entra al panel.
- `verificar_mfa` (con `factor_id`): pantalla `/mfa/verificar`, pide el código de 6 dígitos.
- `enrolar_mfa` (owner sin factor): pantalla `/mfa/enrolar`, muestra el QR y la clave, y pide el primer código. Es la
  única pantalla a la que llega un owner con sesión `aal1`.

`RutaProtegida` manda a `/login` sin sesión y manda a MFA a un owner con `aal` distinto de `aal2`. Es experiencia de
usuario: la barrera real es el backend, que rechaza esas sesiones.

«Olvidé mi contraseña» (`/recuperar`, desde el login) pide el enlace; el email de recuperación debe apuntar a
`/recuperar/nueva#token_hash=...` (`supabase/templates/recovery.html`). Esa pantalla saca el token de la URL, fija la
contraseña (con el código de verificación si la cuenta tiene segundo factor) y manda a ingresar.

El mail de invitación debe apuntar a `/invitacion?token_hash=...` de esta app.

Quien ya tiene cuenta recibe en cambio `/invitaciones/{tenant_user_id}`: la pantalla manda `tenant_user_id` en el login
si todavía no hay sesión, llama a `POST /auth/invitaciones/{id}/aceptar`, renueva el token y entra al negocio.

## Varios negocios en una cuenta

Con más de uno se elige en cada ingreso (`/elegir-negocio`) y el encabezado permite cambiar sin cerrar sesión. El
negocio activo es por pestaña y viaja en `X-Negocio-Id` con cada pedido. Al cambiar se rehace el panel entero.

## Permisos y navegación

`src/layout/secciones.ts` es el registro de secciones del panel; cada una declara el `permission_key` (§2.4) que la
habilita. El owner ve todo; el resto, solo lo que tiene asignado. Ocultar una sección no protege nada: cada endpoint
del backend vuelve a chequear el permiso.

Los permisos salen del campo `permisos` de `GET /auth/sesion` (lista de `permission_key`).

## Sentry sin datos personales

`src/observabilidad/sentry.ts`: `dataCollection` con todo apagado (usuario, cookies, headers, cuerpos, query), sin trazas y un `beforeSend` (equivalente al `before_send`
de los backends) que elimina usuario, request (cookies, headers, cuerpo, URL), breadcrumbs y datos extra, y redacta
emails y teléfonos en los mensajes de error. Los datos de Sentry se guardan en EE.UU. (§6.1).

## Despliegue

`vercel.json` reescribe todas las rutas a `index.html` (SPA) y agrega cabeceras de seguridad (CSP, `nosniff`,
`X-Frame-Options`, `Referrer-Policy`). En Vercel: framework Vite, directorio raíz `apps/dashboard-frontend`,
variables `VITE_API_URL`, `VITE_SENTRY_DSN` y, opcional, `VITE_TURNSTILE_SITE_KEY`. La CSP es la misma política estricta de la web, sin `unsafe-inline` ni `unsafe-eval` (`src/seguridad.test.ts` fija el texto exacto): el propio origen, el backend (`https://api.agendemos.ar`) y la ingesta de Sentry (`https://*.ingest.us.sentry.io`) en `connect-src`, `https://challenges.cloudflare.com` solo en `script-src` y `frame-src`, y, en `img-src`, `blob:` (vista previa del logo antes de subirlo) y el host del proyecto de Supabase (`https://<proyecto>.supabase.co`, donde el bucket público `logos` sirve el logo guardado); si cambia el proyecto, hay que actualizar ese host en `vercel.json`.

**Sin patrones XSS ni navegación armada con datos** (ARCHITECTURE.md §3.8): las reglas de eslint (`no-restricted-syntax` y `no-restricted-globals`) y `src/seguridadXss.test.ts` (recorre las fuentes y prueba una lista de fragmentos de ataque; una vía nueva se agrega ahí) rechazan: `dangerouslySetInnerHTML`, `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval`, `new Function` y `javascript:`; un `href` JSX que no sea un literal ni un `mailto:` con una constante; el `to` de `<Link>`, `<NavLink>` y `<Navigate>` y el argumento de `navigate()` que no sean un literal o una plantilla que empiece con `/` (excepciones declaradas en `eslint.config.js`: `s.ruta`, `destinoMfa` y `rutaDe(...)`); un spread de props sobre `a`, `form`, `<Link>`, `<NavLink>` y `<Navigate>`; una propiedad `href` en un objeto (spread JSX, `createElement`); asignar `.href` o `location` (también con `['href']` o `['location']`); `setAttribute`; `open`, `location.assign` y `location.replace`; y `open`, `location`, `self`, `top` y `parent` como globales. La única excepción es `src/compartido/navegacion.ts`, el único módulo que navega hacia afuera: `irAUrlExterna` lanza un error si la URL no es `https` y recién entonces llama a `location.assign` (`src/compartido/navegacion.test.ts`). Límites: no se detecta una plantilla `/${x}` cuyo `x` empiece con `/` (los `x` son ids y slugs del propio sitio) ni el acceso al objeto global por un alias que no sea `window`, `self`, `globalThis`, `top`, `parent` o `document`.
