# Modelo de amenazas (STRIDE)

Por cada flujo crítico: qué se protege, qué puede salir mal (STRIDE: suplantación, manipulación, repudio, divulgación,
denegación de servicio y elevación de privilegios) y qué control lo frena hoy. Los controles se describen en
[`ARCHITECTURE.md`](../../ARCHITECTURE.md) y están probados por la suite; acá figura dónde mirar. Los riesgos que se
aceptan a conciencia están al final.

Actores hostiles considerados: visitante anónimo, cliente final malicioso, staff de un negocio que quiere ver otro
negocio, atacante con una sesión robada, atacante con una clave filtrada, proveedor comprometido.

## 1. Login del panel del negocio y del panel de administración

Se protege: acceso a los datos de los negocios y a la plataforma.

| STRIDE | Amenaza | Control |
|---|---|---|
| S | Adivinar o reutilizar contraseñas; robar una sesión | Login por proxy de Supabase Auth; topes de intentos por IP y por email; Turnstile; cookie `HttpOnly`, `Secure`, `SameSite=Strict`; MFA TOTP obligatorio para el owner y el administrador de plataforma; sesión `aal1` solo llega al enrolamiento |
| S | Usar el panel que quedó abierto y desatendido en una computadora ajena o compartida | La sesión vence por falta de uso (12 horas en el panel del negocio, 30 minutos en administración) aunque la pestaña siga a la vista: lo que la pantalla pide sola va marcado (`X-Pedido-Automatico`) y no cuenta como uso, tampoco el refresco del token que dispare. La marca solo puede evitar la renovación |
| S | Enrolar un segundo factor propio con una sesión robada | El enrolamiento se rechaza si la cuenta ya tiene un factor y la sesión no es `aal2`; falla cerrado |
| T | Alterar el token o los permisos | JWT verificado con la clave pública (JWKS) de Supabase; permisos leídos de la base en cada pedido, no de un dato que controle el cliente |
| R | Negar una acción administrativa | `audit_log` con cadena de hashes y eventos de seguridad con seudónimo del actor |
| I | Enumerar cuentas por la respuesta del login o de la recuperación de contraseña | Respuestas uniformes; el tope por email cuenta aunque el email no exista |
| D | Bloquear a un usuario real con intentos fallidos | Los topes son por ventana de 15 minutos y no bloquean la cuenta de forma permanente. **Riesgo residual aceptado:** durante un ataque sostenido contra un email que mantiene llena la fila, el dueño que entra desde un navegador y una IP que nunca usó puede recibir un 429 `demasiados_intentos` (desde un navegador conocido entra normal) |
| S | Llamar directo a `/auth/v1` de Supabase con la clave anónima (pública), esquivando los topes por IP y por email y Turnstile, que son del proxy | **Riesgo parcial, abierto en lo que no está versionado.** Controles reales: signup desactivado, sin providers sociales ni login anónimo, contraseñas de 12 o más caracteres y HaveIBeenPwned (según el plan; la lista de contraseñas comunes la aplican los backends y una llamada directa la esquiva), y el MFA TOTP obligatorio para el owner y el administrador: la contraseña sola no da acceso a esas cuentas. Los límites propios de Supabase Auth por IP aplican, pero su configuración no está versionada: **a completar** (valores en el panel) y, si no alcanzan, activar CAPTCHA de Supabase Auth (antes los backends tienen que enviarle el token) o limitar el acceso. Los pasos del deploy están en [`docs/deploy.md`](../deploy.md) ("Vías directas de Supabase Auth") |
| S | Fuerza bruta del segundo factor (códigos TOTP) | Tope de intentos de código por usuario (`por_cuenta_mfa`, 5 en 15 minutos, vengan de la IP que vengan): al agotarlo se cierra la sesión y hay que volver a iniciar sesión; además el tope por IP del endpoint |
| S | Fuerza bruta repartida en muchas IPs contra un email | Tope distribuido por email (`por_email_distribuido`, 20 fallos en 15 minutos desde cualquier IP) y, pasado el umbral, fila de espera (`ritmo_email`) que rechaza con 429 si pide más de unos 15 s; las IPv6 se cuentan por su /64 |
| S | Que esa fila la llene un atacante y deje afuera al dueño | El dueño que ya entró tiene un carril que no hace fila: por (email, IP) conocida o por la cookie de dispositivo (huella de la contraseña, 90 días), con su propio tope de fallos (`por_carril`) |
| S | Tomar una cuenta por la recuperación de contraseña: controlar el email de la cuenta o interceptar el enlace | `POST /auth/recuperar` responde igual exista o no la cuenta, con Turnstile y tope por IP y por email (3 por hora). El enlace de Supabase es de un solo uso y vence; si la cuenta tiene un segundo factor hay que dar un código TOTP, con el tope por cuenta (`por_cuenta_mfa`) y 429 `demasiados_codigos` que gasta el enlace; la contraseña nueva pasa la política. Al fijarla se cierran todas las sesiones, se deja `auth_password_recovered` en el `audit_log` de cada negocio activo de la cuenta (sin nombrar a los otros), el evento de seguridad y un aviso por email al dueño de la cuenta (`avisos.CONTRASENA_CAMBIADA`). La recuperación no abre sesión. **Riesgo residual:** una cuenta sin segundo factor (staff) cae con solo controlar el email; el aviso llega a ese mismo email |
| I | Robar los tokens de una recuperación a medias | La cookie `__Host-dash_recuperacion` (`HttpOnly`, `Secure`, firmada, atada al enlace, 15 minutos) guarda los tokens sin cifrar; se borra al terminar o al agotar los códigos. Quien lea la cookie los lee: el control es el vencimiento corto y que la sesión solo sirve para fijar la contraseña. Falsificarla exige `SESION_ACTIVIDAD_CLAVE` |
| E | Una cuenta que está en varios negocios actúa o ve en uno que no eligió | El negocio activo se declara por pedido (`X-Negocio-Id` o `POST /auth/negocios/{id}/entrar`) y se valida en vivo contra las pertenencias aceptadas de la cuenta; la regla de MFA es de la cuenta; la auditoría va al negocio elegido y las filas de un negocio no nombran a los otros. Un nombre cargado en un negocio no lo ve otro (`display_name` por negocio) |
| E | Un staff se da permisos de owner; un owner afecta a otro negocio | Solo un owner cambia `is_owner` o permisos de otro; RLS por negocio; matriz de autorización verificada por tests contra dos negocios |
| E | Acción crítica del administrador desde una sesión vieja | Reautenticación TOTP reciente (`REAUTENTICACION_TOTP_SEG`) en bajas, resets de TOTP, cambio de slug y de credenciales |

