# Inventario de activos y proveedores

Todo lo que el producto necesita para funcionar, con su dueño, los datos que toca y cómo se sale de él. El **dueño** de
cada activo es Franco Di Martino (cuenta personal de administración de cada proveedor). Cuando se sume otra persona con
acceso, se agrega una columna con su nombre y su alcance.

El día del deploy esta lista se cruza con la zona DNS, el panel de cada proveedor y la facturación: no puede haber un
activo sin fila acá ni una fila sin activo.

> **Qué está confirmado y qué no.** Lo que depende de cómo Franco configure las cuentas de cada proveedor (segundo
> factor, plan contratado, SPF y DKIM, permisos de los tokens) es lo **previsto** en `docs/deploy.md`: se **confirma el
> día del deploy** con la lista de verificación, y hasta entonces no se da por hecho.

## Servicios de Render

Región `virginia` para todos (EE.UU. este), la misma zona que la base de Supabase (`us-east-1`). Un test compara estas filas con
`render.yaml`: nombre, tipo y plan.

| Servicio | Tipo | Plan | Región | Rol de base | Datos que maneja | Dueño | Plan de salida |
|---|---|---|---|---|---|---|---|
| `turnos-bot` | web | starter | virginia | `bot_service` | Mensajes del chat con el cliente, identificador de Telegram, turnos del negocio | Franco | Imagen de Python estándar: se mueve a cualquier hosting que ejecute `uvicorn`; hay que repetir las variables de entorno y apuntar el webhook |
| `turnos-dashboard-backend` | web | starter | virginia | `dashboard_service` | Clientes (con las notas internas), turnos, staff, lista de espera, enlaces privados (su hash), registro de envíos manuales, configuración del negocio, logos | Franco | Igual que el bot; las cookies exigen mantener el dominio registrable común |
| `turnos-admin-backend` | web | starter | virginia | `platform_admin` y `platform_admin_readonly` | Datos de plataforma: negocios, owners, auditoría; acceso de lectura a los datos de los negocios para soporte | Franco | Igual que el bot |
| `turnos-web-backend` | web | starter | virginia | `web_reservas` | Email, nombre y teléfono del cliente que reserva, códigos de acceso (solo su hash), sesiones (solo su hash), pedidos de lista de espera, avisos de hueco y confirmaciones de asistencia | Franco | Igual que el bot |
| `turnos-enviador` | web | starter | virginia | `enviador` | Contenido y destinatario de los avisos (email, Telegram), eventos de Calendar | Franco | Igual que el bot; sin él los avisos quedan pendientes y se retoman al volver |
| `turnos-job-purga` | cron | starter | virginia | `purge_job` | Ids de negocios y de personas a borrar; cuentas de Auth que no son de otro negocio; logos | Franco | Cualquier planificador de tareas que ejecute `python -m jobs_purga` a diario |
| `turnos-job-vencimiento` | cron | starter | virginia | `scheduler_job` | Solo ids y conteos: vence turnos pendientes cada 15 minutos y poda los datos efímeros de la web, las sesiones del bot, el outbox cerrado, la lista de espera, los enlaces de turno y el registro de envíos manuales | Franco | Cualquier planificador que ejecute `python -m jobs_vencimiento` |

Todos los servicios están en el plan `starter`, siempre encendidos: no se duermen por falta de tráfico.

## Proveedores y servicios externos

"Datos" es lo que el proveedor llega a ver o guardar. El contacto de cada uno es el soporte de la cuenta de Franco en su
panel; no hay un contacto comercial dedicado. Los plazos de retención de cada uno están en [`mapa-datos.md`](mapa-datos.md).

