# web-backend

FastAPI (Render). API pública de la web de reservas (ARCHITECTURE.md §2.12): sin cuenta ni sesión para leer; para
reservar, la persona se identifica con un código de 6 dígitos que recibe por email y queda con una sesión en cookie. Es lo más
expuesto del sistema, así que entra a Postgres con su propio rol de mínimo privilegio, `web_reservas` (§3.2), y no
comparte pool ni credenciales con el dashboard, el bot ni el enviador.

Arranque: `uvicorn web_backend.main:crear_app_desde_entorno --factory --no-server-header --no-access-log` (variables en `config.py`; si
falta alguna o es insegura, el proceso no arranca). El access log de uvicorn va apagado (`--no-access-log` y, además, el
propio servicio lo deshabilita al crear la app): escribiría la IP del cliente y el query completo sin pasar por el filtro de
datos personales. En su lugar el servicio loguea método, ruta sin query, estado y duración.

## Piezas

- `config.py`: configuración por entorno, validada al arrancar. `WEB_DATABASE_URL` (rol `web_reservas`), `WEB_ORIGIN`
  (único origen permitido por CORS y por la defensa de origen: `https` y sin comodines; `http` solo hacia una máquina
  local), `SENTRY_DSN` (proyecto `turnos-web-backend`) y, opcional, `SUPABASE_URL` (no es un secreto: https y sin
  credenciales) para armar la URL pública del logo, y `DB_STATEMENT_CACHE_SIZE` (`0` si se conecta por el pooler de
  Supabase en modo transacción). El servicio no tiene ninguna clave de Storage ni de Supabase. Del
  acceso por código: `WEB_CLAVE_HMAC`, `TURNSTILE_SECRET_KEY`, `RESEND_API_KEY`, `EMAIL_REMITENTE`,
  `CODIGOS_LIMITE_EMAIL_HORA`, `CODIGOS_LIMITE_EMAIL_TOTAL_HORA`, `CODIGOS_LIMITE_SERVICIO_HORA`, `CODIGOS_LIMITE_IP_HORA`, `CODIGO_LIMITE_FALLOS_IP`, `CODIGO_LIMITE_FALLOS_IP_HORA`,
  `LOGIN_IP_HEADER` y `LOGIN_PROXIES_CONFIABLES` (ver abajo). Del origen exclusivo de Cloudflare: `ORIGEN_CABECERA_NOMBRE` y
  `ORIGEN_CABECERA_SECRETO` (cabecera secreta que Cloudflare agrega a cada pedido; sin ella, 403, salvo `GET /health`; sin las
  dos el servicio no arranca) y, solo en desarrollo, `ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO=1` (se rechaza en producción). De las reservas: `RESERVAS_LIMITE_IP_HORA` (reservas por
  hora desde una misma IP en un negocio; defecto 10, entero de 1 a 1000). De las denuncias: `REPORTES_EMAIL_DESTINO` (casilla
  @agendemos.ar que las recibe; defecto `seguridad@agendemos.ar`) y `REPORTES_LIMITE_IP_HORA` (por hora desde una misma IP,
  sumando todos los negocios; defecto 5, entero de 1 a 1000).
- `app.py`: fábrica de la app. Middlewares, de afuera hacia adentro: log de la petición (sin query ni cuerpo), headers de
  seguridad y captura de excepciones (`turnos_seguridad_http`), cabecera secreta de origen (`MiddlewareOrigenVerificado`: 403 sin ella), CORS de un solo origen (`GET`, `POST` y `DELETE`, con
  credenciales por la cookie), límite de cuerpo (`HTTP_MAX_BODY_BYTES`, 16 KiB por defecto), defensa de origen (`MiddlewareOrigen` de
  `turnos_sesion`) y límite de URL (2048 bytes, `entrada.py`). `/docs`, `/redoc` y `/openapi.json`
  están apagados. `GET /health` da 200 solo si Postgres responde `select 1` (503 sin detalles, con timeout de 3 s). El cuerpo trae `estado` y `commit` (el SHA que corre, de `RENDER_GIT_COMMIT`; `desconocido` si falta) y nada más.
- `rutas_negocio.py`: router de módulo, solo traduce HTTP. El dominio no conoce FastAPI: `negocio.py` (resolver el slug,
  armar la página, armar la URL del logo) y `huecos.py` (rango y cálculo con `turnos_dominio.calcular_huecos`); el SQL vive en
  `consultas.py`. `respuestas_negocio.py` son los modelos de salida.
- `respuestas_error.py` y `contrato.py`: las respuestas de error declaradas para el contrato (`errores` arma el `responses=` de cada ruta) y los cuerpos que se leen a mano, que el contrato incluye igual (ver "Contrato OpenAPI").
- `rutas_acceso.py`: router del acceso por código, solo traduce HTTP. Las reglas están en `acceso.py` (códigos, hashes,
  topes, sesión; sin FastAPI), las llamadas externas (captcha y email) en `externos.py`, el SQL en `consultas_acceso.py`,
  la cookie en `cookie_sesion.py` y los cuerpos y respuestas en `esquemas_acceso.py` y `respuestas_acceso.py`.
- `rutas_reservas.py`: router de las reservas, solo traduce HTTP. Las reglas están en `reservas.py` (consentimiento,
  datos de la ficha, límites, tope por IP, alta del turno con `turnos_dominio.alta.crear_turno` y avisos en el outbox;
  sin FastAPI), el SQL en `consultas_reservas.py`, la versión de la política en `politica.py` y los cuerpos y
  respuestas en `esquemas_reservas.py` y `respuestas_reservas.py`.
- `rutas_cambios.py`: router de cancelar y mover un turno propio y de los horarios para moverlo, solo traduce HTTP. Las
  reglas están en `cambios_turno.py` (aplica `turnos_dominio.cambios`, traduce sus errores y encola los avisos; sin
  FastAPI). `peticion.py` tiene lo que comparten las rutas con sesión: el 401 que borra la cookie y la lectura del cuerpo
  después de la sesión.
- `rutas_datos.py`: router de los datos propios (ver y borrar), solo traduce HTTP. La lectura y el borrado están en
  `datos_propios.py` y el SQL en `consultas_datos.py`; la re-autenticación que habilita ambos está en `acceso.py`.
- `rutas_espera.py`: router de la lista de espera y del enlace de un aviso de hueco, solo traduce HTTP. Las reglas
  están en `lista_espera.py` y `aviso_hueco.py` (sin FastAPI), el SQL en `consultas_espera.py` y los cuerpos y
  respuestas en `esquemas_espera.py` y `respuestas_espera.py`. El token y su hash los define
  `turnos_dominio.lista_espera`, que también usa quien ofrece el hueco.
- `rutas_enlace.py`: router del enlace privado de un turno, solo traduce HTTP. Las reglas están en `enlace_turno.py`
  (cancelar y mover son los de `cambios_turno.py`; sin FastAPI), el SQL en `consultas_enlace.py`, los cuerpos en
  `esquemas_enlace.py` y las respuestas en `respuestas_enlace.py`. El token se emite y se verifica en
  `turnos_dominio.enlace_turno`, que también usa quien manda el enlace. `tope_enlaces.py` es el tope por IP de los
  intentos con un enlace que no sirve, para este enlace y el de un aviso de hueco.