## 2. Reserva por la web (cliente final sin cuenta)

Se protege: la agenda del negocio y los datos de las personas.

| STRIDE | Amenaza | Control |
|---|---|---|
| S | Reservar a nombre de otro email | El turno exige un código de 6 dígitos enviado a ese email; solo se guarda su hash; 10 minutos y 5 intentos |
| S | Cambiar el email de una ficha para quedarse con ella o con el email de otra persona | `POST /negocios/{slug}/mis-datos/email/codigos` exige sesión con verificación reciente (menos de 10 minutos), Turnstile y los topes de siempre, y responde igual sea de quien sea el email; el código va al email nuevo y está atado al negocio, a la ficha y a ese email. Al confirmar se avisa al email anterior y se cierran las otras sesiones; si el email ya es de otra ficha, 409 `email_no_disponible` |
| D | Repetir sin fin los cambios de los propios datos con una sesión verificada | `PATCH /negocios/{slug}/mis-datos` admite 20 pedidos de cambio por ficha y por hora, cambien algo o no (429 `demasiados_intentos`). **Riesgo residual:** la cuenta vive en la memoria del proceso |
| S | Unir fichas por teléfono para ver turnos ajenos | La web une solo por email verificado; el teléfono no sirve para buscar ni unir |
| S | Que el negocio una a mano la ficha de otra persona porque en la web escribió el teléfono de un cliente, y esa persona pase a ver sus turnos y datos | Unir es siempre una decisión expresa de quien tiene `manage_customers`. El aviso de número repetido dice que lo escribió quien reservó y que no está comprobado, y propone volver; ninguna ficha viene elegida; antes de confirmar se ve con qué email se va a entrar, y el servidor no une si al confirmar quedaría otro. Queda en `audit_log`. **Riesgo residual:** la unión no se deshace y depende del criterio de quien confirma. El email se compara para quien tiene `view_bookings`; sin ese permiso no se muestra ninguno (el panel no deja confirmar la unión) |
| S | Adivinar el enlace privado de un turno, o usar el código corto como si fuera el enlace | Token de 256 bits del que la base guarda solo el SHA-256, vence como mucho al empezar el turno, deja de servir si el turno se cancela y se revoca al unir fichas; todo enlace que no sirve responde igual y con tope por IP; ninguna ruta acepta el código corto |
| I | Que el enlace llegue a un tercero (reenvío, historial o logs) | Muestra solo ese turno, sin nombre, teléfono ni email; el token viaja en el cuerpo, nunca en la ruta ni en la query. En el navegador llega en el fragmento de `/<slug>/turno#<token>`, se saca de la dirección al abrir y queda solo en el estado de esa entrada del historial (ni `localStorage` ni cookies); Sentry no recibe la dirección ni el estado y la política de referencia es `no-referrer`. La dirección original puede quedar en el historial del navegador de quien la abrió. **Riesgo residual aceptado:** quien tiene el enlace puede confirmar, cancelar o mover ese turno dentro del plazo, con aviso a la persona y al negocio |
| S | Tomar un hueco con el enlace de un aviso ajeno o reenviado | El enlace (`/<slug>/hueco#<token>`, token en el fragmento y en el cuerpo) solo muestra servicio, profesional y horario; tomarlo exige la sesión por código del email de la persona anotada (403 `hueco_de_otro_email`); todo enlace que no sirve responde igual y con tope por IP |
| D | Que un solo origen tome todas las conexiones de la web, comunes a todos los negocios, con pedidos lentos o en serie a cualquier ruta | Máximo de 3 conexiones a la vez por IP donde se toma la conexión, para todas las rutas, con una espera corta y una fila acotada antes del 429; el cuerpo se lee antes, con plazo de 10 s. **Riesgo residual:** el máximo es por IP y vive en la memoria del proceso: dos o más orígenes distintos todavía pueden llenar el pool; lo acotan los plazos de la base y la regla de límite de pedidos del borde. Quienes comparten IP comparten el máximo |
| T | Mover o cancelar el turno de otro | La sesión opera siempre sobre la ficha vinculada; el token se busca dentro del negocio de la ruta; cookie por negocio |
| T | Inyectar HTML o un destino malicioso | Pydantic con tipos y largos acotados; los frontends no insertan HTML crudo ni arman destinos con datos; CSP estricta |
| R | Negar haber reservado | Turno con fecha de creación y evento de auditoría |
| I | Averiguar si un email tiene turnos | Respuestas uniformes al pedir el código; "reservás como" muestra el email enmascarado |
| D | Inundar de pedidos de código para gastar el cupo de email o llenar la agenda | Turnstile obligatorio al pedir el código, topes por IP, por email y globales, tamaño máximo del cuerpo, límite de turnos activos por persona y por hora, vencimiento de pendientes |
| D | Esquivar los topes con IP falsa | La IP real solo se toma de `CF-Connecting-IP` si el pedido pasó por Cloudflare (cabecera secreta de origen) |
| E | Escalar de cliente final a staff | `web_reservas` es un rol de login propio, sin `BYPASSRLS`, con privilegios directos acotados por tabla y por columna (por ejemplo, `INSERT`, `SELECT` y `UPDATE` en `bookings`; `INSERT` y `UPDATE` solo de ciertas columnas en `end_customers`, `codigos_web` y `sesiones_web`; solo `SELECT` en el catálogo y la disponibilidad) más funciones puntuales, todo bajo RLS y FORCE RLS por negocio. No tiene privilegios sobre `tenant_users`, `audit_log` (solo escribe con `write_audit_log`) ni las tablas de staff, y de `tenants` solo lee `id`, `name` y `settings`. El inventario de privilegios versionado lo comprueba |

