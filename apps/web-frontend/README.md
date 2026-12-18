# web-frontend

SPA de Vite + React + TypeScript (sin SSR) de la web pública de reservas (`agendemos.ar`, ARCHITECTURE.md §2.12). Está
prevista para Vercel (§5.3); todavía no se desplegó.

Rutas:

- `/`: landing comercial para negocios (propuesta, cómo funciona y contacto).
- `/privacidad`: texto **provisorio** de la política de privacidad, con un aviso visible. La versión de la política es
  la constante `VERSION_POLITICA` de `src/politica.ts`; se cambia ahí cuando se reemplace el texto.
- `/<slug>`: la página de un negocio. Consulta `GET /negocios/{slug}` y muestra "cargando" (con el lugar del
  encabezado y las opciones reservado, para que nada salte), "esta página no está disponible" (el backend responde 404) o
  un error con el botón "Reintentar" (sin conexión, 5xx o una respuesta que no es JSON). Un nombre reservado
  (`/precios`, `/contacto`...) o con formato inválido nunca se trata como negocio, no se consulta y muestra "no encontramos
  esta página". Un slug anterior lleva al vigente y la barra de direcciones queda con el vigente (ver "Cliente de API").
  Con el negocio cargado muestra el logo (o la inicial si no tiene o no carga), nombre, dirección y quiénes atienden, y
  tres pasos: servicio (precio y duración), profesional (o "Cualquiera") y día y hora. Al elegir un horario se ve el
  resumen del turno con el botón "Reservar este horario" (ver "Reserva con código por email").

## Página del negocio

- **Colores** (`src/paginas/negocio/colores.ts`): los dos colores del negocio se validan como `#RRGGBB` antes de usarse; uno
  inválido o ausente cae al de la marca. Se aplican solo como variables CSS (`--principal`, `--secundario`...), nunca como
  texto de estilo. El texto sobre cada color es blanco o negro, el de más contraste (siempre AA, 4,5:1), y el "acento"
  (bordes, foco, estado elegido) es el principal oscurecido hasta 4,5:1 sobre el fondo de la página. Lo elegido se distingue
  por relleno, borde y tilde, no solo por el color.
- **Logo**: solo una URL `https`; la CSP (`vercel.json`) permite en `img-src` únicamente el host exacto del proyecto de
  Supabase Storage (`https://<proyecto>.supabase.co`); si cambia el proyecto hay que actualizarlo ahí y en
  `src/seguridad.test.ts`.
- **Horarios**: se piden de hoy a 30 días adelante (el máximo de un pedido del backend) y se muestran en la zona horaria del
  negocio, nunca la del navegador. "Cualquiera" pide los horarios de cada profesional del servicio (hasta 3 pedidos a la vez)
  y junta los que coinciden, guardando quién tiene cada uno; si algún pedido falla se muestran los demás con un aviso. Al
  pasar la medianoche del negocio se vuelve a consultar con el día nuevo. Al cambiar servicio o profesional se descarta lo
  elegido después y los pedidos en vuelo.
- **`src/paginas/negocio/horarios/`**: el selector de día y hora (`SelectorDeHorarios`), el formato de fechas en la zona del
  negocio y los mensajes de error de horarios. El selector no conoce el endpoint: recibe el estado de la consulta
  (`useHorarios` la hace). Hoy solo lo usa esta página; si otra pantalla lo necesita, pasa a `src/compartido/`.
- **Elección y nueva consulta**: al volver a pedir los horarios (Reintentar, cambio de día a medianoche) el horario elegido se
  revalida contra la respuesta nueva: si sigue libre se conserva con sus profesionales actuales; si no, se limpia con un aviso.
  Los datos de la elección nunca van a la URL ni a ningún almacenamiento.

## Reserva con código por email

`src/paginas/negocio/reserva/` (`FlujoDeReserva.tsx`) lleva el horario elegido hasta la reserva:

1. **Sesión.** `GET /negocios/{slug}/sesion` (`consultarSesion` en `src/api/sesion.ts`): un 401 es "no hay sesión". Con sesión
   se saltea el código y solo se confirma; si la ficha no tiene nombre, teléfono o la aceptación de la política (422
   `datos_requeridos` o `consentimiento_requerido`) se pide ese formulario, sin email.
2. **Datos y consentimiento** (sin sesión): nombre, teléfono, email y la casilla de la política (sin marcar, con enlace a
   `/privacidad` en otra pestaña para no perder lo escrito; se manda `VERSION_POLITICA`). El teléfono se normaliza a E.164
   argentino con las mismas reglas del servidor (`telefono.ts`, contrastado caso por caso con `normalizar_e164`) y el email
   se recorta y pasa a minúsculas antes de enviar; los errores se muestran antes de pedir nada.
3. **Turnstile** (`WidgetTurnstile.tsx`, copia del que usan el dashboard y el admin: no hay paquete compartido entre apps) y
   `POST /codigos`. El token es de un solo uso: si el pedido falla, el desafío se reinicia.