- `dependencias.py`: pool, reloj, configuración y los clientes de Turnstile y del email desde `app.state`; la
  transacción de cada negocio es `tenant_tx` con el tenant que resolvió la base, nunca uno que venga del pedido.

## Endpoints

| Método y ruta | Resultado |
|---|---|
| `GET /negocios/{slug}` | `{nombre, slug, logo, color_principal, color_secundario, direccion, zona_horaria, servicios[{id, nombre, articulo, duracion_minutos, precio, profesionales}], profesionales[{id, nombre, servicios}]}`. `logo` es la URL pública del objeto en el bucket `logos` (de solo lectura), armada con `SUPABASE_URL` y la ruta ya validada, sin llamar a Storage; `null` si no hay logo o falta `SUPABASE_URL`. Solo salen las claves de `settings` de `negocio.CLAVES_PUBLICAS_DE_SETTINGS`. |
| `GET /negocios/{slug}/huecos?servicio_id=&profesional_id=&desde=&hasta=` | `{zona_horaria, huecos[{inicio, fin}], limite_alcanzado, ultima_fecha}`. Sin `profesional_id` ("cualquiera") son los horarios en que hay libre alguno de los que hacen el servicio y se reservan por la web, sin repetir. Fechas `AAAA-MM-DD` del calendario del negocio, `hasta` inclusive; hasta 31 días por pedido y hasta la anticipación máxima del negocio desde hoy (`booking_max_advance_days`, de 1 a 365 días, 90 si no la configuró; se lee en cada consulta, así que un cambio del owner rige desde la siguiente). Para "ver más fechas" se pide la ventana siguiente (`desde` = día después del `hasta` anterior). Lo que pasa del límite se recorta; `limite_alcanzado` es verdadero cuando la ventana llega a `ultima_fecha` (el último día consultable) y entonces no hay más fechas que pedir; un pedido que empieza después responde `huecos` vacío con `limite_alcanzado` verdadero (200, nunca error). Una fecha anterior a hoy es 422 `fecha_fuera_de_rango`. El límite es de cada negocio y no hay negocios sin límite. `GET /negocios/{slug}/reservas/{reserva_id}/huecos` (mover) responde igual: recorta la ventana que se pasa del límite y trae `limite_alcanzado` y `ultima_fecha`; un pedido que empieza después del límite responde `huecos` vacío con `limite_alcanzado` verdadero (200), una vez validado el turno. La anticipación mínima es `booking_min_notice_minutes` del negocio. |
| `POST /negocios/{slug}/codigos` | Cuerpo `{email, turnstile_token}`. Verifica Turnstile y solo entonces genera un código de 6 dígitos con `secrets`, guarda su hash (vale 10 minutos) y lo envía por email. 202 `{estado: "enviado", vigencia_minutos: 10}`, igual exista o no el email. |
| `POST /negocios/{slug}/sesion` | Cuerpo `{email, codigo}`. Canjea el código (un solo uso, hasta 5 intentos) por una sesión: la cookie `web_sesion_<identificador opaco del negocio>` (`HttpOnly`, `Secure`, `SameSite=Strict`, 30 días) lleva el token; el cuerpo es `{estado: "sesion_iniciada", expira_en_seg}`. La primera vez crea la ficha del email en el negocio y lo deja como canal verificado. Una misma IP tiene un tope de intentos fallidos (429 `demasiados_intentos`, ver "Topes de intentos fallidos por IP"). Una cookie con un nombre desconocido se ignora y el pedido da 401 `sesion_invalida`. |
| `GET /negocios/{slug}/sesion` | `{autenticada: true, expira_en_seg, email_enmascarado}` si la cookie es una sesión vigente de este negocio (vence a los 14 días sin uso o a los 30 días desde que se creó, aunque se use; la lectura renueva el último uso a lo sumo una vez por hora); si no, 401 `sesion_invalida` y borra la cookie. `email_enmascarado` es el email de la ficha con la forma `f***@gmail.com` (primer carácter del local, `***` y el dominio completo, todo en minúsculas), calculado en el servidor: sirve para mostrar "reservás como…" en un dispositivo compartido sin exponer el email, que completo solo sale de `GET /mis-datos` con un código de los últimos 10 minutos. Un local de un solo carácter se oculta del todo (`***@ejemplo.test`); un dato que no es un email (sin `@`, vacío, con espacios) o una ficha sin email dan `null`, nunca un error. |
| `POST /negocios/{slug}/sesion/cerrar` | Revoca la sesión al instante y borra la cookie. 401 si no hay una sesión vigente. |
| `POST /negocios/{slug}/reservas` | Exige la sesión del negocio. Cuerpo `{servicio_id, profesional_id, inicio, nombre, telefono, acepta_politica, version_politica}` (`inicio` con zona horaria; `nombre` y `telefono` solo si la ficha todavía no los tiene; `acepta_politica` y `version_politica` solo si la persona no aceptó la versión vigente). 201 `{id, estado, servicio, profesional, inicio, fin, vence_en}`: `estado` es `confirmed` o, si el negocio tiene que aprobarla, `pending` con `vence_en`. Sin `profesional_id` (o `null`) se asigna uno libre y `profesional` dice quién es. El 409 `horario_ocupado` (acá y al mover) trae `alternativas`. |
| `POST /negocios/{slug}/reservas/{reserva_id}/cancelar` | Exige la sesión del negocio y que el turno sea de esa persona. 200 `{id, codigo, estado: "cancelled", inicio, fin}` (`codigo` es el código corto del turno, para el comprobante). Aplica el plazo del negocio (`cancelacion_plazo_horas`, 2 por defecto): pasado el plazo es 409 `fuera_de_plazo` con `horas_plazo`, para que la web diga que contacte al negocio. Encola el aviso al cliente y al negocio en la misma transacción y, si el turno estaba confirmado, la sincronización con Google Calendar (borra el evento), a 60 segundos por si su creación seguía en camino. |
| `POST /negocios/{slug}/reservas/{reserva_id}/mover` | Misma sesión y mismo plazo. Cuerpo `{inicio}` (con zona horaria). 200 `{id, codigo, resultado, inicio, fin, inicio_propuesto, fin_propuesto, cambio_vence_en}` (solo cambian día y hora): con `resultado: "movido"` el turno ya está en `inicio`; con `"pendiente_de_aprobacion"` (turno confirmado de un servicio con aprobación) el original sigue reservado y el nuevo horario espera al negocio hasta `cambio_vence_en`. Un pedido pendiente de aprobación se mueve directo. Avisa al negocio (y al cliente solo si se movió directo); un movimiento directo de un turno confirmado encola además la sincronización con Google Calendar (mueve el evento), y uno que espera al negocio no la encola. **Tope de movimientos:** un turno se mueve como mucho 3 veces y una persona, sumando sus turnos vigentes, 10; pasado el tope, 409 `demasiados_cambios` (sin `Retry-After`: hay que hablar con el negocio) sin tocar el turno ni encolar avisos. Mover al mismo horario o a uno inválido no gasta el tope. |
| `GET /negocios/{slug}/reservas/{reserva_id}/huecos?desde=&hasta=` | Exige la sesión y que el turno sea de esa persona. Misma forma que `GET /negocios/{slug}/huecos` (incluidos `limite_alcanzado` y `ultima_fecha`), pero el servicio y el profesional son los del turno, el propio turno no cuenta como ocupado (se puede correrlo a un horario que se solape con el actual), su horario actual no se ofrece y cada horario dura lo que dura el turno (mover conserva la duración), aunque el negocio haya cambiado la del servicio después de reservar; `mover` valida el mismo intervalo. Solo para un turno que todavía se puede cambiar: 409 si está fuera de plazo, ya no está vigente o tiene un cambio esperando al negocio. |
| `GET /negocios/{slug}/mis-turnos` | Exige la sesión del negocio. `{turnos[{id, codigo, servicio, profesional, inicio, fin, estado, inicio_propuesto, fin_propuesto, cambio_vence_en}], cancelados[{id, servicio, profesional, inicio, fin, desenlace, motivo}]}`, siempre de la persona de la sesión. `turnos` trae solo los pendientes o confirmados que todavía no terminaron (hasta 50, del más próximo al más lejano). `cancelados` trae los que no salieron (hasta 50), hasta 7 días después del horario que tenían: `desenlace` es `rechazado`, `vencido` (venció sin respuesta) o `cancelado`, y `motivo` es el que escribió el negocio al rechazar, o `null`. Los tres últimos campos de cada elemento de `turnos` son el cambio de horario que espera la aprobación del negocio (el horario pedido y hasta cuándo vence); son `null` si no hay ninguno o si ya venció. `atendia_antes` es quien lo atendía, solo si el turno se pasó a otra persona, esa ya no atiende y el turno no empezó; `profesional_atiende` es falso si quien figura ya no atiende. |
| `POST /negocios/{slug}/sesion/reautenticar` | Cuerpo `{email, codigo}` (el email de la sesión y un código nuevo, pedido con `POST /codigos`). Con el código correcto la sesión vuelve a tener una verificación reciente: 200 `{estado: "reautenticada", vigencia_minutos: 10}`. Sin sesión, 401 `sesion_invalida` (no gasta el código); código que no sirve o email de otra persona, 401 `codigo_invalido`; el mismo tope de intentos fallidos por IP que el ingreso (429 `demasiados_intentos`). |
| `PATCH /negocios/{slug}/mis-datos` | Exige sesión y un código verificado hace menos de 10 minutos. Cuerpo `{nombre?, telefono?}` (lo que no se manda no cambia), con las mismas validaciones y normalización que al reservar. Un teléfono que ya es de otra ficha se guarda igual: no une ni pisa nada. 200 con los datos como en `GET`. Hasta 20 pedidos de cambio por ficha y por hora, cambien algo o no (429 `demasiados_intentos` con `Retry-After`). |
| `POST /negocios/{slug}/mis-datos/email/codigos` | Mismas exigencias. Cuerpo `{email, turnstile_token}`: envía un código al email nuevo, con la vigencia, los intentos y los topes de `POST /codigos`. 202 igual sea de quien sea ese email; 422 `email_sin_cambios` si es el actual. Ese código no abre sesión. |
| `POST /negocios/{slug}/mis-datos/email` | Sesión y cuerpo `{email, codigo}`. Cambia el email de la ficha de este negocio, avisa al anterior, cierra las otras sesiones y pone una cookie nueva; 200 con los datos como en `GET`. 401 `codigo_invalido`; 409 `email_no_disponible` si es de otra ficha del negocio (no se cambia nada). |
| `GET /negocios/{slug}/mis-datos` | Exige sesión y un código verificado hace menos de 10 minutos. `{nombre, telefono, email, canales[{canal, identificador, verificado}], politica: {version, aceptada_at} \| null, lista_espera[]}` de la propia ficha, nada más (`lista_espera` trae sus pedidos en cualquier estado). |
| `DELETE /negocios/{slug}/mis-datos` | Mismas exigencias. Anonimiza la propia ficha con `anonymize_end_customer` (con el rol de la web), lo que borra sus canales, sesiones y códigos, y borra la cookie. Por cada turno suyo con un evento en Google Calendar, o confirmado sin id guardado, encola, en la misma transacción, la sincronización con Calendar: el servicio enviador reescribe el evento anonimizado. 204 sin cuerpo; una segunda vez es 401, porque la sesión ya no existe. |
| `POST /negocios/{slug}/lista-espera` | Exige la sesión del negocio. Cuerpo `{servicio_id, profesional_id, dia, franja, nombre, telefono, acepta_politica, version_politica}` (`profesional_id` nulo o ausente es "cualquiera"; `franja`: `manana`, `tarde` o `cualquiera`; datos y consentimiento como al reservar). 201 con el pedido (`{id, servicio_id, servicio, profesional_id, profesional, dia, franja, estado}`); 200 con el mismo si ya estaba anotado, sin duplicarlo ni gastar cupo. `dia` entre hoy y la anticipación máxima (422 `fecha_fuera_de_rango`). Topes: 5 pedidos activos por buzón de email (409 `tope_de_pedidos_activos`) y 10 altas por hora desde una IP en un negocio (429 `demasiados_pedidos`). |
| `GET /negocios/{slug}/lista-espera` | Exige la sesión. `{pedidos: [...]}`: los pedidos activos propios desde hoy. |
| `DELETE /negocios/{slug}/lista-espera/{pedido_id}` | Exige la sesión. Da de baja un pedido activo propio (204); uno ajeno, inexistente o ya cerrado es 404 `no_encontrado`. |
| `POST /negocios/{slug}/aviso-hueco` | Sin sesión. Cuerpo `{token}` (el del enlace: nunca va en la ruta ni en la query). `{negocio, servicio, profesional, inicio, fin}`, sin escribir nada. Un token inexistente, vencido, revocado, usado, de otro negocio o de un profesional que la persona no eligió: el mismo 404 `hueco_no_disponible`. Esos intentos tienen tope: 10 por hora desde una IP en un negocio (429 `demasiados_intentos`); el tope no frena a un enlace que sirve. |
| `POST /negocios/{slug}/aviso-hueco/confirmar` | Exige la sesión (código de 6 dígitos por email) de la persona que se anotó: con el enlace solo no se confirma nada (403 `hueco_de_otro_email` con otra). Cuerpo `{token, nombre, telefono, acepta_politica, version_politica}` (lo último solo si falta, como al reservar). Crea el turno con las reglas, límites y avisos de una reserva (201, mismo cuerpo que `POST /reservas`), marca el aviso como usado y el pedido como cumplido. Si el horario ya se tomó, 409 `horario_ocupado` con `alternativas`. |
| `POST /negocios/{slug}/enlace-turno` | Sin sesión: la credencial es el token del enlace, en el cuerpo `{token}` (nunca en la ruta ni en la query). `{negocio, codigo, servicio, profesional, inicio, fin, estado, confirmado, inicio_propuesto, fin_propuesto, cambio_vence_en, en_plazo, horas_plazo, contacto}` de ese turno, sin escribir nada y sin datos de la persona; `contacto` es el del local (`local_contacto`) solo si ya no está en plazo. Un token que no sirve: 404 `enlace_no_disponible`; con 10 intentos así en una hora desde una IP, 429 `demasiados_intentos`. `atendia_antes` es quien lo atendía, solo si el turno se pasó a otra persona, esa ya no atiende y el turno no empezó; `profesional_atiende` es falso si quien figura ya no atiende. |
| `POST /negocios/{slug}/enlace-turno/confirmar` | Cuerpo `{token}`. Anota que la persona va a asistir; repetirlo no cambia nada. 200 con los datos del turno (`confirmado: true`); 409 `turno_no_modificable` si el turno ya no se puede confirmar. Mover el turno borra la confirmación. |
| `POST /negocios/{slug}/enlace-turno/cancelar` | Cuerpo `{token}`. Cancela ese turno con las mismas reglas, avisos y respuesta que cancelar con sesión; el enlace deja de servir. Fuera de plazo, 409 `fuera_de_plazo` con `horas_plazo` y `contacto`. |
| `POST /negocios/{slug}/enlace-turno/horarios` | Cuerpo `{token, desde, hasta}`. Los horarios libres para mover ese turno, como `GET .../reservas/{reserva_id}/huecos`; no escribe nada. |
| `POST /negocios/{slug}/enlace-turno/mover` | Cuerpo `{token, inicio}`: solo día y hora. Mismas reglas, topes, avisos y respuesta que mover con sesión, sobre ese turno y sin crear otro; el enlace sigue sirviendo y vence con el nuevo horario. |
| `GET /health` | `{"estado": "ok"}` o 503 `{"estado": "no_disponible"}`. |

