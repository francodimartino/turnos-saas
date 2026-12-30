# Diagrama: límites de confianza y puntos de entrada

Es la vista de seguridad del sistema desplegado. Los controles de los proveedores (Cloudflare, Supabase, Render) son los que prevé `docs/deploy.md`: los marcados como **previstos** se crean o se confirman el día del deploy y todavía no existen. Los nodos de Render llevan el nombre exacto del servicio en
`render.yaml`; un test verifica que no sobre ni falte ninguno.

## Diagrama

```mermaid
flowchart LR
    subgraph internet["Zona no confiable: Internet"]
        cliente["Cliente final por web"]
        clienteTg["Cliente final por Telegram"]
        staff["Owner y staff del negocio"]
        franco["Administrador de plataforma"]
        atacante["Cualquier visitante o atacante"]
    end

    subgraph borde["Borde: DNS y proxy"]
        cf["Cloudflare: DNS, WAF, una regla de rate limiting combinada, prevista para el deploy, Turnstile"]
    end

    subgraph vercel["Vercel: frontends estaticos, sin secretos"]
        feWeb["web-frontend: agendemos.ar"]
        feDash["dashboard-frontend: app.agendemos.ar"]
        feAdmin["admin-frontend: admin.agendemos.ar"]
    end

    subgraph render["Render, region virginia: backends y jobs"]
        webb["turnos-web-backend"]
        dash["turnos-dashboard-backend"]
        adm["turnos-admin-backend"]
        bot["turnos-bot"]
        env["turnos-enviador"]
        purga["turnos-job-purga"]
        venc["turnos-job-vencimiento"]
    end

    subgraph supabase["Supabase, region us-east-1 (EE.UU.): datos y cuentas"]
        pg[("Postgres: RLS, FORCE RLS, roles de minimo privilegio")]
        auth["Auth: login, MFA TOTP, claims"]
        stor["Storage: bucket publico de logos"]
    end

    subgraph terceros["Terceros con datos"]
        resend["Resend: email"]
        tg["Telegram Bot API"]
        gcal["Google Calendar"]
        sentry["Sentry, EE.UU.: errores sin datos personales"]
    end

    subgraph ops["Operacion"]
        uptime["UptimeRobot: monitor externo de salud"]
        gha["GitHub Actions: backup nocturno (previsto, workflow deshabilitado)"]
        r2[("Cloudflare R2: backup cifrado con age, incluye auth (previsto, hoy no existe)")]
        casillas["Casillas seguridad@ y hola@: proveedor a definir"]
    end

    atacante -.->|"intenta llegar a cualquier entrada"| cf
    atacante -.->|"/auth/v1 directo con la clave anonima, sin pasar por el proxy"| auth
    atacante -.->|"pooler de Postgres: Network Restrictions y SSL obligatorio"| pg
    atacante -.->|"Data API rest/v1 y graphql/v1: sin privilegios, a desactivar y verificar en el deploy"| pg
    atacante -.->|"lectura publica de logos"| stor
    cliente --> feWeb
    staff --> feDash
    franco --> feAdmin
    feWeb -->|"HTTPS, cookie de sesion"| cf
    feDash -->|"HTTPS, cookie de sesion"| cf
    feAdmin -->|"HTTPS, cookie de sesion"| cf
    clienteTg --> tg
    tg -->|"webhook con secreto por negocio"| cf
    cf -->|"cabecera secreta de origen"| webb
    cf -->|"cabecera secreta de origen"| dash
    cf -->|"cabecera secreta de origen"| adm
    cf -->|"cabecera secreta de origen; el bot además valida el secreto del negocio"| bot

    webb -->|"rol web_reservas, TLS"| pg
    dash -->|"rol dashboard_service, TLS"| pg
    adm -->|"roles platform_admin y platform_admin_readonly, TLS"| pg
    bot -->|"rol bot_service, TLS"| pg
    env -->|"rol enviador, TLS"| pg
    purga -->|"rol purge_job, TLS"| pg
    venc -->|"rol scheduler_job, TLS"| pg

    dash -->|"proxy de login y MFA, invitaciones"| auth
    adm -->|"proxy de login y MFA, alta del owner"| auth
    purga -->|"eliminar cuentas no compartidas"| auth
    dash -->|"subir y borrar logo"| stor
    purga -->|"borrar logo"| stor
    adm -->|"JWT firmado, clave publica JWKS"| auth

    webb -->|"codigo de acceso"| resend
    dash -->|"emails de la cuenta"| resend
    adm -->|"avisos de alta y baja de un factor MFA"| resend
    env -->|"avisos de turnos"| resend
    env -->|"avisos de turnos"| tg
    bot -->|"respuestas del chat"| tg
    env -->|"sincroniza eventos"| gcal
    dash -->|"crea, mueve y confirma eventos con datos del cliente; limpieza al anonimizar"| gcal
    gcal -->|"vuelta de OAuth: redirige al navegador con code y state"| feDash
    feDash -->|"POST /calendar/callback con code y state, cookie de sesion"| cf
    bot -->|"sincroniza eventos con datos del cliente"| gcal
    dash -->|"avisos directos"| tg
    webb -->|"verifica Turnstile"| cf
    dash -->|"verifica Turnstile"| cf
    adm -->|"verifica Turnstile"| cf
    webb -->|"denuncia pública, por email"| resend
    resend -->|"entrega en seguridad@"| casillas
    auth -->|"SMTP de Supabase Auth"| resend
    purga -->|"limpia eventos"| gcal

    webb -.->|"errores sin datos personales"| sentry
    dash -.-> sentry
    adm -.-> sentry
    bot -.-> sentry
    env -.-> sentry
    purga -.->|"monitor de cron"| sentry
    venc -.->|"monitor de cron"| sentry

    uptime -->|"GET /health"| bot
    uptime -->|"GET /health"| webb
    uptime -->|"GET /health"| env
    uptime -->|"GET /health"| dash
    uptime -->|"GET /health"| adm
    gha -->|"pg_dump, cifrado en el runner"| pg
    gha -->|"solo el archivo cifrado (previsto)"| r2

    feWeb -.->|"imagen del logo"| stor
    feWeb -.->|"errores del navegador"| sentry
    feDash -.->|"errores del navegador"| sentry
    feAdmin -.->|"errores del navegador"| sentry
```