## 3. Bot de Telegram

Se protege: los turnos y los datos de quien conversa con el bot.

| STRIDE | Amenaza | Control |
|---|---|---|
| S | Enviar un update falso al webhook | Cada update exige `X-Telegram-Bot-Api-Secret-Token`, un secreto por negocio; sin él no se procesa nada. **Previsto para el deploy, todavía no existe:** una regla de WAF en Cloudflare que bloquea en `bot.` todo lo que no sea `POST` a `/api/bot/telegram/*` desde las redes de Telegram (`149.154.160.0/20` y `91.108.4.0/22`), con `GET` y `HEAD` de `/health` exceptuados (`docs/deploy.md`); hoy quedan la cabecera de origen y el filtro del bot |
| S | Que una persona se haga pasar por otra | El negocio y el cliente se resuelven por el bot y el identificador de Telegram, no por texto que escribe la persona |
| T | Repetir un update (reentrega) | Deduplicación en `inbound_messages` por negocio, canal e id del mensaje |
| T | Update con campos o tamaños inesperados | Validación contra un esquema; tipos incorrectos se rechazan |
| R | Negar un pedido | Se registra el id del mensaje (no su texto) en `inbound_messages`, y el turno queda con su fecha de creación y su evento en `audit_log` |
| I | Fuga del token del bot por logs o Sentry | Filtro de secretos antes de serializar; los clientes `httpx` se fijan en `WARNING`; el token vive en el Vault |
| D | Inundar el webhook | **La regla de rate limiting combinada de Cloudflare cubre el webhook: prevista en el deploy, todavía no creada** (`docs/deploy.md`: una regla en el plan Free, por IP, 100 pedidos en 10 segundos). Hoy el control confirmado es el del bot: tope de 30 mensajes por minuto por chat, con filtro en memoria antes de llegar a la base (`limite_chat`, `apps/bot/turnos_bot/webhook.py`, punto 4b); límite de turnos por persona; tamaño máximo del cuerpo |
| D | Llenar la agenda de un negocio reiniciando los topes de reserva de una cuenta | Los topes de turnos activos y por hora son de la persona en ese negocio: incluyen los turnos de sus fichas borradas (la base los cuenta por el seudónimo y devuelve solo cantidades) y las reservas de una misma cuenta se serializan. **Riesgo residual:** los topes son por cuenta de Telegram; varias cuentas suman cada una los suyos |
| S | Registrarse con un nombre que no se ve o que se lee distinto de lo que es, en el panel y el calendario del negocio | El bot y la web limpian el nombre con la misma regla (`turnos_dominio.nombres`): sin caracteres invisibles, de control ni de dirección del texto, y con al menos una letra |
| E | Un negocio opera sobre otro | El rol `bot_service` trabaja con el negocio en contexto y RLS lo limita; el bot no arranca con otro rol |

## 4. Panel del negocio (owner y staff)

Se protege: la información de los clientes de cada negocio.