Un slug inexistente, de un negocio suspendido o dado de baja, reservado o con forma inválida da el mismo
`404 {"detail": {"codigo": "no_disponible"}}`: la base no los distingue y la respuesta tampoco. Un slug anterior (dentro de
sus 180 días) responde `301` con `Location` al pedido equivalente en el slug vigente y `slug_vigente` en el cuerpo.

## Acceso por código

- **Quién es el negocio.** El de la base a partir del slug de la ruta, igual que en la página; un slug anterior vigente se
  acepta como el vigente. Los códigos y las sesiones son de ese negocio: una cookie de otro negocio no vale (el nombre de la
  cookie lleva el id del negocio, así quien reserva en dos negocios tiene dos sesiones independientes).
- **Qué se guarda.** Solo hashes: el email y la IP como HMAC-SHA-256 con `WEB_CLAVE_HMAC` (la base no ve la clave: sin ella
  un código de 6 dígitos se adivinaría por fuerza bruta desde un volcado), el código también como HMAC y el token de la
  cookie como SHA-256. El token nunca va en un cuerpo de respuesta ni en un log. Cada pedido de código guarda además la
  ficha del email cuando ya existe; los pedidos anteriores a que existiera quedan ligados a ella cuando se verifica el
  email (así se borran todos los códigos al anonimizarla).
