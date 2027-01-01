# Runbook de incidentes

Tres situaciones: **clave filtrada**, **caída** y **fuga de datos**. Cada una tiene sus pasos, en orden. Primero se
contiene, después se investiga, después se avisa, al final se corrige y se aprende.

**Responsable de todo el runbook: Franco.** No hay suplente: si no está disponible, los plazos corren igual.

Reglas que valen para los tres:

- **Cronometrar.** Se anota la hora de cada paso (detección, contención, aviso, cierre). Los plazos de aviso legal
  dependen de cuándo se tuvo conocimiento.
- **Contener antes de entender.** Es mejor cortar de más y volver atrás que investigar con el problema abierto.
- **No borrar evidencia.** Antes de reiniciar o rotar, copiar los logs relevantes (Render los conserva poco tiempo).
- **Nunca pegar claves ni datos de personas** en chats, tickets o documentos. Se citan ids.
- **Clasificar la severidad** con [`plazos-correccion.md`](plazos-correccion.md): fija el plazo de corrección.
- Un incidente se cierra con un registro breve: qué pasó, causa, qué se hizo, qué se cambia, y un test que lo cubre.

## 1. Clave o credencial filtrada

Se aplica cuando una clave pasó por un lugar que no debía (chat, repositorio, log, captura, máquina perdida) o cuando un
proveedor avisa de un acceso no esperado. La lista completa de claves y cómo se rota cada una está en
[`claves.md`](claves.md).

| Paso | Qué se hace | Quién |
|---|---|---|
| 1 | **Identificar** qué clave es, desde cuándo estuvo expuesta y quién pudo verla. Mirar el panel del proveedor: usos, accesos, IP | Franco |
| 2 | **Revocar o rotar primero lo que da más poder**, en este orden: (a) cuenta de administración de un panel, (b) claves de la Auth Admin API (`SUPABASE_SERVICE_ROLE_KEY`), (c) contraseñas de los roles de la base, **incluida la del rol `backup_dump` (`BACKUP_DATABASE_URL`), que lee toda la base salvo `vault` y tiene `BYPASSRLS`**, (d) token de R2 y clave privada de age (previstos, si ya se completó el alta del backup), (e) claves de Resend, (f) secretos de firma y de origen, (g) el resto | Franco |
| 3 | **Cerrar las sesiones.** Si hay duda de que se pudieron emitir sesiones: cambiar `SESION_ACTIVIDAD_CLAVE` del servicio (todas las sesiones de ese panel piden volver a entrar) y, para la web de reservas, `WEB_CLAVE_HMAC` (todas las sesiones y códigos dejan de valer). En Supabase Auth se pueden cerrar las sesiones de un usuario puntual | Franco |
| 4 | **Revisar el uso indebido** durante la ventana de exposición: `audit_log`, eventos de seguridad (`login_ok` inesperados, `cambio_credenciales`, `cambio_permisos`, `acceso_admin_negocio`), usuarios y factores MFA recientes en Supabase Auth, envíos en Resend, objetos nuevos en R2 (previsto) | Franco |
| 5 | **Si se usó:** tratarlo como fuga de datos (sección 3) y suspender los negocios afectados | Franco |
| 6 | **Si la clave estuvo en un commit,** rotarla igual: borrar el commit no alcanza, el historial, los clones y las copias de CI ya la tienen | Franco |
| 7 | **Comprobar** que todo funciona con las claves nuevas (`/health` de cada servicio, un envío de prueba, una reserva de prueba, el login de un usuario de prueba) | Franco |
| 8 | **Registrar** y agregar la defensa que faltaba (por ejemplo una regla del escáner de secretos) | Franco |

Casos particulares:

- **Clave de la Auth Admin API del panel del negocio:** revocarla primero (la invitación de staff queda caída hasta
  cargar una nueva) y revisar usuarios y factores MFA recientes, porque con ella se pueden generar enlaces de acceso de
  cualquier cuenta, incluida la del administrador de plataforma.
- **Cadena de conexión de un rol:** cambiar la contraseña del rol con `scripts/setup_proyecto.py` invalida la anterior
  en el acto; hay una ventana corta de error hasta cargar la nueva en Render.