## Límites de confianza

| Límite | De un lado | Del otro | Qué lo guarda |
|---|---|---|---|
| Internet a Cloudflare | Cualquier visitante | Borde del sistema | WAF y **una regla de rate limiting combinada, prevista: se crea en el deploy y todavía no existe** (plan Free, por IP, 100 pedidos en 10 segundos: toda la API de reservas, `/auth/*` del panel y del administrador y el webhook del bot; no cubre el resto de la API del panel). **Previsto, todavía no existe:** una regla de WAF para `bot.` que solo deja pasar `POST` a `/api/bot/telegram/*` desde las redes de Telegram y los `GET`/`HEAD` de `/health` (`docs/deploy.md`), Turnstile en login, al aceptar una invitación, al pedir y al fijar la recuperación de contraseña, al pedir el código de la web y al denunciar un negocio |
| Cloudflare a Render | Pedidos que llegan a un backend | Código de la aplicación | En los cuatro servicios públicos (bot, web, panel del negocio y administración), cabecera secreta de origen (`ORIGEN_CABECERA_NOMBRE` y `ORIGEN_CABECERA_SECRETO`; el servicio la exige en el código, pero la regla de Cloudflare que la agrega y la carga de las variables en Render se hacen en el deploy y se verifican con el checklist de `docs/deploy.md`): quien le pega directo a `onrender.com` recibe 403 y no esquiva los topes por IP. `/health` queda exento. El bot, además de esa cabecera, acepta solo webhooks con el secreto del negocio |
| Frontend a backend | Navegador de la persona | Backend de su producto | Cookie `HttpOnly`, `Secure`, `SameSite=Strict`; CORS acotado a un solo origen; CSP estricta en los tres frontends |
| Internet a Supabase | Cualquier visitante o atacante con el host público del proyecto | Auth, Storage, la Data API y el pooler de Postgres de Supabase, sin pasar por Cloudflare | Auth: signup desactivado, MFA, límites de Supabase y HaveIBeenPwned (según el plan); Storage: solo lectura anónima; Postgres: Network Restrictions por IP, SSL obligatorio y roles de mínimo privilegio. Data API (`rest/v1` y `graphql/v1`): la app no la usa y los roles `anon` y `authenticated` no tienen ningún privilegio sobre las tablas de `public`; desactivarla en el panel es un control **a verificar en el deploy** (`docs/deploy.md`, "Data API") |
| Backend a base | Código de cada servicio | Postgres | Un rol de login por servicio con el mínimo privilegio, TLS obligatorio con verificación del certificado (`sslmode=verify-full`), RLS y FORCE RLS en todas las tablas |
| Tenant a tenant | Un negocio | Otro negocio | RLS por `tenant_id` más filtro en la aplicación; el aislamiento lo prueba pgTAP en el CI cuando la PR toca la base, Python o los tests |
| Backend a terceros | Servicios propios | Resend, Telegram (el bot, el enviador y el panel del negocio), Google, Supabase Auth, Sentry, Cloudflare Turnstile (verificación del captcha desde los tres backends públicos) | Cliente HTTP con transporte seguro y destinos fijos; filtro de datos personales y credenciales antes de enviar a Sentry y a los logs |
| Operación a producción | Máquina de Franco y GitHub Actions | Base y backups | Contraseñas y claves en el gestor de contraseñas y en los secretos de cada panel; backup cifrado con una clave pública (la privada no está en el repo ni en GitHub); **el backup externo es previsto: el workflow del backup externo está deshabilitado y hoy no existe ninguna copia**; cuando exista llevará también el esquema `auth` |