- **Código.** Se compara con `hmac.compare_digest` (también cuando el email no pidió ningún código). Solo vale el más
  reciente pedido para ese email. Un código equivocado gasta un intento; con 5 gastados ya no se acepta ni el correcto.
  Código inexistente, vencido, usado, sin intentos o equivocado dan la misma respuesta (401 `codigo_invalido`).
- **Topes de pedidos** (en la base, así valen con varias instancias): por email en un negocio, en los últimos **15 minutos**
  (`CODIGOS_LIMITE_EMAIL_HORA`, 5; el nombre dice "hora" por compatibilidad) y por IP real en la última hora
  (`CODIGOS_LIMITE_IP_HORA`, 20), cada uno por negocio e independiente del otro. Los de email cuentan en 15 minutos y no en una hora, pero esos 15
  minutos son la ventana del tope, no un máximo del bloqueo: quien conoce el email de otra persona y sigue pidiendo
  códigos a su nombre la deja sin códigos nuevos mientras sigan los pedidos. Desde
  el 4.º pedido de un email en la ventana el captcha de Turnstile sigue siendo obligatorio (lo es en todos los pedidos).
  Al pasarse, 429 `demasiados_pedidos` con `Retry-After` (segundos hasta que el pedido que corresponde sale de la
  ventana); la respuesta es la misma para los dos y no dice el contador. Un pedido rechazado no cuenta. La IP sale del
  encabezado de `LOGIN_IP_HEADER` (`CF-Connecting-IP` detrás de Cloudflare, y solo se confía en pedidos que pasaron la
  verificación de la cabecera secreta de origen; con `X-Forwarded-For`, `LOGIN_PROXIES_CONFIABLES`) y solo se guarda su HMAC.
  **Todos los topes por IP (códigos, canjes fallidos, reservas y denuncias) cuentan el origen por red:** una IPv4 por su
  dirección, una IPv4 mapeada en IPv6 como esa IPv4 y una IPv6 por su /64, así que rotar de dirección dentro de una misma
  /64 no da un tope nuevo.
- **Topes de reserva por buzón.** `booking_max_active_per_customer` y `booking_max_per_hour` suman los turnos de todas las
  fichas del negocio con el mismo buzón de fondo (`email_alias`: sin `+etiqueta` y, en Gmail, sin puntos): `ana.perez`,
  `anaperez` y `ana+1` comparten el cupo. El email de la ficha no cambia.
- **Tope general por email, sumando todos los negocios** (`CODIGOS_LIMITE_EMAIL_TOTAL_HORA`, 10 por defecto en cada
  período de 15 minutos; entero de 1 a 1000 y nunca menor que `CODIGOS_LIMITE_EMAIL_HORA`: un valor menor impide arrancar).
  Sin él, una persona podría recibir 5 códigos de cada negocio. La clave que se cuenta lleva el período de 15 minutos en
  curso, así el tope se renueva solo y el `Retry-After` nunca pasa de 15 minutos (es la espera hasta el período siguiente: si los pedidos siguen, se vuelve a llenar). Se cuenta en `pedidos_codigo_web_global`, una tabla que no es de ningún
  negocio y que el rol `web_reservas` no puede leer ni escribir: solo ejecuta `registrar_pedido_codigo_global`, que
  cuenta y registra en un paso y devuelve únicamente si se admite y cuánto esperar. Guarda un HMAC del email con un
  dominio propio y sin el negocio (no coincide con el `email_hash` de `codigos_web`), y cada llamada borra los
  registros de más de una hora de todos los emails; el job de vencimiento los borra además cada 15 minutos, para que no queden si no entra otro pedido (75 minutos como máximo). Se consulta después de los topes por negocio y de sus locks y es lo
  último que toma un lock, así que no puede formar un deadlock con ellos. Al pasarse, la misma respuesta 429 que los
  otros topes. Un pedido rechazado por cualquiera de los tres no cuenta en ninguno; si el envío falla, el pedido sí
  cuenta.
- **Tope del servicio entero** (`CODIGOS_LIMITE_SERVICIO_HORA`, 500 por defecto; entero de 1 a 100000): los códigos que
  envía el servicio en la última hora, sea cual sea el email, la IP o el negocio. Corta un abuso que pasó los demás topes y
  protege la cuota de Resend, que comparten los avisos de turnos: esos no pasan por este tope y se siguen enviando. Usa la
  misma función de la base con una clave fija (HMAC con dominio propio, sin email ni negocio) y se consulta al final, así un
  pedido rechazado por otro tope no gasta cupo. Al llenarse: 429 `demasiados_pedidos` con `Retry-After`, igual que los
  demás, y una alerta `tope_global_de_codigos_lleno` a Sentry (sin email ni IP).