| STRIDE | Amenaza | Control |
|---|---|---|
| S | Invitación a un email ajeno | Invitación con enlace de un solo uso, vigencia acotada y Turnstile al aceptar. Toda invitación nace pendiente, tenga o no cuenta el email (quien invita no puede deducir si la persona ya existía): sin acceso, sin avisos del negocio y sin contar como owner hasta que se acepte, una cuenta nueva al confirmar su email y una existente hasta que esa cuenta la acepte con su sesión (`POST /auth/invitaciones/{id}/aceptar`); solo la cuenta de la fila puede aceptarla. Reactivar a quien estaba de baja vuelve la pertenencia a pendiente (lo hace la base, para owners y bajas anteriores): el negocio no recupera acceso de la persona, avisos ni datos sin que ella acepte, y cada reactivación consume los topes de invitaciones |
| T | Staff modifica datos fuera de su permiso | Permiso por endpoint comprobado en la capa de dependencias; matriz de autorización como oráculo de pruebas |
| I | Que una persona dada de baja siga recibiendo turnos, con nombres de clientes, en su Google Calendar | La baja, y el cambio o la quita de la cuenta de un perfil, retiran la conexión en la misma transacción (y la baja, las que esa cuenta hizo en perfiles ajenos); el enviador borra los eventos futuros, revoca el permiso y borra el secret, con tope de intentos y plazo. Riesgo residual: si Google no responde o la persona ya quitó el permiso, pueden quedar eventos ya creados (el panel ve cuántos); los eventos pasados quedan en su calendario. Si la revocación no sale, el retiro queda `sin_revocar` y auditado. Cambiar o quitar la cuenta de un perfil corta su conexión aunque la haya hecho un owner con su propio Google (tiene que volver a conectar). Como se comparan cuentas del panel y no de Google, no se revoca mientras la cuenta que conectó o la del perfil usen Calendar en otro lado, ni mientras otra conexión de cualquier negocio use la misma cuenta de Google. Riesgo residual: una conexión sin cuenta de Google guardada no se puede comparar así, y revocar en otro lado puede cortarla hasta que reconecte (no expone datos) |
| I | Que vea los turnos de otro, por el calendario, quien ya no puede verlos en el panel | Conectar exige `view_bookings` (o ser owner) al iniciar, al volver de Google y en la base; quitar el permiso o dejar de ser owner retira en la misma transacción las conexiones que la cuenta ya no podría hacer, y reemplazar la conexión por otra cuenta de Google retira la anterior. Riesgo residual: una conexión que un owner hizo en el perfil de otra persona sigue aunque esa persona pierda el permiso (la desconecta quien gestiona el equipo); en las conexiones sin cuenta de Google registrada, reemplazarlas no retira los eventos de la anterior |
| I | Que un negocio se entere de que otro usa la misma cuenta de Google | La consulta entre negocios contesta solo sí o no, la ejecuta el enviador y su resultado no llega a respuestas, logs ni auditoría; desconectar contesta y audita igual se revoque o no. La desconexión a mano y el borrado de un profesional no consultan ni revocan: anotan la revocación en la cola dentro de la misma transacción, así que ni la demora lo dice ni un reinicio la pierde. Riesgo residual: quien controla esa cuenta de Google puede ver que el permiso sigue vigente después de desconectar |
| T | Cambio de email de acceso para tomar la cuenta | Solicitud con enlace de un solo uso a la dirección nueva y aviso al email viejo; contraseña actual y código reciente para cambiar credenciales |
| R | Un staff niega haber borrado o exportado | `audit_log` y eventos de seguridad |
| I | Un negocio lee los clientes de otro | RLS y FORCE RLS en todas las tablas, filtro por `tenant_id` también en la aplicación, los tests pgTAP corren en el CI cuando la PR toca la base, Python o los tests (no en una PR solo de documentación o de frontends). Hoy el ruleset de `main` exige esos checks; el análisis de seguridad y el SBOM todavía se cumplen por proceso, un riesgo aceptado hasta agregarlos a la regla |
| I | Subir un logo con código | Solo PNG, JPG o WebP validados por sus bytes; el SVG se rechaza |
| D | Un negocio consume los recursos de todos | La API autenticada del panel tiene un **tope de pedidos por sesión y por negocio** (`tope_pedidos`: por defecto 300 por minuto por sesión y 900 por negocio, configurables; 429 `demasiados_pedidos` con `Retry-After`). El del negocio se cuenta recién con la pertenencia validada en vivo, así que declarar un `X-Negocio-Id` ajeno no gasta su cupo. El aviso `tope_de_pedidos` lleva el `tenant_id` solo si está validado (en el tope por sesión, el último validado en esa sesión), así que ese encabezado tampoco le atribuye el aviso a otro. Además: las invitaciones de staff (por persona y por negocio, por hora y por día), la recuperación de contraseña (3 por hora por email), el cambio de email, su confirmación y la reautenticación, el límite de tamaño del cuerpo y los límites de reserva por negocio. **Lo que no cubre:** no es por IP; el contador vive en la memoria del proceso (con más de una instancia cada una cuenta por separado y un reinicio lo vacía); una sola sesión robada no agota el cupo de su negocio con los valores por defecto, pero tres o más sesiones a la vez sí, y dejan sin panel al resto durante la ventana; cuenta pedidos y no su costo. La API de administración tiene el suyo, solo por sesión (300 por minuto, configurable), con las mismas limitaciones |
| I | La siguiente persona en una computadora compartida hereda algo de la anterior | Cerrar sesión y que la sesión venza limpian lo mismo en los dos paneles, y un pedido de una sesión anterior de la pestaña no se renueva, no se reenvía ni se repite, y su respuesta se descarta. Si otra pestaña cambió la persona, lo que recibe 401 no se reenvía tras renovar y la pestaña pasa a la sesión nueva sin datos de la anterior. Si tras renovar no se puede averiguar de quién es la sesión (429, error del servidor, sin conexión o respuesta ilegible), no sale ningún pedido de la sesión hasta confirmarlo. **Lo que no cubre:** un pedido nuevo de una pestaña vieja cuyo acceso no da 401 sale con la sesión de quien ingresó en otra (con los permisos de esa persona), y una invitación anotada sin haber ingresado, que la toma quien ingrese en las 2 horas (solo la cuenta invitada puede aceptarla) |
| D | Un proveedor externo (o quien lo suplante) responde con un cuerpo enorme o una bomba de compresión y agota la memoria del servicio | Todo cliente HTTP saliente corta la respuesta al superar 2 MiB, recibidos o descomprimidos, leyéndola de a partes (`turnos_seguridad_http.tope_respuesta`), y lo trata como falla del proveedor |
| E | Una ruta nueva sin control de acceso | Una prueba exige que cada ruta esté en la matriz de autorización y que cada entrada de la matriz sea una ruta |