## Puntos de entrada

Todo lo que acepta tráfico de Internet, incluidos los puntos públicos de Supabase (Auth, Data API, Storage y pooler), cuyo host (el *project ref*) es público porque está en la CSP de los frontends. Los Cron Jobs y el enviador no reciben pedidos de personas.

| Entrada | Dirección | Servicio | Quién la usa | Autenticación |
|---|---|---|---|---|
| Web de reservas (estático) | `agendemos.ar` | Vercel, solo DNS | Cliente final | Ninguna (página pública) |
| API de la web de reservas | `reservas-api.agendemos.ar` | `turnos-web-backend` | Cliente final | Sesión por email con código de 6 dígitos y Turnstile al pedirlo |
| Panel del negocio (estático) | `app.agendemos.ar` | Vercel, solo DNS | Owner y staff | Ninguna (página pública) |
| API del panel del negocio | `api.agendemos.ar` | `turnos-dashboard-backend` | Owner y staff | Supabase Auth con cookie propia; MFA obligatorio para el owner |
| Recuperar la contraseña del panel | `api.agendemos.ar`, `POST /auth/recuperar` y `POST /auth/recuperar/confirmar` | `turnos-dashboard-backend` | Cualquiera, sin sesión | Pedir el enlace: Turnstile (`recuperar_contrasena`), tope por IP y por email (3 por hora) y respuesta uniforme `202`, exista o no la cuenta. Confirmar: Turnstile (`nueva_contrasena`), tope por IP, enlace de Supabase de un solo uso y con vencimiento, código TOTP si la cuenta tiene factor (con el tope por cuenta de códigos), política de contraseñas, cierre de todas las sesiones y aviso por email. No abre sesión |
| Panel de administración (estático) | `admin.agendemos.ar` | Vercel, solo DNS | Administrador de plataforma | Ninguna (página pública) |
| API del panel de administración | `admin-api.agendemos.ar` | `turnos-admin-backend` | Administrador de plataforma | Supabase Auth con MFA obligatorio y reautenticación TOTP en las acciones críticas |
| Webhook de Telegram | `bot.agendemos.ar` | `turnos-bot` | Telegram | Cabecera `X-Telegram-Bot-Api-Secret-Token`, un secreto por negocio; regla de WAF que lo limita a las redes de Telegram, **prevista para el deploy** |
| Denuncia pública de un negocio | `reservas-api.agendemos.ar`, `POST /negocios/{slug}/reportes` | `turnos-web-backend` | Cualquier visitante, sin cuenta | Turnstile y topes por IP y por IP y negocio; el texto llega por email a `seguridad@agendemos.ar` y no se guarda en la base |
| Verificación de salud | `/health` de cada servicio web | Todos los servicios web | Render y UptimeRobot | Ninguna; devuelve solo estado y commit desplegado |
| API de Supabase Auth | `<ref>.supabase.co/auth/v1` | Supabase Auth | Quien tenga la clave anónima (pública por diseño) | Signup desactivado (`enable_signup = false`: solo se entra por invitación), sin providers sociales ni login anónimo, MFA TOTP obligatorio para owners y administradores, límites propios de Supabase Auth. **No pasa por Cloudflare**: los topes por IP y email y Turnstile del proxy no se aplican a una llamada directa (ver [`modelo-amenazas.md`](modelo-amenazas.md), sección 1) |
| Data API de Supabase (PostgREST y GraphQL) | `<ref>.supabase.co/rest/v1` y `<ref>.supabase.co/graphql/v1` | Supabase (PostgREST) | Quien tenga la clave anónima (pública por diseño) | La app no la usa. `anon` y `authenticated` no tienen ningún privilegio sobre `public` (inventario de privilegios; el único resto es `graphql_public.graphql`, administrada por Supabase y sin acceso a ninguna tabla). `supabase/config.toml` expone `public` y `graphql_public`; **desactivar la Data API en el panel es un control a verificar el día del deploy**: `curl "$SUPABASE_URL/rest/v1/tenants?select=id"` con la clave anónima debe dar error de permisos (`42501`), nunca filas (`docs/deploy.md`) |
| Storage público de logos | `<ref>.supabase.co/storage/v1` | Supabase Storage | Cualquier visitante (lectura) | Bucket público de solo lectura anónima; la escritura solo la hacen los backends con su clave `sb_secret_`; solo PNG, JPG o WebP validados por sus bytes |
| Postgres y pooler | `<host-del-pooler>:5432` y `6543` | Supabase Postgres | Los servicios y quien conozca el host | **Network Restrictions** con las IP de salida de Render y del backup, SSL obligatorio (`Enforce SSL`) y `sslmode=verify-full` del lado de los servicios; contraseña propia por rol; RLS y FORCE RLS. Son obligatorias y se verifican el día del deploy (`docs/deploy.md`) |
| Vuelta de OAuth de Google (la página) | `app.agendemos.ar/calendar/callback` | `dashboard-frontend`, estático en Vercel | Owner o staff | Ninguna: es una página pública que lee `code` y `state` de la URL y los reenvía a la API |
| Vuelta de OAuth de Google (la API) | `POST api.agendemos.ar/calendar/callback` | `turnos-dashboard-backend` | Owner o staff con sesión | Cookie de sesión, chequeo de `Origin`, `state` firmado (`CALENDAR_OAUTH_STATE_SECRET`, 10 minutos) atado al negocio y al usuario que inició la conexión, y un nonce de un solo uso. El `GET` de esa ruta no hace nada |

`turnos-enviador` no tiene dominio: nadie lo llama, solo se consulta su `/health`.

Entradas que **no** son del sistema pero lo afectan: el panel de cada proveedor (Render, Vercel, Cloudflare, Supabase,
GitHub, Resend, Sentry), accesibles solo con la cuenta de Franco; el segundo factor en cada una es **previsto**, a confirmar el día del deploy (`docs/deploy.md`, "Cuentas de los proveedores") y hasta entonces no se da por hecho. Ver [`claves.md`](claves.md).