- **Pedidos en curso por IP**: toda ruta que toma una conexión de la base admite, entre todas, hasta 3 conexiones tomadas
  a la vez por los pedidos de una misma IP, menos que el pool de conexiones (5). El máximo se aplica donde se toma la
  conexión y dura lo que ella dura; se cuenta en memoria. Sin lugar, el pedido espera sin conexión hasta 3 s, en orden de
  llegada y con hasta 24 en la fila por IP; pasado eso es 429 `demasiados_intentos` con `Retry-After: 1`. La activación de
  un código cuyo email ya salió espera su lugar sin ese rechazo. Quienes comparten IP comparten el máximo.
- **Cuerpo del pedido**: en los métodos que escriben se lee entero antes de llegar a la ruta, con un plazo de 10 s; el que
  no termina de llegar es 408 `pedido_incompleto` y no ocupa lugar ni conexión.
- **Topes de intentos fallidos por IP** (al canjear, en `POST /sesion` y en `POST /sesion/reautenticar`, que comparten el
  mismo conteo). Cada código admite 5 intentos en total; quien conozca el email de otra persona podría gastarlos desde su
  conexión y dejarla sin entrar, y un tope solo por hora no alcanza (5 intentos entran en cualquier tope razonable). Por
  eso una misma IP no puede gastar más de 3 de los 5 (`CODIGO_LIMITE_FALLOS_IP`; entero de 1 a 4, siempre menor que los
  intentos del código: un valor mayor o igual impide arrancar) sobre el código vigente de un email, y además no más de 20
  por hora y negocio sumando todos los emails (`CODIGO_LIMITE_FALLOS_IP_HORA`; 1 a 1000), cada tope independiente del
  otro. Al pasarse, 429 `demasiados_intentos` con `Retry-After`, sin comparar nada ni gastar intentos del código: la
  persona dueña del email lo canjea desde otra IP, y pedir un código nuevo le devuelve los intentos a quien se
  equivocó. Los canjes correctos no cuentan. Cada rechazo cuenta, haya o no un código pedido y exista o no el email
  (código inexistente, vencido, usado, sin intentos o equivocado), así la respuesta, con 401 o con 429, no revela si hay
  un código; el 429 es el mismo para los dos topes. Con IP desconocida no se cuenta ni se limita: valen solo los 5 intentos
  del código. Los fallos se guardan en la base, solo como HMAC del email y de la IP, una hora, y se borran al purgar el
  negocio; el conteo toma un lock por negocio e IP, así canjes simultáneos no pasan el tope. El servicio no escribe
  ninguna IP, email ni código en sus logs ni en Sentry.
- **Llamadas externas** (Turnstile y Resend): clientes HTTP creados al arrancar y cerrados al apagar, con plazos
  explícitos (Turnstile 5 s por conexión y 8 s en total; Resend 3 s de conexión y 10 s en total, un reintento solo ante 429
  o 5xx) y siempre fuera de una transacción de base. Si Turnstile no responde: 503 `turnstile_no_disponible` (falla
  cerrado: no se genera nada). Si Resend falla: 503 `envio_no_disponible`, el mismo para todos los emails; el pedido nace
  pendiente (`codigos_web.activado_at` nulo) y se activa en otra transacción solo cuando el envío salió bien: hasta
  entonces el código anterior sigue vigente (el canje solo mira activados). Si el envío falla (o lanza cualquier cosa
  inesperada) el pendiente nunca se activa y se marca abandonado; si se cancela o el proceso se corta, queda pendiente.
  Si falla la base al activar, o el pedido ya no existe, la respuesta es el mismo 503 `envio_no_disponible`. El tope por
  email cuenta los activados y los pendientes de los últimos dos minutos (un envío en curso: sin eso, pedidos simultáneos
  pasarían todos el tope); un pendiente abandonado o más viejo no cuenta, así seis fallos seguidos no agotan el tope.
  Los topes por IP y general sí cuentan todo pedido. Los pendientes los borra la misma poda de una hora.
- **Auditoría.** Cada escritura deja su fila de `audit_log` por `write_audit_log` con el actor `web` (lo deriva la base
  del rol) y el negocio del contexto: `web_codigo_pedido`, `web_codigo_fallido`, `web_codigo_usado`, `web_ficha_creada`,
  `web_canal_email_verificado`, `web_codigos_vinculados`, `web_sesion_creada`, `web_sesion_cerrada` y
  `web_sesion_reautenticada`. Cuando se conoce la ficha, es el actor.
  La metadata nunca lleva email, IP, código ni token.
- **CSRF.** Todo método que escribe exige `Origin` igual a `WEB_ORIGIN` (403 `origen_no_permitido`), además de
  `SameSite=Strict` y del CORS de un solo origen.

## Reservas

- **Quién reserva.** La ficha de la sesión, que el acceso por código vinculó al email verificado (existe en el negocio, es
  la misma; si no, se creó al canjear el código, con el email como canal verificado). El pedido nunca elige otra ficha. El
  teléfono es un dato más de esa ficha: se normaliza a E.164 y se guarda si la ficha no tenía uno, pero nunca se usa para
  buscar ni unir otra ficha (reservar con el teléfono de otro cliente no da acceso a su ficha ni a sus turnos). Lo que la
  ficha ya tiene no se pisa.
- **Consentimiento.** La primera vez (o cuando la política cambió) la persona tiene que aceptar la política vigente:
  `acepta_politica` en `true` y `version_politica` igual a `politica.VERSION_POLITICA`, que es la misma versión que declara
  el frontend (un test las compara). Sin aceptar es 422 `consentimiento_requerido`; con una versión que no es la vigente,
  409 `politica_desactualizada`. En los dos casos no se escribe nada. Al reservar se guardan `politica_version` y
  `politica_aceptada_at` en la ficha. Quien ya aceptó la versión vigente no la acepta de nuevo.
- **El turno.** Usa `turnos_dominio.alta.crear_turno`, con el modo de confirmación del servicio y el profesional
  (`auto`: `confirmed`; `approval`: `pending`, que vence a las `booking_approval_timeout_hours` del negocio o al inicio del
  turno, lo que ocurra antes; `deposit` no se ofrece) y los límites de reserva del negocio (`booking_min_notice_minutes`,
  `booking_max_active_per_customer`, `booking_max_per_hour`), además de hasta la anticipación máxima del negocio (90 días por defecto). Un horario que no está
  libre (ocupado, fuera de la agenda o no alineado a la grilla de 15 minutos) es 409 `horario_ocupado`. Reservar sobre un
  turno pendiente ya vencido lo libera y deja el aviso de vencimiento para quien lo pidió.
- **Sin elegir profesional ("cualquiera").** Sin `profesional_id` el turno va, entre los libres a esa hora, a quien tenga
  menos turnos no cancelados ese día en la zona del negocio (empate: siempre el mismo orden). La regla es de
  `turnos_dominio.asignacion`, que serializa estos repartos por (negocio, día); si justo otro tomó el horario con ese
  profesional, se intenta con el siguiente, y la exclusión de superposición de la base impide la doble reserva. El modo de
  confirmación es el de quien recibe el turno.