**Pasar turnos a otra persona.** Riesgos y controles: mover turnos o personas de otro negocio (la sesión fija el negocio, RLS y filtro explícito; lo ajeno es inexistente); doble reserva por dos pedidos a la vez (candado por profesional, revalidación y restricción de exclusión); avisos repetidos o viejos (idempotencia y `reasignacion_de_outbox`, que decide al enviar); enlace privado en el outbox (no se guarda: el enviador genera el token y la base recibe solo su huella); pedidos enormes (tope de 20). La función es `security definer`, solo para `enviador`. Evento con el nombre del cliente que queda en el calendario de quien ya no atiende el turno (corte, baja o creación en vuelo): limpieza anotada en la transacción del traspaso, guardado del id atado a la persona y regla de limpieza que compara de quién es el turno. Mensajes repetidos al cliente pasando un turno ida y vuelta: tope de 5 traspasos por turno y por día, contado con el turno bloqueado. Límite: si el enviador muere justo entre crear el evento en vuelo y comprobar de quién es el turno, y el panel ya dio por borrado el anterior, el evento puede quedar. La limpieza diaria distingue cada evento por su conexión para no borrar uno vigente ni dar por limpio otro calendario, siempre dentro del mismo negocio; una anotación cuya conexión tomó un retiro no queda pendiente ni repite la alarma.

## 5. Panel de administración de plataforma

Se protege: todos los negocios.

| STRIDE | Amenaza | Control |
|---|---|---|
| S | Tomar la cuenta del administrador | MFA TOTP obligatorio, reautenticación en acciones críticas, sesión de 8 horas como máximo |
| T | Usar una sesión de administrador abierta para cambiar su contraseña y dejar afuera al dueño de la cuenta | Administrador vigente, `aal2`, código TOTP reciente y contraseña actual, con tope de intentos fallidos por cuenta y por IP; aviso por email al titular, `auth_password_changed` en `audit_log` y cierre de las demás sesiones. **Límite:** los access tokens ya emitidos valen hasta su vencimiento (1 hora como máximo) |
| T | Cambiar el slug de un negocio para suplantar a otro | Solo el administrador lo cambia, con reautenticación; la lista de nombres reservados incluye bancos y entidades públicas |
| R | Negar una baja o una impersonación | Auditoría con cadena de hashes; verificación de la cadena desde el panel |
| I | Ver datos de negocios sin necesidad | Rol de solo lectura para las consultas; el acceso a un negocio deja evento `acceso_admin_negocio` |
| D | Baja masiva por error | Bajar la gracia de borrado exige confirmación; la gracia mínima es 30 días impuesta por la base |
| E | Resetear el TOTP de un owner para tomar la cuenta | Exige reautenticación TOTP reciente del administrador y un motivo; el factor y las sesiones son de la **cuenta**, así que el reset vale en todos sus negocios y deja `account_totp_reset` en los otros con pertenencias aceptadas de negocios no purgados, sin motivo ni nombres de los demás (`docs/reset-totp-owner.md`) |
| E | Sesión de un negocio llegando al admin | Backend, cookie y rol de base distintos; el panel no es alcanzable por los roles del panel del negocio |

## 6. Enviador y Cron Jobs

Se protege: los avisos y el borrado de datos.

| STRIDE | Amenaza | Control |
|---|---|---|
| T | Alterar el contenido de un aviso | La cola solo la escriben funciones con rol propio; los parámetros se validan contra un esquema antes de usarse |
| R | Un aviso que no sale sin que nadie lo vea | **Solo para los avisos al cliente:** la fila `failed` queda en `notifications_log` y la ve el administrador de plataforma en el visor de notificaciones con problemas (`GET /notificaciones/problemas`); los reintentos tienen espera creciente; monitor de cron en Sentry y email de Render. **Riesgo abierto: un aviso fallido al negocio no se registra en `notifications_log`** (no tiene ficha y el enviador usa `SinRegistro`), así que ese visor no lo muestra; queda solo la fila del outbox y los logs |
| I | Enviar a la persona equivocada | Los destinatarios se resuelven al enviar, desde los canales verificados de la ficha; las fichas anonimizadas no reciben |
| D | Un aviso defectuoso frena la cola | Reclamo por lotes con reintento acotado; el apagado espera a las filas en curso |
| E | Un job con permisos de más | `purge_job` y `scheduler_job` no tienen grants sobre tablas, solo `EXECUTE` en funciones puntuales; `enviador` también |