| Proveedor | Para qué | Datos | Permisos y credenciales | Plan | Plan de salida |
|---|---|---|---|---|---|
| Supabase | Base Postgres, Auth (login y MFA), Storage de logos y Vault de secretos de integraciones. Región `us-east-1` (EE.UU. este, North Virginia), la decidida: el proyecto de producción se crea ahí antes del deploy (`docs/deploy.md`) | Toda la base, con los datos personales de clientes y staff | Una clave secreta de la Auth Admin API por servicio que la usa; un rol de login por servicio; la clave anónima del proxy de login | Free hasta antes del piloto, luego Pro con backups diarios | Postgres estándar: se restaura el volcado en otra base, se reemplaza Auth por otro proveedor de identidad (cuesta migrar usuarios y factores MFA). El esquema `vault` no sale en el backup externo a R2 (el de Supabase, previsto, sí lo lleva cifrado): las credenciales de integraciones se vuelven a cargar |
| Render | Ejecuta los siete servicios | Variables de entorno (claves y cadenas de conexión), logs estructurados sin datos personales | Acceso al panel con la cuenta de Franco; GitHub conectado solo a este repositorio; sin autodeploy | Hobby (workspace); planes por servicio en la tabla de arriba | Ver la columna de salida de cada servicio |
| Vercel | Entrega los tres frontends estáticos | Variables públicas del build; ningún secreto. Recibe la IP y las rutas que pide cada visitante (incluidas `/<slug>/mis-turnos`, `/<slug>/turno` y `/<slug>/hueco`; el token de los enlaces privados va en el fragmento y no llega) en sus registros de acceso; no guarda datos de la base | Acceso al panel con la cuenta de Franco | Según el proyecto | Cualquier hosting de archivos estáticos con las mismas variables de build |
| Cloudflare | DNS, proxy delante de los backends, WAF, una regla de rate limiting combinada (reservas-api, `/auth/*` de los paneles y webhook del bot; prevista para el deploy, todavía no creada), una regla de WAF para el webhook del bot (prevista para el deploy, todavía no creada), Turnstile, y R2 para el backup | Tráfico de los backends (pasa en claro por el proxy), IP de los visitantes | Cuenta con segundo factor; reglas de cabecera de origen; token de R2 limitado a un bucket | Free | DNS y proxy se reemplazan por otro proveedor; Turnstile por otro captcha (cambia el par de claves). El backup se puede mover a cualquier almacenamiento compatible con S3 |
| Cloudflare R2 | Guardará el backup nocturno cifrado (**previsto: el workflow del backup externo está deshabilitado y el bucket todavía no está configurado**) | `pg_dump` de toda la base salvo `vault` (clientes, turnos, auditoría **y el esquema `auth`: emails de acceso, hashes de contraseña y factores TOTP**), cifrado con age; sin la clave privada no se abre | Token de API con permiso **Object Read & Write** limitado al bucket. **En R2 ese permiso también permite borrar objetos**: un token filtrado puede borrar los backups. Control pendiente: bucket lock o retención en R2 (no está activado); hoy la expiración de 30 días es una regla del ciclo de vida del bucket | Según uso | Otro bucket compatible con S3: se cambian los secretos del workflow |
| Resend | Email: código de acceso de la web, avisos de turnos, emails de la cuenta y SMTP de Supabase (este SMTP está a configurar en el deploy) | Dirección de destino y contenido de cada email | Claves de API separadas por servicio; dominio verificado con SPF y DKIM | Según volumen | Otro proveedor de email transaccional: cambia el cliente y se verifican SPF y DKIM de nuevo |
| Telegram | Canal del bot con el cliente final | Mensajes del chat, identificador de la cuenta | Un bot y un secreto de webhook por negocio, guardados en el Vault | Gratis | Sin alternativa directa: el canal se reemplaza por la web de reservas u otro canal |
| WhatsApp (Meta) | Los mensajes que el negocio manda a mano desde su propio WhatsApp, abriendo un enlace `wa.me` que arma el panel. No hay cuenta ni integración de la plataforma | Teléfono del cliente y texto del mensaje, con el enlace privado | Ninguna credencial | Sin costo para la plataforma | El panel deja de armar el enlace; el texto se puede mandar por otro medio |
| Google Calendar | Refleja los turnos en la agenda del negocio | Eventos de los turnos en el calendario que el negocio conectó: título y descripción con el servicio y **el nombre del cliente** (nunca teléfono ni email), y las horas; tras anonimizar, texto neutro ("Turno (cliente anonimizado)") | Cliente OAuth de producción y un token por conexión (en el Vault); un cliente distinto por entorno | Gratis | Desconectar el calendario de cada negocio; los eventos quedan en su cuenta de Google |
| Sentry | Reporte de errores y monitor de los Cron Jobs. Región de datos EE.UU. | Errores filtrados: sin teléfono, nombre, mensajes, tokens ni IP | Un DSN por servicio (no es secreto fuerte pero no se versiona) | Developer (gratis) | Se apaga vaciando el `SENTRY_DSN`; el producto funciona igual |
| UptimeRobot | Monitor externo de `/health` de los servicios siempre activos y alerta por email | Solo el estado y el commit desplegado | Cuenta de Franco | Gratis | Cualquier monitor de URL; Render envía además su propio aviso de fallo |
| GitHub | Código, CI, backup nocturno (Actions; previsto, hoy deshabilitado) y secretos del backup (previstos) | Código del producto; secretos del workflow de backup | Cuenta de Franco con segundo factor; secretos cargados con `gh secret set`; el repositorio es **privado** (`ARCHITECTURE.md` §5.4.2; se hace privado antes del deploy), pero igual no puede haber secretos ni datos reales en el código ni en el historial | Free | Cualquier forja Git; hay que mover el CI y el workflow de backup |
| Cloudflare Email Routing: reenvío de `seguridad@` y `hola@` (**previsto para el día del deploy, todavía no configurado**) | Recibir correo en `agendemos.ar` y reenviarlo a una casilla existente; Resend solo envía | Pedidos de derechos de las personas, denuncias públicas de negocios y reportes de vulnerabilidades, con los datos que escriba cada remitente | Regla de reenvío en la zona de Cloudflare, con la cuenta de Franco y segundo factor; los MX y el TXT de recepción los agrega el servicio | Free | La casilla de destino conserva los mensajes recibidos; para cambiar de proveedor se mueven los MX y se recrean las dos direcciones |
| NIC Argentina | Registro del dominio `agendemos.ar` | Datos del titular del dominio | Cuenta del titular; delegación de la zona a Cloudflare | Anual | Transferir el dominio o cambiar los servidores de nombres; no hay otro servicio que dependa de él más que el DNS |

