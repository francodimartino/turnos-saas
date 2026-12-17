# web-frontend

SPA de Vite + React + TypeScript (sin SSR) de la web pública de reservas (`agendemos.ar`, ARCHITECTURE.md §2.12). Está
prevista para Vercel (§5.3); todavía no se desplegó.

Rutas:

- `/`: landing comercial para negocios (propuesta, cómo funciona y contacto).
- `/privacidad`: texto **provisorio** de la política de privacidad, con un aviso visible. La versión de la política es
  la constante `VERSION_POLITICA` de `src/politica.ts`; se cambia ahí cuando se reemplace el texto.
- `/<slug>`: la página de un negocio. Consulta `GET /negocios/{slug}` y muestra "cargando", el nombre del negocio, "esta
  página no está disponible" (el backend responde 404) o un error con el botón "Reintentar" (sin conexión, 5xx o una
  respuesta que no es JSON). Un nombre reservado (`/precios`, `/contacto`...) o con formato inválido nunca se trata como
  negocio, no se consulta y muestra "no encontramos esta página". Un slug anterior lleva al vigente y la barra de
  direcciones queda con el vigente (ver "Cliente de API").

## Cliente de API

`src/api/` es la única puerta al `web-backend`:

- `generado/contrato.ts`: tipos generados de `contratos/web-backend.openapi.json` (`npm run api:generar`; no se edita a
  mano). `npm run api:verificar` falla si no coinciden con el contrato y `src/api/contrato.test.ts` también. Orden al
  cambiar una ruta del backend: `python scripts/contrato_openapi.py` y después `npm run api:generar` acá.
- `cliente.ts`: `solicitar<T>` y `solicitarSinContenido`, con tiempo máximo (15 s), `credentials: "include"` y sin
  `Authorization`: la sesión es una cookie `HttpOnly` por negocio que el JavaScript nunca lee. Los errores del backend
  (`{detail: {codigo, mensaje}}`) salen como `ErrorApi` (`estado`, `codigo`, `campos`, `horasPlazo`, `slugVigente` y
  `reintentarEnSeg`, de `Retry-After`); la red caída, el tiempo agotado y una respuesta que no es JSON, como `ErrorRed`.
- `negocios.ts`: `verNegocio(slug)`. Con un slug anterior el backend responde 301 y `fetch` lo sigue solo hasta el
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
- **CSP** (`vercel.json`): el propio origen, el backend de la web (`https://reservas-api.agendemos.ar`) y el envío de
  errores a Sentry; sin `unsafe-inline` ni `unsafe-eval`. `src/seguridad.test.ts` fija la política exacta.

## Variables de entorno

Públicas (Vite las incrusta al compilar):

- `VITE_API_URL`: origen del `web-backend` (`https://reservas-api.agendemos.ar`; en local, `http://localhost:8000`).
  Solo el origen, `https` (`http` solo hacia localhost). Si es inválida falla `vite build` y `vite`; si falta, falla el
  build de Vercel y la página al abrirse. Copiá `.env.example` a `.env.local` para desarrollar.
- `VITE_SENTRY_DSN`: vacío = Sentry apagado.