- **Horarios cercanos.** El 409 `horario_ocupado`, al reservar o al mover, trae
  `alternativas[{inicio, fin, profesional_id, profesional}]` y `de_otros_profesionales`: hasta tres horarios libres del
  mismo servicio (vacía si no hay ninguno), primero los del mismo día, por cercanía a la hora pedida, y después los de
  días siguientes, dentro de la anticipación mínima y máxima del negocio. Si se eligió un profesional son solo suyos,
  aunque sean menos de tres; recién si no tiene ninguno en ese rango son de otros, con `de_otros_profesionales`
  verdadero. Sin profesional elegido ("cualquiera") se combinan todos. Nunca se reserva con otro profesional que el
  pedido. Al mover son siempre del profesional del turno.
- **Reintento seguro (`Idempotency-Key`).** `POST /negocios/{slug}/reservas` acepta la cabecera `Idempotency-Key`, un UUID
  que genera quien reserva, uno por intento (formato inválido, vacío o repetida en dos cabeceras: 422
  `clave_idempotencia_invalida`, sin llegar a la base). Si la respuesta se pierde (corte de red o tiempo agotado después de
  que el turno ya se creó), repetir el pedido con la misma clave devuelve el mismo turno, con el mismo cuerpo y 201, más
  `Idempotent-Replayed: true`: no crea otro turno, no gasta cupo (ni el tope por IP, ni los límites del negocio, ni el
  horario libre: el turno ocupa su propio horario) y no vuelve a encolar avisos. La clave se reclama en la base
  (`reclamar_clave_reserva_web`) en la misma transacción que crea el turno, justo después de comprobar la ficha: si la
  reserva falla por cualquier motivo no queda clave y el reintento arranca limpio. La clave es de la persona y del
  negocio: la misma clave de otra persona o de otro negocio es otro intento, nunca devuelve turnos ajenos. Se compara el
  pedido (servicio, profesional, horario, nombre, teléfono y consentimiento, con un HMAC): la misma clave con otro pedido
  es 409 `clave_reutilizada` (el profesional es parte del pedido, también cuando no se manda: un reintento de "cualquiera"
  sin profesional devuelve el mismo turno con quien se le asignó, y uno que cambia de profesional no crea un segundo turno). Si el turno de la clave ya no está vigente (se
  canceló, venció el pendiente o ya pasó), el reintento no lo presenta como reserva: 409 `reserva_ya_no_vigente`, y
  quien quiera reservar de nuevo usa una clave nueva. Un deadlock o fallo de serialización al reclamar la clave se
  reintenta una vez y, si persiste, es 409 `reintentar_reserva` (mismo reintento con la misma clave); si la transacción se
  cierra sin el turno (FK de la clave, 23503) o la base no decide, 409 `reserva_no_completada`. Las claves se conservan 24
  horas. Sin la cabecera se reserva como siempre.
- **Avisos.** En la misma transacción de la reserva se encolan en el outbox el aviso al cliente
  (`encolar_aviso_segun_canales`) y el aviso al negocio (`encolar_aviso_negocio`). Este servicio no envía nada por la
  reserva: los envía el servicio enviador. Si el turno quedó confirmado se encola además, en la misma transacción, la
  sincronización con Google Calendar (`encolar_sincronizacion_calendario`: la fila solo lleva el id del turno y el
  servicio enviador crea el evento leyendo el estado del turno al procesarla); un pedido pendiente de aprobación no la
  encola, porque un pendiente nunca va al calendario.
- **Tope por IP.** Hasta `RESERVAS_LIMITE_IP_HORA` reservas por hora desde una misma IP en un negocio; la siguiente es
  429 `demasiadas_reservas` con `Retry-After`. Se cuenta en la base (`reservas_web_ip`, solo el HMAC de la IP con
  `WEB_CLAVE_HMAC`, una hora de retención) bajo un lock por (negocio, IP), así vale con varias instancias. El lock se
  intenta sin esperar: con otra reserva de esa IP en curso es 429 `reintentar_reserva` con `Retry-After: 1`, sin escribir
  nada (un reintento con la misma `Idempotency-Key` de una reserva ya hecha la devuelve igual). Cuentan las
  reservas creadas, no los intentos rechazados; una IP desconocida no cuenta.
- **Denunciar un negocio.** `POST /negocios/{slug}/reportes` (`rutas_reportes.py`, reglas en `reportes.py`) recibe un
  `motivo` de una lista cerrada (`suplantacion`, `contenido_inapropiado`, `fraude`, `spam`, `otro`), un `texto` de hasta
  500 caracteres sin HTML ni caracteres de control (obligatorio, de al menos 10, con `otro`) y el token de Turnstile, sin
  sesión. Envía un email con el negocio, el motivo y el texto a `REPORTES_EMAIL_DESTINO`; no guarda la denuncia ni nada de
  quien denuncia: lo único que queda en la base es el conteo de los topes, como HMAC de la IP (con la clave
  `WEB_CLAVE_HMAC` y un dominio propio) en el registro general de la base (`registrar_pedido_codigo_global`, una hora de
  retención). Topes: `REPORTES_LIMITE_IP_HORA` por IP entre todos los negocios y 2 por IP y negocio; el pasado es 429
  `demasiados_pedidos` con `Retry-After`, y un pedido rechazado no gasta cupo. Responde 202 `recibida` exista o no el
  negocio (el tope se cuenta antes de buscarlo y no se envía nada si no existe); si el email falla, 503
  `envio_no_disponible`, nunca un 500. El aviso nunca nombra a otro negocio.
- **Auditoría.** Cada escritura deja su fila de `audit_log` con el actor `web` y la ficha como actor: `booking_created`,
  `web_politica_aceptada` y `web_ficha_completada`. La metadata nunca lleva nombre, teléfono ni email.
- **Entradas.** `nombre` hasta 100 caracteres, `telefono` hasta 30, `inicio` hasta 40, `version_politica` hasta 50 y los ids
  exactamente 36; lo que no cumple es 422 `parametros_invalidos` sin repetir lo recibido, nunca un 500. Los campos que
  no existen se rechazan.

## Ver y borrar los propios datos

- **Verificación reciente.** Además de la sesión, ver o borrar los datos exige que la sesión haya verificado un código
  hace menos de 10 minutos: el del ingreso o el de `POST /sesion/reautenticar`. El momento queda en
  `sesiones_web.codigo_verificado_at` y la edad la calcula la base con su reloj (`verificada_hace_seg`); con 9:59 vale,
  con 10:00 ya no. Sin ella, 403 `requiere_codigo_reciente` y la sesión sigue valiendo.
- **Re-autenticar** reutiliza el canje del ingreso (mismo código de 6 dígitos, mismos intentos, un solo uso, mismos topes
  de pedidos). El email tiene que ser el de la ficha de la sesión; con el de otra persona no se gasta ningún intento.
- **Borrado.** Lo hace la función de la base `anonymize_end_customer`, que el rol de la web puede ejecutar (el servicio no
  repite su lógica): deja en blanco nombre, teléfono, email y política, borra los canales, las sesiones (todas) y los
  códigos de la ficha, cancela los turnos pendientes que todavía no empezaron (los confirmados quedan, sin cliente
  identificable) y deja en `audit_log` la constancia con el actor `web`, sin los valores originales. La ficha es siempre la
  de la sesión: nada del pedido elige de quién son los datos.