- **`SESION_ACTIVIDAD_CLAVE` de un panel:** además de cerrar las sesiones, de ella se deriva la clave de la cookie de
  dispositivo conocido (90 días), que lleva un HMAC del email y la contraseña. Quien tenga la clave y una cookie puede
  probar contraseñas sin conexión. Rotar la clave en ese servicio de inmediato (invalida las cookies de dispositivo, las
  de actividad, las de invitación y las de recuperación de contraseña pendiente) y, si pudo haber cookies expuestas junto con la clave, **cambiar las contraseñas**
  de las cuentas de ese panel y revisar los accesos. La cookie `__Host-dash_recuperacion` lleva tokens de sesión sin cifrar durante 15 minutos: si la clave se filtró, por sí sola no da acceso (hacen falta esos tokens y el mismo enlace), pero ante un robo de esa cookie hay que cerrar las sesiones de la cuenta en Supabase Auth y cambiar su contraseña.
- **Clave privada de age** (backup externo previsto; si todavía no hay backups, solo se reemplaza el par): el backup que cifra con ella sigue siendo ilegible para quien no la tenga, pero quien tenga
  la privada y el archivo lo abre. Generar un par nuevo, cambiar `BACKUP_AGE_PUBLIC_KEY` (previsto), y, si también se pudo acceder al bucket,
  borrar los backups cuya clave se expuso: el bucket lock lo impide durante 30 días, así que quien administra la cuenta de
  Cloudflare quita la regla, borra esas copias y la vuelve a crear.
- **Cuenta del administrador de plataforma comprometida:** desde el panel de Supabase (Authentication) cambiar la
  contraseña, borrar sus factores MFA y cerrar sus sesiones; después volver a enrolar el factor desde el login. No usar
  `docs/reset-totp-owner.md`: es solo para owners y exige la sesión del propio administrador. Revisar todo lo que hizo en `audit_log` desde la sospecha.

## 2. Caída

Se aplica cuando un servicio no responde, `/health` falla, un Cron Job no corre o el monitor externo avisa.