## 7. Backup y restauración

**Estado: previsto, hoy no existe ningún backup.** El workflow del backup externo está deshabilitado (`docs/deploy.md`, "Backup externo"): fallaba todas las noches porque el almacenamiento todavía no está configurado, y el backup de Supabase también es previsto (plan Free). **Riesgo abierto: ante una base dañada o borrada no hay de dónde restaurar.** Lo que sigue describe el control **previsto**, que se activa antes de abrir a clientes.

Se protege: una copia de toda la base salvo el Vault. Incluye el esquema `public` (clientes, turnos, auditoría) y el esquema `auth` (emails de acceso, hashes de contraseña y factores TOTP de owners, staff y administradores): si el archivo se abre, no solo se exponen datos de clientes sino también material para atacar cuentas.

| STRIDE | Amenaza | Control |
|---|---|---|
| S | Subir un archivo falso al bucket (control previsto) | El token de R2 está limitado a su bucket (puede escribir en él; borrar o sobrescribir antes de 30 días lo impide el bucket lock del alta); una restauración se hace con un archivo cuyo origen se conoce |
| T | Alterar un backup | El archivo está cifrado; la restauración se prueba contra una base descartable antes de darla por buena |
| R | No saber qué se borró después del backup | Los borrados quedan en `audit_log` y en los logs; `reaplicar_borrados.py` los vuelve a aplicar tras restaurar |
| I | Leer el backup (incluido `auth`; control previsto) | Cifrado con age dentro del runner; el volcado nunca toca el disco sin cifrar ni se guarda como artefacto; sin el esquema `vault` (las credenciales de integraciones no salen); bucket privado; la clave privada no está en el repositorio |
| D | Perder la clave privada o el bucket | La clave privada tiene copia en el gestor y sin conexión; el backup diario de Supabase (7 días) está **previsto**: llega con el plan Pro, que se contrata antes del piloto; hoy el plan es Free y no existe |
| E | Un token del workflow con permiso de borrar | El token se crea como Object Read & Write y en R2 eso permite borrar objetos. Control previsto, parte del alta del backup: bucket lock de 30 días (`docs/deploy.md`), que impide borrar o sobrescribir cada copia hasta que vence; sin esa regla, un token filtrado puede borrar los backups. Además la clave se guarda solo en el environment `backup` de GitHub, restringido a `main` |
| E | Robar `BACKUP_DATABASE_URL` en GitHub (previsto: se carga al completar el alta del backup) | Es una credencial de base que lee todo lo que se vuelca, incluido `auth`; usa el rol propio `backup_dump` (login, `BYPASSRLS` y solo lectura sobre todos los esquemas menos `vault`), nunca `postgres`; aun así lee todo, incluido `auth`. Vive en el environment `backup` de GitHub, restringido a `main`. Se cuida como tal y entra en el orden de revocación del runbook (ver [`claves.md`](claves.md)) |

## 8. Denuncia pública de un negocio

Se protege: la casilla `seguridad@agendemos.ar`, el cupo de email y los datos de terceros que alguien escriba.

| STRIDE | Amenaza | Control |
|---|---|---|
| S | Denunciar a un negocio a nombre de otro o inventar una denuncia | La denuncia es anónima y no prueba identidad: Franco la trata como un dato a verificar, no como un hecho |
| T | Texto con HTML o enlaces maliciosos en el email | El motivo es de una lista cerrada, el texto es corto y acotado y el email se arma como texto, sin HTML con datos de la persona |
| R | Negar haber denunciado | No se guarda quien denuncia: solo el conteo de topes, como HMAC. Se acepta |
| I | Datos de terceros en el texto libre, que viajan por Resend y quedan en la casilla | El sistema no puede filtrarlos. Se borran de la casilla al resolver la denuncia y no se copian a otros lugares; el plazo de retención en la casilla es una decisión a completar |
| D | Spam o inundación de denuncias para saturar la casilla o gastar el cupo de Resend | Turnstile, topes por IP y por IP y negocio, `Origin` propio obligatorio; un negocio inexistente responde igual que uno existente |
| E | Usar la ruta para enumerar negocios | La respuesta es idéntica exista o no el negocio, y el tope se cuenta antes de buscarlo |

## 9. Mensajes de WhatsApp a mano, lista de espera y enlaces que manda el panel

Se protege: los teléfonos y nombres de los clientes, sus turnos, los horarios que se ofrecen y las notas internas.

