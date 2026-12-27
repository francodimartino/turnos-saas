# Mapa de datos personales

Qué dato personal maneja el sistema, dónde queda, quién accede, a qué tercero sale y cuánto se retiene. Incluye logs y
backups. Marco legal: Ley 25.326 de protección de datos personales (Argentina).

> **Partes legales: a revisar por un abogado.** La clasificación de los datos, las transferencias a proveedores del
> exterior y los plazos de retención son una descripción técnica de lo que hace el sistema, no una opinión legal.

Dos tipos de personas, con distinto papel: el **negocio** (tenant) es quien decide para qué usa los datos de sus
clientes; Agendemos los procesa por cuenta del negocio. Los **datos del negocio y su staff** (cuenta, email de acceso)
los trata Agendemos directamente.

## Datos de clientes finales

| Dato | Dónde se guarda | Quién accede | A qué tercero sale | Retención |
|---|---|---|---|---|
| Nombre, teléfono (E.164), email | Postgres de Supabase, ficha del cliente de cada negocio | El negocio (owner y staff con permiso), el servicio que opera el canal (bot, web-backend, enviador) con su rol, y el administrador de plataforma en modo lectura para soporte | Supabase (guarda); Resend (el email, al enviar avisos y códigos); Telegram (el identificador, al responder) | Mientras la ficha esté vigente; la anonimización la borra al pedirlo la persona o al purgarse el negocio |
| Canales verificados (email, Telegram) | Postgres, tabla de canales de la ficha | Igual que la ficha | Telegram y Resend, para avisar | Hasta la anonimización |
| Identificador de Telegram y mensajes del bot | Identificador en Postgres; los mensajes los guarda Telegram | Bot; la persona y Telegram | Telegram | El identificador, hasta la anonimización; los mensajes los controla Telegram y la persona, no se borran desde el servidor |
| Turnos (servicio, profesional, fecha, estado) | Postgres | Negocio, canales, administrador de plataforma en lectura | Google Calendar (si el negocio lo conectó); Resend y Telegram (en el aviso) | Mientras el negocio exista; la anonimización desvincula la ficha |
| Campos libres de la ficha (`extra_data`) y notas | Postgres | Negocio | Ninguno | Hasta la anonimización. **No deben cargarse datos de salud ni otros sensibles**: la base no los protege de forma reforzada |
| Código de acceso de la web | Postgres, solo el hash (HMAC-SHA-256) | Solo el web-backend, con su rol | Resend (el código viaja en el email) | Vale 10 minutos; los vencidos se podan pasadas 24 horas |
| Sesión de la web | Postgres, solo el hash del token; cookie `HttpOnly` en el navegador | Web-backend | Ninguno | 14 días sin uso o 30 días desde su creación; se anula al instante al cerrar sesión o al borrar los datos |
| Hash de email e IP en topes anti-abuso | Postgres, hasheados con `WEB_CLAVE_HMAC` | Web-backend | Ninguno | Se podan al vencer su ventana |
| Aceptación de la política de privacidad | Postgres: versión y fecha | Negocio, web-backend | Ninguno | Hasta la anonimización |
| Avisos pendientes y enviados (cola de salida) | Postgres: parámetros del aviso y destino | Enviador y bot con sus roles | Resend, Telegram | Se podan a los 30 días |
| Registro de notificaciones | Postgres | Negocio y administrador de plataforma | Ninguno | Mientras el negocio exista |
| Evento en el calendario del negocio | Google Calendar del negocio | El negocio | Google | La anonimización y la purga limpian los eventos desde el Cron Job de purga |

## Datos de negocios y staff

| Dato | Dónde se guarda | Quién accede | A qué tercero sale | Retención |
|---|---|---|---|---|
| Email, contraseña (hash), factores TOTP | Supabase Auth | La persona; Supabase | Supabase; Resend (invitaciones y avisos de cambio de email) | Mientras la cuenta exista; la purga del negocio elimina las cuentas |
| Permisos, rol y vínculo con el negocio | Postgres | Owner (los gestiona), administrador de plataforma | Ninguno | Mientras la cuenta exista |
| Datos del negocio (nombre, dirección, horarios) y logo | Postgres y bucket público de Storage | Cualquiera ve lo que se publica en la página de reservas (incluido el logo) | Supabase | Hasta la purga: la baja deja una gracia de 90 días por defecto (mínimo 30) y después se purga |
| Credenciales de integraciones (token del bot, conexión de Calendar) | Vault de Supabase, cifradas | Solo los roles autorizados de cada servicio | Telegram y Google, al usarlas | Hasta que se revocan o se purga el negocio. No salen en ningún backup |
| Auditoría de acciones (`audit_log`) | Postgres, con cadena de hashes | Negocio (lo suyo) y administrador de plataforma | Ninguno | Conserva ids, sin datos personales en claro |

## Datos fuera de la base: logs, errores, monitoreo y backups

| Dato | Dónde queda | Quién accede | Tercero | Retención |
|---|---|---|---|---|
| Logs estructurados de cada servicio (ids de negocio, tipo de actor, estado, ruta sin datos personales) | Visor de logs de Render | Franco | Render | Los define el plan de Render; no se borran a pedido, caducan solos. Confirmar el plazo exacto en el panel |
| Eventos de seguridad (`login_fallido`, `acceso_denegado`, `borrado_datos`, etc.) | Los mismos logs | Franco | Render | Igual que los logs. Llevan seudónimos (HMAC con una clave propia de cada servicio), nunca email, teléfono, IP ni token |
| Errores de aplicación | Sentry, región EE.UU. | Franco | Sentry | Los define el plan Developer de Sentry. Se envían sin datos personales ni credenciales: filtro previo al envío |
| Resultado de chequeos de salud | UptimeRobot | Franco | UptimeRobot | Solo estado y commit |
| Backup de Supabase | Supabase, la base completa | Franco, Supabase | Supabase | 7 días (plan Pro) |
| Backup externo nocturno | Bucket privado de R2, cifrado con age, sin el esquema `vault` | Solo quien tenga la clave privada de age | Cloudflare | 30 días (regla de ciclo de vida del bucket) |
| Contenido de los emails enviados | Resend | Franco | Resend | Lo define Resend; el borrado es manual, por dirección, desde su panel. A completar con lo que figure en el contrato |
| Volcado restaurado en una máquina de trabajo | Disco local de Franco | Franco | Ninguno | Se borra al terminar la restauración |

## Reglas que cruzan toda la tabla

- **Un backup conserva lo que después se borró.** Restaurar trae de vuelta a quien pidió el borrado. Por eso, después de
  restaurar, se reaplican las anonimizaciones y purgas posteriores (ver [`runbook-incidentes.md`](runbook-incidentes.md) y
  [`docs/restaurar-backup.md`](../restaurar-backup.md)).
- **Transferencia al exterior.** Render (EE.UU.), Sentry (EE.UU.), Resend y Google tratan datos fuera de Argentina, y
  Argentina no reconoce a EE.UU. como país con protección adecuada. Los datos que van a Sentry se filtran antes de
  salir. Falta documentar el acuerdo de tratamiento con cada proveedor. A revisar por un abogado.
- **Lo que no se hace:** no hay analítica de terceros en los frontends, no hay publicidad ni venta de datos. Si se
  crea un entorno de pruebas, no puede usar datos reales.
- **Datos sensibles.** El producto no pide datos de salud ni otros sensibles. Un negocio podría cargarlos en un campo
  libre; los términos de uso lo tienen que prohibir. A revisar por un abogado.