## Activos que no son servicios

| Activo | Dónde está | Dueño | Notas |
|---|---|---|---|
| Código y migraciones | Repositorio de GitHub | Franco | Privado; ver el cuidado de arriba |
| Clave privada de age (descifrará el backup externo, previsto) | Gestor de contraseñas y una copia sin conexión | Franco | Nunca en el repositorio ni en GitHub. Sin ella los backups no se abren |
| Cuenta de administración de plataforma | Supabase Auth, tabla de administradores | Franco | MFA TOTP obligatorio |
| Dominio `agendemos.ar` y sus subdominios | Cloudflare (zona) y NIC Argentina (registro) | Franco | Subdominios de un solo nivel |
| Proyecto de Google Cloud con el cliente OAuth | Google Cloud Console | Franco | Cliente de producción distinto del de desarrollo |
| Gestor de contraseñas | Cuenta de Franco | Franco | Guarda todas las credenciales de [`claves.md`](claves.md) |
| Buzones `seguridad@agendemos.ar` y `hola@agendemos.ar` | Reenvío con Cloudflare Email Routing (**previsto para el día del deploy, todavía no configurado**) a una casilla existente. **La casilla de destino se anota ese día: a completar** | Franco | Recibe pedidos de derechos de las personas, denuncias públicas de negocios y reportes de vulnerabilidades (ver `SECURITY.md` y `docs/deploy.md`, "Email de contacto comercial"), con los datos que cada remitente escriba, incluidos datos de terceros. Quien administre Cloudflare o la casilla de destino puede leerlos o desviarlos |