| STRIDE | Amenaza | Control |
|---|---|---|
| I | **Un enlace de turno reenviado** (la persona lo pasa, o el negocio lo manda al número equivocado) | Muestra solo ese turno, sin nombre, teléfono ni email, y vence como tarde al empezar. **Riesgo residual aceptado:** quien lo tiene puede confirmar, cancelar o mover ese turno dentro del plazo. Cada mensaje preparado emite un enlace nuevo sin revocar los anteriores; quien gestiona turnos puede anular todos los de un turno desde su detalle, sin cancelarlo |
| I | **Un aviso de hueco reenviado** | El enlace solo muestra negocio, servicio, profesional y horario; tomarlo exige el código por email de la persona que se anotó (403 `hueco_de_otro_email`). Deja de servir al empezar el horario o al cerrarse el pedido; los avisos anteriores no se revocan |
| I | El enlace privado sale hacia WhatsApp dentro de la dirección `wa.me` y queda en el historial de quien la abre | Se acepta: es el precio de mandar a mano. La base guarda solo el hash y el enlace vence con el turno o el horario |
| I | Un negocio prepara un mensaje o registra un envío con fichas, turnos o avisos de otro | El teléfono y el texto salen de la base filtrados por el negocio de la sesión; FK compuestas y disparadores exigen que el turno o el aviso sean de esa ficha; lo ajeno responde 404 |
| I | Que los avisos por email al negocio lleven datos de turnos a quien no puede verlos | Solo el owner y quienes tienen `approve_bookings` y `view_bookings`: lo exige la base al resolver destinatarios (`outbox_destinatarios`), y una preferencia guardada no suma a quien no cumple |
| I | Sacar la agenda de teléfonos con borradores en serie | Permiso `approve_bookings`, 300 borradores por negocio y hora (en memoria del proceso) y cada ficha entregada cuenta para la alerta de lectura masiva |
| I | Leer fichas de clientes por las rutas que las escriben, sin permiso de ver o sin contar para la alerta | Sin `view_bookings`, el alta, la edición, la unión y la confirmación del teléfono no devuelven teléfono, email, notas ni los campos propios del negocio; una edición sin datos es 422; lo que sí entrega la ficha cuenta como lectura |
| T | Dar por comprobado un teléfono que no es de esa persona, y que el bot le muestre su ficha y sus turnos a quien tiene el número | Solo lo hace alguien del negocio con `manage_customers`, con pregunta previa y auditado; la base marca únicamente el número que la persona vio, en una ficha de su negocio, y un número nuevo escrito en la web vuelve a quedar sin comprobar. **Riesgo residual:** la comprobación la hace una persona y la plataforma no la puede verificar |
| I | Las notas internas llegan al cliente | La web de reservas, el bot, el enviador y los jobs no tienen permiso de lectura sobre la columna; los textos de los mensajes no las reciben |
| R | Alguien del negocio niega haber confirmado un envío | `confirmado_por` y la fecha los pone la base y el panel no puede corregir ni borrar el registro. No prueba que el mensaje se haya mandado |

## Riesgos aceptados

- **Protección de `main` incompleta.** El repositorio es hoy público y su ruleset exige PR y los checks de tests, lint, pgTAP, integración y secretos, pero no el análisis de seguridad ni el SBOM, que se cumplen por proceso. Se completa al pasar el repo a privado con GitHub Pro, antes del deploy (en GitHub Free un repo privado pierde la protección).
- **Un enlace privado reenviado sirve a quien lo tenga** hasta que el turno empiece, se cancele o el negocio lo anule. Ver la sección 9.
- **La clave de la Auth Admin API en el panel del negocio.** Habilita toda esa API de Supabase (incluso generar enlaces
  de acceso). Se acepta para el piloto porque invitar staff es una función central; cada servicio tiene su clave propia,
  revocable por separado (ver [`claves.md`](claves.md)). La excepción se revisa cada 90 días, junto con la rotación de esa
  clave (la primera vez, el día del deploy; [`docs/deploy.md`](../deploy.md), "Claves de la Auth Admin API").
- **Regla de rate limiting del borde todavía no creada.** `docs/deploy.md` prevé una sola regla combinada (plan Free) que
  cubre `reservas-api`, `/auth/*` de los paneles y el webhook del bot; se crea el día del deploy. Hasta entonces, y para
  lo que la regla no cubre (por ejemplo, el resto de la API de los paneles), quedan los topes de la aplicación (por IP,
  por email, por chat, por sesión y por negocio) y es un riesgo abierto. Es de un solo umbral por IP y 10 segundos de bloqueo: no frena un ataque
  distribuido.
- **API autenticada del panel: tope por sesión y por negocio, no por IP, y en memoria.** Ver la fila de "Un negocio consume los recursos de todos".
- **Reintentos en memoria.** Un reinicio a mitad de un reintento puede perder ese reintento; la fila queda visible.
- **Los avisos fallidos al negocio no se registran.** `notifications_log` es por ficha de cliente: el enviador no escribe nada ahí para un aviso al negocio y el visor de notificaciones con problemas no lo ve. Hasta que se registre, un aviso al negocio que no sale solo se nota por los logs.
- **Hoy no existe ningún backup.** El workflow del backup externo está deshabilitado y el de Supabase es previsto (plan Free): es un riesgo abierto hasta completar el alta del backup externo (`docs/deploy.md`, paso 16 de la puesta en marcha), que se hace antes de abrir a clientes.
- **El backup externo (previsto) lleva los datos de `auth`.** Se acepta porque sin ellos restaurar dejaría a todos sin acceso; el cifrado con age y el bucket privado son el control. El token de R2 y la clave privada de age pasan a ser de máxima criticidad.
- **Las casillas `seguridad@` y `hola@` dependen de un proveedor todavía sin definir** (ver [`inventario-activos.md`](inventario-activos.md)): hasta entonces es un riesgo abierto, a completar.
- **Un backup restaurado trae de vuelta lo borrado** (cuando existan backups). Se mitiga con el procedimiento de reaplicación.