- **Editar nombre y teléfono.** Mismas exigencias que ver. El teléfono solo se guarda en la ficha de la sesión: nunca se
  usa para buscar, unir ni rechazar contra otra. `audit_log` (`web_datos_editados`) nombra los campos, nunca los valores.
- **Cambiar el email** (`cambio_email`). El código se pide al email nuevo y queda atado al negocio, a la ficha y a ese
  email, en un dominio de hash propio: no sirve para abrir sesión, ni uno de ingreso para cambiar el email. Hasta
  confirmarlo sigue valiendo el anterior. Recién con el código correcto se mira si el email es de otra ficha. Al cambiar
  se cierran todas las sesiones y códigos de la ficha, se abre una sesión nueva para quien confirmó, se avisa al email
  anterior (si el aviso falla, el cambio queda hecho y se reporta) y queda `web_email_cambiado` en `audit_log`.

## Errores

Todo error es `{"detail": {"codigo", "mensaje"}}`, sin repetir lo recibido.

| Estado | Código | Cuándo |
|---|---|---|
| 301 | `slug_redirigido` | Slug anterior vigente: `Location` al pedido equivalente en el slug vigente. |
| 404 | `no_disponible` | Slug que no resuelve (ver arriba). |
| 404 | `no_encontrado` | Ruta inexistente, servicio o profesional que no se puede reservar en ese negocio, o ficha de la sesión que ya no existe. |
| 400 | `turnstile_invalido` | El captcha no pasó (token ausente, vencido o rechazado). |
| 401 | `codigo_invalido` | El código no abre sesión, por cualquier motivo. |
| 401 | `sesion_invalida` | Sin cookie de sesión, o sesión revocada, vencida o de otro negocio (borra la cookie). |
| 403 | `requiere_codigo_reciente` | Ver, editar o borrar los propios datos sin un código verificado en los últimos 10 minutos. |
| 403 | `origen_no_permitido` | Método que escribe con `Origin` ausente o distinto de `WEB_ORIGIN`. |
| 405 | `metodo_no_permitido` | Un método que la ruta no admite. |
| 429 | `demasiados_pedidos` | Tope de códigos por email o por IP, con `Retry-After`. |
| 429 | `demasiados_intentos` | Tope de intentos fallidos por IP al canjear un código (sobre el código vigente de un email o por hora), con `Retry-After`. |
| 408 | `pedido_incompleto` | El cuerpo de un método que escribe no terminó de llegar en 10 s. |
| 413 | `cuerpo_demasiado_grande` | Cuerpo por encima del límite. |
| 414 | `url_demasiado_larga` | Ruta más query por encima de 2048 bytes. |
| 422 | `parametros_invalidos` | Parámetro ausente, mal formado o demasiado largo; el cuerpo trae la lista de nombres de los parámetros con problema. |
| 422 | `consentimiento_requerido` | Falta aceptar la política de privacidad vigente (no se escribe nada). |
| 409 | `politica_desactualizada` | La versión de la política que mandó el cliente no es la vigente. |
| 422 | `datos_requeridos` | La ficha no tiene nombre o teléfono y el pedido no los trae. |
| 422 | `nombre_invalido`, `telefono_invalido`, `inicio_invalido` | Nombre vacío, sin ninguna letra o con caracteres de control o de formato Unicode (invertir el texto, ancho cero, saltos de línea); teléfono que no es un número válido; horario sin zona horaria o mal formado. |
| 422 | `anticipacion_insuficiente`, `fecha_fuera_de_rango` | El horario está antes de la anticipación mínima del negocio o más allá de la anticipación máxima del negocio (al reservar, al mover y al pedir horarios; el mensaje trae su número de días). |
| 409 | `horario_ocupado` | El horario no está libre. |
| 422 | `sin_cambios` | Editar los propios datos sin mandar nombre ni teléfono. |
| 422 | `email_sin_cambios` | Pedir el cambio de email al email que la ficha ya tiene. |
| 409 | `email_no_disponible` | El email nuevo, ya verificado, es de otra ficha del negocio: no se cambia nada. |
| 422 | `clave_idempotencia_invalida` | La cabecera `Idempotency-Key` no es un UUID (o viene dos veces). |
| 409 | `clave_reutilizada` | La misma `Idempotency-Key` ya se usó con otro pedido. |
| 409 | `reserva_ya_no_vigente` | El turno de esa `Idempotency-Key` ya no está vigente (cancelado, vencido o pasado): reservar de nuevo con una clave nueva. |
| 409 | `reintentar_reserva`, `reserva_no_completada` | La base no pudo decidir la reserva (deadlock persistente) o la transacción se cerró sin el turno: reintentar con la misma clave. |
| 429 | `reintentar_reserva` | Otra reserva de la misma IP se está tomando en este negocio (con `Retry-After: 1`): reintentar. |
| 404 | `no_encontrado` | Al cancelar, mover o pedir horarios de un turno: no existe, es de otra persona o de otro negocio, o el id no tiene forma de id (todos dan la misma respuesta). |
| 409 | `fuera_de_plazo` | Faltan menos horas que el plazo del negocio para el turno (o ya pasó); trae `horas_plazo` y, desde el enlace del turno, `contacto` (el del local, si lo cargó). |
| 404 | `enlace_no_disponible` | El enlace del turno no sirve: inexistente, revocado, vencido, de otro negocio, de un turno cancelado (también el rechazado y el vencido) o que ya empezó, o de una ficha anonimizada (todos dan la misma respuesta). |
| 429 | `demasiados_intentos` | Demasiados intentos fallidos desde una IP al canjear un código o con un enlace que no sirve, demasiados pedidos a la vez desde una IP o demasiados pedidos de cambio de los propios datos (con `Retry-After`). |
| 409 | `turno_no_modificable`, `cambio_ya_pendiente`, `demasiados_cambios` | El turno ya estaba cancelado o terminado; ya hay un cambio de horario esperando al negocio; o el turno (3) o la persona (10) llegó al tope de movimientos. |
| 422 | `horario_pasado`, `horario_sin_cambios` | El horario nuevo ya pasó o es el que el turno ya tiene. |
| 404 | `negocio_inexistente` | El negocio desapareció entre resolver el slug y leer su anticipación máxima. |
| 503 | `anticipacion_maxima_no_disponible` | La base no respondió al leer la anticipación máxima del negocio (con `Retry-After: 1`): no se reservó, movió ni calculó nada. |
| 503 | `operacion_para_reintentar` | Un deadlock o fallo de serialización persistió tras reintentar una vez (con `Retry-After: 1`). |
| 409 | `tope_de_turnos_activos` | La persona ya tiene el máximo de turnos pendientes o confirmados del negocio. |
| 429 | `demasiadas_reservas` | Tope de reservas por hora de la persona o de la IP (con `Retry-After`). |
| 422 | `email_invalido` | El email no tiene forma de email (minúsculas, solo ASCII, hasta 254 caracteres). |
| 422 | `fecha_invalida`, `rango_invalido`, `rango_demasiado_grande`, `fecha_fuera_de_rango` | Fechas del pedido de huecos. |
| 503 | `base_no_disponible`, `servicio_ocupado` | Base caída, rol sin permiso, pool agotado o consulta vencida (con `Retry-After`). |
| 503 | `borrado_no_disponible` | La base no pudo anonimizar la ficha (por ejemplo, falta la clave que pseudonimiza su canal de chat): no se tocó nada y la sesión sigue. |
| 503 | `turnstile_no_disponible`, `envio_no_disponible` | Turnstile o el proveedor de email no responden (con `Retry-After`). |
| 500 | `error_interno` | Excepción no prevista: respuesta genérica; el detalle va solo a Sentry, sin datos personales. |