| Paso | Qué se hace | Quién |
|---|---|---|
| 1 | **Confirmar** que es real: `GET /health` del servicio, estado en el panel de Render, estado de Supabase y de Cloudflare | Franco |
| 2 | **Ubicar** si es el servicio, la base o un proveedor. Ver la criticidad en [`plazos-correccion.md`](plazos-correccion.md) para ordenar la atención | Franco |
| 3 | **Servicio:** mirar los últimos logs y el último deploy. Si empezó con un deploy, **revertir** al anterior (procedimiento de rollback de [`docs/deploy.md`](../deploy.md)). Si el servicio no arranca por una variable, el mensaje de arranque dice cuál | Franco |
| 4 | **Base:** revisar el panel de Supabase. Si la base está dañada, restaurar (paso 7). Si es un proveedor caído, esperar su restauración y avisar si pasa de una hora | Franco |
| 5 | **Cron Job que no corrió:** lanzarlo a mano desde Render. El de purga retoma lo pendiente; el de vencimiento no pierde nada por atrasarse | Franco |
| 6 | **Enviador caído:** los avisos quedan `pending` y se retoman solos al volver; confirmar después que la cola se vacía | Franco |
| 7 | **Restaurar un backup** (último recurso). **Hoy no hay ninguno que restaurar:** el workflow del backup externo está deshabilitado y el de Supabase es previsto. Mientras tanto, ante una base dañada o borrada: cortar lo que escribe (apagar los servicios afectados en Render) y seguir ["Sin ningún respaldo utilizable"](#sin-ningún-respaldo-utilizable). Completar el alta del backup antes de abrir a clientes (`docs/deploy.md`). Cuando exista un backup, seguir [`docs/deploy.md`](../deploy.md) ("Restaurar desde el backup externo") y, **antes de restaurar, exportar la lista de borrados** que describe [`docs/restaurar-backup.md`](../restaurar-backup.md); **después, reaplicarla**. Sin ese paso se devuelve a personas que ya pidieron su borrado | Franco |
| 8 | **Si la caída fue un ataque** (denegación de servicio, abuso): bajar el umbral de la regla combinada de rate limiting de Cloudflare (prevista en el deploy: reservas-api, `/auth/*` de los paneles y webhook del bot; la API autenticada del panel no está cubierta, así que ahí hay que apagar la ruta afectada) y revisar si hubo acceso indebido (sección 3) | Franco |
| 9 | **Cerrar:** comprobar `/health` y una reserva de punta a punta; registrar la duración, la causa y el cambio que evita que se repita | Franco |

Una caída de más de una hora de la base o de la web de reservas se avisa a los negocios afectados por email.

### Si cae un proveedor

| Proveedor | Qué pasa | Qué hacer |
|---|---|---|
| Render | No responden los backends, el bot, el enviador ni los Cron Jobs; las páginas cargan pero no se puede operar | Esperar, avisar a los negocios y, al volver, seguir los pasos 5 y 6 |
| Supabase (base) | Todo lo que lee o guarda falla | Paso 4 |
| Supabase (Auth) | No se puede ingresar a los paneles ni invitar | Esperar; no rotar claves ni tocar cuentas por esto |
| Supabase (Storage) | No se puede subir ni quitar logos y los publicados pueden no verse | Esperar; se reintenta desde el panel |
| Vercel | No cargan la web de reservas ni los paneles; el bot sigue andando | Avisar a los negocios que tomen turnos por el bot o por fuera |
| Cloudflare (DNS y proxy) | No se llega a las APIs ni al webhook del bot | Esperar. No quitar la protección de origen para saltear la caída |
| Cloudflare Turnstile | No se puede ingresar a los paneles ni pedir el código en la web (se rechaza a propósito) | Esperar. No quitar el captcha sin decidirlo y anotarlo |
| Resend | No llegan códigos, invitaciones, recuperaciones ni avisos por email | Esperar; al volver, mirar en el panel de administración los avisos fallidos |
| Telegram | El bot no responde y sus avisos no salen | Pedir los turnos por la web; al volver, mirar los avisos fallidos |
| Google Calendar y su inicio de sesión | Los turnos se guardan, pero los calendarios pueden quedar desactualizados | Al volver, comparar los turnos próximos con el calendario y mirar las fallas en el panel de administración |
| Sentry o UptimeRobot | El servicio sigue, sin alertas | Revisar a mano `/health` y los logs de Render |
| GitHub | No se puede integrar ni correr el CI ni los workflows | Posponer cambios; si es urgente, revertir desde Render o Vercel |
| NIC Argentina (dominio) | Si el dominio deja de resolver, no se llega a nada | Revisar vencimiento y delegación; reclamar a NIC |

Para comprobar cómo responde el sistema con carga (y que no haya dobles reservas) existe `python scripts/prueba_carga.py`,
que corre **solo contra el entorno local** levantado con `python scripts/local.py up` (ver [`docs/local.md`](../local.md),
"Prueba de carga"). No sirve para probar producción: la rechaza.

### Certificaciones de los proveedores

La seguridad física la delegamos en los proveedores. Qué certificaciones tiene cada uno **no está comprobado**: el día del
deploy se consulta en su página, se anota cuáles declara, la fecha y el plan al que aplican, y se corrige la dirección si
cambió.

| Proveedor | Dónde consultar (direcciones sin comprobar) |
|---|---|
| Supabase | <https://supabase.com/security> |
| Render | <https://render.com/trust> |
| Vercel | <https://security.vercel.com> |
| Cloudflare | <https://www.cloudflare.com/trust-hub/> |
| Resend | <https://resend.com/security> |
| Sentry | <https://sentry.io/security/> |
| GitHub | <https://github.com/security> |
| Google | <https://cloud.google.com/security/compliance> |
| UptimeRobot, Telegram y NIC Argentina | Buscar en su sitio; si no publican ninguna, anotarlo |

### Sin ningún respaldo utilizable

Se aplica si la base se perdió o se dañó y no hay copia que sirva: todavía no se hizo el alta de los respaldos (es el
estado actual: el backup externo está deshabilitado y el de Supabase es previsto, ver [`docs/deploy.md`](../deploy.md)),
las copias vencieron o no abren, o se perdió la
clave privada con la que se cifran. **Lo que estaba solo en la base no se recupera.** No hay ninguna herramienta que
reconstruya los datos: se vuelve a armar el servicio vacío y se recarga a mano lo que se pueda saber por otros lados.

**Desde dónde se puede reconstruir**

| Fuente | Qué tiene | Límite |
|---|---|---|
| La base dañada, si todavía responde | Lo que se pueda leer con el editor SQL de Supabase, incluido `audit_log` | Puede no haber nada. No se copia a una máquina local |
| El repositorio: `supabase/migrations`, `scripts/setup_proyecto.py`, `render.yaml`, `vercel.json` y `docs/deploy.md` | La estructura de la base (tablas, RLS, roles, permisos) y la configuración de los servicios | Ningún dato de ningún negocio |
| Google Calendar de cada profesional que lo tenía conectado | Turnos confirmados: fecha, hora, servicio y nombre del cliente | Sin teléfono ni email. No están los pendientes ni los de profesionales sin Calendar |
| Emails de aviso que recibió cada negocio | Servicio, profesional, fecha y hora de reservas y cambios | Sin datos del cliente; solo lo que la persona haya conservado |
| Panel de Resend | Direcciones de destino y contenido de los emails enviados | Retención sin verificar; no incluye lo que salió por Telegram |
| Logs de Render | Ids y tipo de evento | Sin nombres ni contactos, y caducan solos |
| Cada negocio | Sus profesionales, servicios, precios, horarios y su propia agenda | De memoria o de sus registros |

**En qué orden**

1. **Cortar lo que escribe:** suspender en Render el bot, los backends, el enviador y los dos Cron Jobs.
2. **Confirmar que de verdad no hay copia:** la sección de backups del proyecto en Supabase, el bucket del respaldo
   externo (cuando exista) y la clave privada. Consultar al soporte de Supabase; en el plan Free no hay garantía de
   recuperación. No borrar ni recrear el proyecto dañado hasta tener su respuesta.
3. **Guardar lo que caduca:** copiar los logs de Render y la lista de envíos de Resend. No borrar eventos de Calendar
   todavía: pueden ser el único rastro de un turno.
4. **Avisar** (ver abajo), sin esperar a haber reconstruido.
5. **Armar la base vacía:** los pasos de [`docs/deploy.md`](../deploy.md) ("Migrar el proyecto Supabase de São Paulo a
   `us-east-1`", sin su último paso: el proyecto dañado no se borra), que crean un proyecto sin datos: migraciones, `scripts/setup_proyecto.py` (contraseñas, primer
   administrador y clave HMAC nuevas), Auth, bucket de logos, variables de Render y CSP de los frontends.
6. **Volver a crear los negocios** desde el panel de administración, con la misma dirección (slug) para que los enlaces
   publicados sigan sirviendo, e invitar a sus dueños. Cada negocio recarga profesionales, servicios, horarios, staff,
   permisos, logo y avisos, y cada profesional vuelve a conectar su Calendar. El token del bot de Telegram de cada
   negocio lo vuelve a cargar Franco desde el panel de administración.
7. **Recargar los turnos futuros** desde el panel, a partir de Calendar y de lo que aporte cada negocio. El alta manual no
   avisa al cliente. El evento viejo de Calendar no se actualiza ni se borra solo: una vez cargado el turno, se borra a
   mano para que no quede duplicado.
8. **Probar y abrir:** `/health` de cada servicio y una reserva de prueba de punta a punta.

**Qué se pierde**

- Las fichas de clientes (teléfonos, emails, historial), la lista de espera, los packs y los turnos que no figuren en
  ninguna fuente.
- La configuración de cada negocio, las cuentas y sus segundos factores (si se perdió el proyecto de Supabase), y los
  tokens de bots y de Google guardados en Vault.
- Las sesiones de los clientes y los enlaces privados de sus turnos.
- `audit_log`, y con él **la lista de quiénes pidieron borrar sus datos**. No se recarga a nadie que figure como
  «cliente anonimizado»; como un evento viejo puede conservar un nombre si su limpieza había fallado, cada negocio
  revisa los pedidos de borrado que recuerde antes de recargar.

**A quién se avisa**

- **A todos los negocios afectados**, de inmediato: qué pasó, que tienen que seguir su agenda por fuera y revisar los
  turnos próximos. El sistema no manda este aviso solo ni guarda una lista de contactos fuera de la base: se arma con los
  correos propios y el panel de Resend.
- **A los clientes con turnos próximos** les avisa cada negocio, con sus propios contactos.
- **A Supabase**, por el soporte.
- **A la AAIP y a las personas afectadas**, si corresponde por la pérdida de datos personales: **a revisar por un
  abogado** ([`plantillas-aviso.md`](plantillas-aviso.md)).

## 3. Fuga de datos

Se aplica ante la sospecha o la confirmación de que datos personales se vieron, copiaron o modificaron sin autorización:
un negocio ve datos de otro, una exportación sale a quien no debía, un backup o una clave se exponen, una cuenta se toma.

| Paso | Qué se hace | Quién |
|---|---|---|
| 1 | **Contener.** Suspender el negocio afectado (`tenants.status = 'suspended'`, se revierte desde el panel de administración) o apagar la ruta o el servicio involucrado. Rotar lo que corresponda (sección 1) | Franco |
| 2 | **Preservar evidencia.** Copiar los logs y eventos de seguridad del período; no editar `audit_log` | Franco |
| 3 | **Confirmar el aislamiento.** Correr los tests de aislamiento pgTAP contra el proyecto afectado: confirman si hay una política rota. Corren dentro de una transacción con reversión y no dejan datos | Franco |
| 4 | **Reconstruir** qué pasó con `audit_log`, los eventos de seguridad y los logs: qué datos, de qué negocios y personas, desde cuándo, quién accedió | Franco |
| 5 | **Dimensionar:** cantidad de personas y de negocios, qué datos (contacto, historial de turnos, datos sensibles si alguien los cargó en campos libres) y si pueden causar un daño real (suplantación, acoso, fraude) | Franco |
| 6 | **Avisar.** Si hay exposición real de datos: a los **negocios afectados** de inmediato; a las **personas afectadas** y a la **AAIP** con las plantillas de [`plantillas-aviso.md`](plantillas-aviso.md), sin demoras injustificadas y dentro del plazo que fije el asesor legal. **A revisar por un abogado** antes de enviarlas | Franco, con el asesor legal |
| 7 | **Corregir.** Arreglar la causa, agregar un test que la cubra (para que el CI lo detecte si vuelve) y desplegar dentro del plazo de la severidad | Franco |
| 8 | **Notificar al reportante** si lo hubo, y restaurar los negocios suspendidos cuando el riesgo haya pasado | Franco |
| 9 | **Cerrar** con el registro: fecha, causa, alcance, avisos enviados con su hora, cambios hechos | Franco |

Los datos de un backup y de los proveedores externos (Resend, Sentry, logs de Render) también cuentan en el alcance:
revisarlos en [`mapa-datos.md`](mapa-datos.md). **El backup externo (previsto; hoy no existe) incluirá el esquema `auth`**: si se sospecha que el
archivo cifrado y la clave privada de age salieron, el alcance del aviso suma los emails de acceso, los hashes de
contraseña y los factores TOTP de owners, staff y administradores (además de los datos de clientes), y hay que forzar
el cambio de contraseña y el reenrolamiento del segundo factor de esas cuentas.

> **Plazos de aviso: a revisar por un abogado.** La Ley 25.326 no fija un plazo expreso de aviso de incidentes y la
> AAIP puede haber emitido criterios posteriores: el asesor legal confirma qué rige a la fecha. Hasta entonces, esta
> política asume el criterio más exigente: **avisar a la AAIP y a las personas afectadas lo antes posible y, como
> objetivo interno, dentro de las 72 horas de tener conocimiento** de una fuga con riesgo real.

## Simulacro

Una vez antes de abrir a clientes y luego una vez al año: simular una clave filtrada (la de Resend o una
`sb_secret_`), cronometrar cada paso de la sección 1 en un entorno de prueba y registrar cuánto se tardó y qué falló.
Lo aprendido se escribe de nuevo en este documento y en [`claves.md`](claves.md).