### Aceptados por el dueño del producto el 1/1/2027

| Riesgo | Consecuencia | Qué lo acota | Revisión |
|---|---|---|---|
| Se puede dar por comprobado un teléfono sin permiso de ver turnos | Quien edita clientes puede comprobar, dentro de su negocio, si un número que adivina es el de una ficha | Exige `manage_customers`; la respuesta no entrega los datos de la ficha a quien no tiene `view_bookings`; queda auditado | Sin plazo fijo |
| Al conectar Google Calendar por primera vez no se cargan los turnos ya agendados | El calendario arranca incompleto. No es un riesgo de seguridad | El panel sigue siendo la fuente de verdad | Sin plazo fijo |
| La invitación enviada a un email anterior queda pendiente | Quien tenga ese email confirmado puede aceptarla, con los permisos de esa invitación, mientras no se retire | Se ve en Equipo y el owner la retira si no corresponde (sección 4) | Sin plazo fijo |
| Quien ya pasó sus turnos a otra persona solo se desactiva, no se elimina | Su nombre se conserva en el historial | La baja le quita el acceso | Sin plazo fijo |
| A quien fue dado de baja se lo reactiva, no se lo vuelve a invitar | Su email sigue ocupado en ese negocio | Reactivar exige que la persona vuelva a aceptar | Sin plazo fijo |
| Las claves de servicio se cambian cada 90 días | Una clave filtrada sin que nadie lo note sirve, como mucho, hasta el cambio siguiente | Ante una sospecha se rota enseguida ([`claves.md`](claves.md)) | Cada 90 días |
| El captcha de Cloudflare se carga sin verificación de integridad (SRI) | Si el script que publica Cloudflare fuera alterado, el navegador lo ejecutaría igual. No se puede fijar una versión: Cloudflare lo actualiza sin avisar y fijarlo cortaría el ingreso y el pedido del código | La CSP solo admite scripts propios y de `challenges.cloudflare.com` ([`docs/deploy.md`](../deploy.md), "Captcha: excepción de SRI") | Cada 90 días |
| La búsqueda de clientes viaja en la dirección del pedido | El nombre, teléfono o email buscado puede quedar en los registros de un intermediario que guarde direcciones completas | Va cifrada en el camino y nuestros registros no la guardan. Qué guardan los proveedores se comprueba en el deploy | Cada 90 días |
| Pedidos de código con el email de otra persona la dejan sin códigos nuevos | Tras 10 pedidos con un mismo email (5 en un mismo negocio), esa persona no recibe códigos durante un máximo de 15 minutos | El tope evita que le llenen la casilla; cada pedido exige el captcha y hay tope por IP | Cada 90 días |

### Límites conocidos, aceptados por criterio técnico en el repaso de seguridad del 1/1/2027

| Límite | Consecuencia | Qué lo acota o cómo se resuelve |
|---|---|---|
| Al reenviar la invitación de un owner mientras empieza la purga del negocio, la cuenta recién creada que sobra se borra en un paso aparte de la comprobación | En una coincidencia de instantes, otro negocio puede perder la cuenta que acaba de invitar. Si el borrado falla, la cuenta queda suelta y se anota en el registro. No da acceso a nadie | Se vuelve a invitar |
| El convertidor de logos atiende de a uno por proceso | Quien sube logos sin parar hace que otros negocios reciban "probá de nuevo" al subir el suyo. No afecta reservas ni turnos | Espera acotada y 429 `logo_ocupado`. Si pasara, se agrega un tope de subidas por negocio |
| La limpieza diaria de Google Calendar decide y registra el resultado en dos pasos, porque Google queda fuera de la transacción | Si coincide con un traspaso del mismo turno y además se corta el borrado inmediato, el evento puede quedar en el calendario anterior sin nada pendiente | Se borra a mano en ese calendario |
| Reactivar a alguien justo mientras confirma su email | Puede quedar aceptada sola otra invitación verdadera de esa misma cuenta, que la persona no eligió una por una. No cruza datos ni permisos entre negocios | La ventana es mínima; si la pertenencia no corresponde, el negocio la da de baja |
| El envío de la invitación de Supabase puede fallar o demorarse (por ejemplo, al llegar a su límite de envíos, que comparte todo el proyecto) | Los errores no se igualan entre un email con cuenta y uno sin ella: quien invita puede deducir que ese email ya tenía una cuenta, no en qué negocio. Es la excepción a lo que dice la sección 4 sobre las invitaciones | Topes de invitaciones por persona y por negocio; el límite de envíos de Supabase se fija por encima del uso esperado ([`docs/deploy.md`](../deploy.md), "Supabase Auth") |
| Conexiones de Google Calendar anteriores, sin la cuenta de Google guardada | No se pueden comparar por cuenta de Google: al revocar en otro lado pueden cortarse hasta reconectar, y al reemplazarlas no se retiran los eventos de la anterior. No expone datos | Toda conexión nueva guarda la cuenta; reconectar la completa |