4. **Código** de 6 dígitos (`inputmode="numeric"`, `autocomplete="one-time-code"`; acepta "123 456") y `POST /sesion`. Ante
   cualquier rechazo (401) el mensaje es el mismo, sin intentos restantes ni motivo; el 429 `demasiados_intentos` tiene su
   texto con la espera. En los dos casos se puede pedir un código nuevo y lo escrito se conserva.
5. **Reserva** (`POST /reservas`). Con "Cualquiera", si el primer profesional se ocupó recién se prueba con el siguiente. Si
   el horario ya pasó, se avisa sin pedirle nada al servidor. Un horario ocupado o fuera de rango lleva de vuelta a elegir
   (con los horarios nuevos y lo escrito intacto). El resultado distingue "confirmado" de "pendiente de aprobación".

Cada botón se deshabilita mientras su pedido está en vuelo y un segundo toque no manda otro. Lo escrito vive solo en la
memoria de la pantalla: nada va a `localStorage`, `sessionStorage`, la URL ni Sentry, y el código del frontend nunca lee la
cookie de sesión (`HttpOnly`).

## Cliente de API

`src/api/` es la única puerta al `web-backend`:

- `generado/contrato.ts`: tipos generados de `contratos/web-backend.openapi.json` (`npm run api:generar`; no se edita a
  mano). `npm run api:verificar` falla si no coinciden con el contrato y `src/api/contrato.test.ts` también. Orden al
  cambiar una ruta del backend: `python scripts/contrato_openapi.py` y después `npm run api:generar` acá.
- `cliente.ts`: `solicitar<T>` y `solicitarSinContenido`, con tiempo máximo (15 s), `credentials: "include"` y sin
  `Authorization`: la sesión es una cookie `HttpOnly` por negocio que el JavaScript nunca lee. Los errores del backend
  (`{detail: {codigo, mensaje}}`) salen como `ErrorApi` (`estado`, `codigo`, `campos`, `horasPlazo`, `slugVigente` y
  `reintentarEnSeg`, de `Retry-After`); la red caída, el tiempo agotado y una respuesta que no es JSON, como `ErrorRed`.
- `negocios.ts`: `verNegocio(slug)` y `verHuecos(slug, consulta)`. Con un slug anterior el backend responde 301 y `fetch` lo sigue solo hasta el
  vigente (el 301 lleva CORS), así que `Negocio.slug` es siempre el vigente y la pantalla reemplaza la dirección.
- `entorno.ts`: valida `VITE_API_URL`.

## Comandos

```
npm ci            # instala con el lockfile (versiones fijas)
npm run dev       # servidor de desarrollo en http://localhost:5173
npm run lint      # eslint
npm run typecheck # tsc --noEmit
npm run build     # typecheck + build de producción en dist/
npm run api:generar   # regenera los tipos desde el contrato del backend
npm run api:verificar # falla si los tipos no coinciden con el contrato
npm test          # vitest (componentes con Testing Library)
```

Requiere Node 20.19 o superior.

## Reglas

- **Nombres reservados de slug**: `src/slugs/reservados.ts`. Es la misma lista que `slug_reservado()` en la base y
  `SLUGS_RESERVADOS` de `platform_admin`; `tests/test_listas_sincronizadas.py` las compara.
- **Sentry sin datos personales** (`src/observabilidad/sentry.ts`): `CAMPOS_PII` incluye los campos de `PII_CAMPOS` de
  Python más `codigo` y `token`; el mismo test lo compara.
- **Nada de datos de personas en el navegador**: ni `localStorage` ni `sessionStorage` (lo impide eslint y
  `src/seguridad.test.ts`). La sesión va en una cookie `HttpOnly` del backend.
- **Estructura**: `src/paginas/` (una por pantalla) y `src/compartido/` (lo usado por 2 o más páginas).
- **CSP** (`vercel.json`): el propio origen, el backend de la web (`https://reservas-api.agendemos.ar`), el host de Supabase Storage para el logo, Turnstile
  (`https://challenges.cloudflare.com` solo en `script-src` y `frame-src`) y el envío de errores a Sentry; sin `unsafe-inline` ni `unsafe-eval`. `src/seguridad.test.ts` fija la política exacta.

## Variables de entorno

Públicas (Vite las incrusta al compilar):

- `VITE_API_URL`: origen del `web-backend` (`https://reservas-api.agendemos.ar`; en local, `http://localhost:8000`).
  Solo el origen, `https` (`http` solo hacia localhost). Si es inválida falla `vite build` y `vite`; si falta, falla el
  build de Vercel y la página al abrirse. Copiá `.env.example` a `.env.local` para desarrollar.
- `VITE_SENTRY_DSN`: vacío = Sentry apagado.
- `VITE_TURNSTILE_SITE_KEY`: site key pública del widget de Turnstile que se muestra al pedir el código por email. Va en par con
  `TURNSTILE_SECRET_KEY` del `web-backend`. Vacía = no se carga el widget ni se manda token (solo para desarrollo local: con la
  secret en el backend, nadie podría pedir códigos).