## Contrato OpenAPI

El contrato está versionado en `contratos/web-backend.openapi.json` (se genera con `python scripts/contrato_openapi.py`, con
las dependencias de `requirements-dev.lock`; `/docs`, `/redoc` y `/openapi.json` siguen apagados en el servicio) y de él
sacará la web los tipos de la API.

- **Respuestas de éxito.** Cada ruta declara su modelo (`response_model`), con todos los campos obligatorios (lo opcional
  va como `null`) y sin ids internos: no sale el id del negocio ni el de la ficha, ni tokens ni hashes. Un test recorre todas
  las rutas y falla si alguna no lo declara o si un modelo de respuesta trae un dato interno. Además de los 200, el
  contrato declara el 201 y el 202, el 204 de borrar los datos y el 301 de un slug anterior (con `Location`), y los
  encabezados `Set-Cookie` (la sesión viaja solo por cookie) y `Retry-After`.
- **Cuerpos de entrada.** Viven en `esquemas_acceso.py` y `esquemas_reservas.py`. Reservar y mover leen y validan el cuerpo
  a mano, después de la sesión (un pedido sin sesión es 401 aunque el cuerpo esté mal); el contrato los declara igual con
  `openapi_extra` (`peticion.cuerpo_json`) y un test fija que el orden no se invierta.
- **Errores.** Toda ruta declara los errores que puede recibir cualquier pedido (404, 413, 414, 422, 500, 503 y, si
  escribe, 403) y los propios. Todos tienen la forma `{"detail": {"codigo", "mensaje"}}` (`ErrorOut`). Los tres que llevan
  un dato más tienen su modelo, que extiende esa forma sin cambiarla y con el `codigo` fijo: `ErrorParametrosOut`
  (`parametros_invalidos`, con `campos`) en todo 422, `ErrorFueraDePlazoOut` (`fuera_de_plazo`, con `horas_plazo`) en el 409
  de cancelar, mover y pedir horarios (`ErrorFueraDePlazoEnlaceOut`, que además trae `contacto`, en las rutas del enlace del turno), y `ErrorRedirigidoOut` (`slug_redirigido`, con `slug_vigente`) en el 301. Un test
  provoca errores en todas las rutas y verifica que cada estado devuelto está declarado y que el cuerpo cumple el modelo.
- **Cuerpos inválidos.** Un cuerpo que no se puede leer (bytes que no son UTF-8), mal formado, vacío, sin tipo JSON o que no cumple el modelo es siempre 422 `parametros_invalidos`, en las rutas con modelo de FastAPI y en las que lo leen a mano; el 400 es solo `turnstile_invalido`. Una ruta con barra final es un 404 (no hay redirección).
- **Fuera del contrato por ruta.** Los 404 y 405 del enrutador tienen la misma forma pero no se declaran en cada operación; el preflight de CORS lo responde el middleware con texto plano (`OK` o `Disallowed CORS origin`). Un test fija esas excepciones.
- **CORS.** `Retry-After` y `Date` están expuestos (`Access-Control-Expose-Headers`, y solo esas dos): sin eso el
  navegador no se las entregaría a la web, que vive en otro origen. `Retry-After` le permite mostrar cuánto esperar tras
  un 429; `Date` le permite corregir el reloj del navegador con la hora del servidor.

## Datos personales en logs y Sentry

Se descartan por nombre de clave (`PII_CAMPOS`: `email`, `codigo`, `token`, `ip`, `name`, `phone`...) en cualquier nivel, y
se filtran emails, teléfonos, IPv4 de querystrings y credenciales dentro de textos. **Limitación conocida**: un nombre
de persona dentro de texto libre (un mensaje, un tag, un valor bajo una clave que no es de PII) no se puede detectar y
sale tal cual. Por eso el código del servicio nunca pasa datos de la persona a tags, contextos, mensajes ni logs: los
mensajes de log son literales, `extra` solo lleva claves de la lista permitida, y un test recorre el código para
fijarlo.

Los encabezados con la IP del visitante (`CF-Connecting-IP`, `True-Client-IP`, `Forwarded`, `X-Client-IP`, y los que
ya oculta el SDK) se quitan del evento de Sentry en `sentry_before_send`, sin distinguir mayúsculas. Una vez resuelto el
negocio, sus logs (la petición y `catalogo_truncado`) llevan `tenant_id` y nada más del negocio.

## Eventos de seguridad

El servicio deja constancia de los hechos de seguridad con la librería `turnos_observabilidad` (`eventos.py`): un log
JSON por hecho, con `evento`, `actor_id`, `tenant_id`, `recurso`, `resultado`, `request_id`, `huella_ip` y `motivo`, y
nunca el email, el teléfono ni la IP (el actor y la huella son seudónimos con la clave `WEB_CLAVE_HMAC`).

| Evento | Cuándo |
|---|---|
| `login_ok` / `login_fallido` | canje del código en `POST /negocios/{slug}/sesion` (el tope de intentos es un `login_fallido` con motivo `tope_de_intentos`) |
| `login_ok` (recurso `reautenticacion`) / `mfa_fallido` | `POST /negocios/{slug}/sesion/reautenticar` |
| `acceso_denegado` | 401 `sesion_invalida`, 403 `requiere_codigo_reciente` y 404 de un turno ajeno; el sondeo `GET /sesion` sin cookie no cuenta |
| `acceso_denegado` (recurso `origen`) | el 403 de `MiddlewareOrigenVerificado` (`cabecera_ausente`, `cabecera_repetida`, `cabecera_incorrecta`) y el de `MiddlewareOrigen` en una escritura (`origen_ausente`, `origen_ajeno`), uno por pedido; nunca lleva la cabecera secreta ni el `Origin` recibido |
| `borrado_datos` | `DELETE /negocios/{slug}/mis-datos`, hecho o fallido |
| `fallo_integracion` | Turnstile, email o base de datos que no responden |

Cada pedido tiene su `request_id` (un uuid que genera el servicio) y cada hecho emite un solo evento. Los eventos
`cambio_permisos`, `baja_staff`, `acceso_admin_negocio` y `ejecucion_job` no ocurren en este servicio.

## Límites de entrada

Ruta y query hasta 2048 bytes (414); cuerpo hasta `HTTP_MAX_BODY_BYTES` (413). Los `GET`, `HEAD` y `DELETE` no leen el cuerpo, así
que un cuerpo con `Transfer-Encoding` (sin `Content-Length`, que el límite de body no vería) se rechaza con 413. El
catálogo de un negocio se corta en 2000 combinaciones servicio-profesional y se registra el aviso `catalogo_truncado`.

## Tests

- Unitarios (`tests/test_*_unitario.py`): pool y conexión falsos que devuelven lo mismo que la base real.
- Integración (`tests/test_integracion*.py`, marca `integracion`): contra Postgres con el rol `web_reservas` real, con
  dos negocios para probar el aislamiento.
