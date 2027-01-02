# Probar la app completa en tu computadora

Esta guía levanta **todo el producto en tu máquina** (base de datos, los cuatro servicios, dos pantallas web, los
procesos automáticos y un "Telegram de mentira") con **un solo comando**, para probarlo antes de publicarlo. No toca
producción, no usa cuentas reales y todo lo que se crea es de prueba: se puede borrar y empezar de cero cuando quieras.

## Qué necesitás

1. **Windows con Docker Desktop abierto** (el ícono de la ballena en la barra, sin errores). Es lo que corre todo.
2. **Node.js** instalado (trae el comando `npx`, que se usa para la base de datos local).
3. **Python 3.10 o más nuevo** (solo para lanzar el comando; los servicios corren adentro de Docker y no usan el
   Python de tu máquina).
4. Unos **5 GB libres** y buena conexión la **primera vez** (baja imágenes y paquetes: tarda varios minutos). Las
   siguientes veces arranca en un par de minutos.

Los puertos que usa son propios de este proyecto, así que **no molesta a otros proyectos Supabase** que tengas
corriendo: 55420 a 55424 (base de datos y Supabase), 8110 a 8113 (servicios), 8120 (simulador de Telegram) y 5173 y 5174
(pantallas web). Si alguno está ocupado, el comando avisa con un error. De la web pública de reservas se levanta solo la API (el 8113); su pantalla, si la corrés a mano, usa el 5175 (`WEB_ORIGIN` del web-backend), para no chocar con esas dos. Desde esta computadora no se puede pedir el código por email de la web: no hay proveedor de correo local (y no sale ningún pedido hacia el de producción).

## Levantar todo

Desde la carpeta del proyecto, en una terminal:

```
python scripts/local.py up
```

Al terminar imprime las direcciones y los usuarios. Es **idempotente**: si ya estaba levantado, lo deja igual, y los datos
de demo no se duplican. Todo lo generado (contraseñas de prueba de la base, claves) queda en `.env.local`, un archivo que
**no se sube al repositorio**.

### Direcciones

| Qué | Dirección |
|---|---|
| Dashboard del negocio (dueña y equipo) | http://localhost:5173 |
| Panel de administración (Franco) | http://localhost:5174 |
| Simulador de Telegram | http://localhost:8120 |
| Correos que manda el sistema (invitaciones) | http://localhost:55424 |
| Base de datos (Supabase Studio) | http://localhost:55423 |

### Usuarios de demo (solo existen en tu máquina)

Todos entran con la misma contraseña de demo: se genera al azar la primera vez, **la imprime `up` al final** y queda guardada en
`.env.local` (variable `DEMO_PASSWORD`). Solo vale en tu máquina.

| Quién | Email | Qué puede hacer |
|---|---|---|
| Franco, administrador de la plataforma | `franco@turnos.test` | Panel de administración (5174) |
| Dueña del negocio "Estética Demo" | `duena@turnos.test` | Todo en el dashboard (5173) |
| Recepción, equipo con permisos limitados | `recepcion@turnos.test` | Dashboard (5173): solo ver turnos y aprobarlos |

El negocio de prueba **Estética Demo** trae: 3 servicios (Corte de pelo, Coloración y Manicura; la **Coloración** requiere
aprobación del local), 2 profesionales (Lucía y Mariano), horarios de lunes a sábado, un bloqueo de agenda (mañana de
14 a 16, Lucía) y 3 clientes (Ana, Bruno y Carolina). Su bot de Telegram ya está conectado al simulador.

### Verificación en dos pasos (MFA): la primera vez

Franco y la dueña **tienen que activar la verificación en dos pasos** (así lo exige el producto). La primera vez que
entran, la pantalla muestra un código QR:

1. Instalá en el celular una app de códigos (Google Authenticator, Microsoft Authenticator, Authy, 1Password…).
2. En la app, "agregar cuenta" y escaneá el QR de la pantalla.
3. Escribí en la pantalla el código de 6 dígitos que muestra la app. Listo: desde entonces, cada ingreso pide el código.

Si perdés la app: `python scripts/local.py reset` (borra todo y arranca de cero), o en Studio
(http://localhost:55423) > Authentication > Users > la cuenta > borrar el factor. El reloj de la computadora tiene que
estar en hora, si no los códigos no coinciden. La recepción (equipo) no usa MFA.

## Recorrido paso a paso: qué probar

### 1. Panel de administración: crear un negocio
1. Entrá a http://localhost:5174 con Franco y activá la verificación en dos pasos.
2. En **Negocios**, tocá **Dar de alta**: poné nombre, un identificador corto (ej. `peluqueria-sol`), el email de la dueña (ej.
   `sol@turnos.test`) y su nombre.
3. El sistema "envía" la invitación: mirala en http://localhost:55424 (es un buzón de prueba, no sale ningún correo). El
   link abre el dashboard para elegir contraseña. Si preferís saltearlo: `python scripts/local.py clave sol@turnos.test`
   le deja la contraseña de demo.
4. En la ficha del negocio, tarjeta **Bot de Telegram**, completá **Token del bot** (uno de prueba con el formato de
   BotFather: números, dos puntos y letras, ej. `123456:prueba`) y, si querés, **Secreto del webhook** (letras, números,
   `_` o `-`; vacío, el panel genera uno aleatorio). Al guardar, el panel muestra **una sola vez** el identificador del
   webhook (`webhook_key`) y el secreto del webhook usado: copialos, no se pueden volver a ver.
5. En el simulador (http://localhost:8120) tocá **+ Bot** y cargá el nombre, **el mismo token**, la clave del webhook y
   **el mismo secreto** que mostró el panel: desde ahí podés "chatear" con el bot de ese negocio.

### 2. Dashboard del negocio
Entrá a http://localhost:5173 con `duena@turnos.test` (y activá MFA). El menú tiene tres pestañas, **Hoy**, **Agenda** y
**Clientes**, y un botón **Más** con el resto: **Servicios**, **Profesionales**, **Disponibilidad**, **Equipo**, **Datos
del local**, **Apariencia**, **Avisos**, **Cancelar por email**, **Mi cuenta** y **Cerrar sesión**. Cada cuenta ve solo
lo que sus permisos habilitan. Probá:
- **Más > Servicios**, **Profesionales** y **Disponibilidad** (catálogo y horarios): crear, editar, desactivar; agregar un
  bloqueo.
- **Más > Datos del local**: dirección, horarios y contacto (es lo que el bot responde en "Datos del local").
- **Clientes**: ver la lista (los 3 de demo más los que lleguen por el bot), editarlos.
- **Más > Equipo**: ver a la recepción con sus permisos; invitar a alguien nuevo (su invitación aparece en
  http://localhost:55424; también sirve `python scripts/local.py clave <email>`).
- **Agenda**: después de reservar por el bot (siguiente punto), acá aparece el turno. La Coloración queda
  **pendiente**: tocá **Revisar** en el aviso de que hay pedidos esperando tu OK y probá **Aprobar** y **Rechazar**.
- Entrá en otra ventana privada con `recepcion@turnos.test`: solo ve lo permitido.

### 3. Bot de Telegram (simulador)
Abrí http://localhost:8120. Arriba elegís el **negocio** y el **cliente ficticio**; abajo escribís o tocás botones. Probá:
1. Escribí `hola`. El bot pide el teléfono: tocá **Compartir mi contacto**, después escribí tu nombre.
2. `reservar` (o el botón "Reservar turno"): elegí servicio, profesional y horario, y confirmá. Con la **Coloración**
   el turno queda pendiente de aprobación; con Corte o Manicura se confirma solo.
3. `mis turnos`: lista tus próximos turnos. Mirá el turno en el dashboard (Agenda). Si lo aprobás ahí, el cliente recibe el
   aviso en el simulador.
4. `servicios` (servicios y precios), `datos del local` y `hablar con el negocio`.
5. `mis datos`: muestra qué datos guardó el sistema sobre vos.
6. `borrar mis datos`: pide confirmación y anonimiza tu perfil (y cancela tus turnos pendientes). Probá después escribir `hola`:
   ofrece reactivar o empezar de cero. En el dashboard, ese cliente ya no muestra tus datos.
7. **+ Cliente** crea otro cliente ficticio (otro "celular") y **+ Bot** registra el bot de otro negocio.

### 4. Procesos automáticos (jobs)
- **Vencimiento de turnos pendientes**: corre solo cada 2 minutos. Un turno pendiente que no se aprueba antes de su horario
  se cancela y su aviso al cliente queda encolado en el outbox. Para verlo sin esperar: reservá una Coloración por el
  simulador y corré `python scripts/local.py vencer` (adelanta el vencimiento); en menos de 2 minutos el turno aparece
  cancelado en el dashboard. El job no envía el aviso: lo envía el servicio enviador, que este entorno local no levanta,
  así que el simulador no muestra el mensaje y la fila queda `pending` en `notification_outbox`.
- **Purga de negocios dados de baja**: en producción corre una vez por día. Acá se corre a pedido con
  `python scripts/local.py purga` (si no hay negocios dados de baja, termina sin hacer nada). Para probarla de verdad:
  en el panel de administración, **dar de baja** un negocio y volver a correrla.

## Apagar, ver el estado y empezar de cero

| Comando | Qué hace |
|---|---|
| `python scripts/local.py down` | Apaga todo. **Los datos se conservan**: el próximo `up` sigue donde quedó. |
| `python scripts/local.py status` | Muestra qué está corriendo. |
| `python scripts/local.py logs bot` | Últimas líneas del registro de un servicio (`bot`, `dashboard-backend`, `admin-backend`, `web-backend`, `job-vencimiento`, `telegram-sim`…). |
| `python scripts/local.py reset` | Apaga, **borra todos los datos locales** (base, usuarios, conversaciones del simulador) y vuelve a levantar de cero con los datos de demo. |

Dejá `down` cuando termines: los contenedores consumen memoria.

## Prueba de carga

Recorre el sistema con varios negocios a la vez y comprueba que, con varios pedidos simultáneos por el mismo horario,
nunca haya dos turnos en él. Con el entorno levantado (`up`), desde la carpeta del proyecto:

```
pip install -r requirements-dev.lock      # la primera vez, con Python 3.12: la prueba corre en tu máquina
pip install --no-deps -e .
python scripts/prueba_carga.py
```

Dura cerca de un minuto. Opciones: `--negocios` (1 a 50, defecto 10), `--duracion` (10 a 600 segundos) y
`--contiendas` (horarios disputados por negocio, 1 a 8). Solo corre contra `localhost` o `127.0.0.1`: cualquier otro
destino se rechaza antes de enviar nada.

**Qué hace.** Crea negocios nuevos de prueba (`carga-…`) y, a la vez: en la web, ve el negocio y sus horarios y
reserva; en el panel, ingresa y ve la agenda. Cada horario disputado recibe a la vez 8 reservas web de personas
distintas y, en los primeros 10 negocios, 2 turnos cargados desde el panel. Un horario disputado cuenta como
comprobado solo si un pedido lo tomó y al menos otro recibió "horario ocupado"; si alguno queda sin comprobar, la
corrida no cumple. `python scripts/local.py reset` borra lo que deja.

Cada cliente simulado de la web llega con su propia IP en `X-Forwarded-For`, que solo el web-backend local toma en
cuenta (`local/docker-compose.yml`). Con una sola IP, el candado por (negocio, IP) atendería las reservas de a una.
Los límites del producto no cambian.

**Qué no hace.** No prueba el captcha ni el código por email (no hay correo local): las sesiones de la web se preparan
directamente en la base local. Tampoco recorre las pantallas (le pide a las APIs), ni el bot ni el enviador.

**Cómo leerlo.** Informa pedidos por segundo, latencia p50/p95/p99, errores por tipo y dobles reservas. Las
respuestas 429 se cuentan aparte: son los topes propios y no son un fallo. Termina con 0 si cumple, 1 si no cumple y 2 si no pudo correr.

| Umbral | Valor | Por qué |
|---|---|---|
| Dobles reservas | 0 | Es la garantía del producto |
| Horarios disputados comprobados | todos | Sin un turno tomado y un rechazo por ocupado no hubo competencia |
| Cada recorrido | al menos un éxito | Un recorrido que solo dio errores o 429 quedó sin probar |
| Errores (sin contar 429) | 1 % como máximo | Margen para un corte suelto |
| Pedidos atendidos por segundo (sin 429 ni errores) | 5 o más | Por encima del pico esperado con 10 a 50 negocios |
| Lecturas (negocio, horarios, agenda) | p95 1,5 s, p99 3 s | Más de eso se nota al usar la pantalla |
| Reservas | p95 3 s, p99 6 s | Incluye la fila por el mismo horario |
| Ingreso al panel | p95 5 s, p99 8 s | Verificar la contraseña es lento a propósito |

Los tiempos son de una PC de desarrollo con todo en Docker: sirven para detectar problemas, no para estimar los de
producción. El panel admite 20 ingresos por IP cada 15 minutos y cada corrida usa 10: si la tercera seguida falla en
"panel: ingresar", esperá 15 minutos o reiniciá ese servicio (`python scripts/local.py down` y `up`).

## Usar un bot real de Telegram (opcional)

Con el simulador alcanza para probar. Si querés chatear desde tu celular con un bot de verdad, Telegram tiene que poder
llamar a tu computadora, y para eso hace falta un **túnel** (un servicio que publica `localhost` en internet).

1. En Telegram, hablá con **@BotFather** > `/newbot` y guardá el **token** (es un secreto: no lo pegues en chats ni
   archivos del repositorio).
2. Instalá un túnel, por ejemplo `cloudflared` (`cloudflared tunnel --url http://localhost:8110`), que te da una dirección
   `https://….trycloudflare.com`. Dejalo corriendo.
3. En `.env.local` dejá **vacía** la línea `TELEGRAM_API_BASE_URL=` (así el bot habla con el Telegram real, no con el
   simulador) y corré `python scripts/local.py up`. `up` respeta ese valor mientras no hagas `reset`.
4. En el panel de administración, ficha del negocio > **Bot de Telegram**: cargá el token real y, si querés, un secreto del webhook
   inventado (letras, números, `_` o `-`; vacío se genera uno). Anotá la `webhook_key` y el secreto que muestra el panel.
5. Le avisás a Telegram dónde está tu bot (en una terminal, escribiendo el token y el secret cuando los pida, para que no
   queden en el historial):
   ```
   read -rs BOT_TOKEN; read -rs WEBHOOK_SECRET
   curl -sS "https://api.telegram.org/bot${BOT_TOKEN}/setWebhook" \
     --data-urlencode "url=https://<tu-túnel>/api/bot/telegram/<webhook_key>" \
     --data-urlencode "secret_token=${WEBHOOK_SECRET}"
   ```
6. Escribile a tu bot desde el celular. Cuando termines, volvé a poner `TELEGRAM_API_BASE_URL=http://telegram-sim:8120` y
   corré `up` de nuevo (o `reset`).

## Si algo no anda

- **"Docker no está corriendo"**: abrí Docker Desktop y esperá a que diga "Engine running".
- **El `up` falla a la mitad**: volvé a correrlo (es seguro repetirlo). Si sigue, `python scripts/local.py logs` y mirá
  el último error; en último caso `reset`.
- **La pantalla no carga la primera vez**: los dos frontends instalan sus paquetes al arrancar; el `up` espera hasta 10
  minutos. Después carga al instante.
- **"No puedo entrar"**: revisá el email y la contraseña (son las de la tabla) y que el código de MFA sea el vigente.
- **El simulador dice "El bot respondió 401"**: el secret cargado en el simulador no es el de la integración del
  negocio; volvé a registrarlo con **+ Bot**.

## Cómo está armado (para quien quiera mirar)

- `scripts/local.py`: el comando (`up`, `down`, `reset`…). Levanta Supabase local con su CLI (configuración propia en
  `.local/`, generada a partir de `supabase/config.toml` con otros puertos), genera `.env.local` y orquesta
  `local/docker-compose.yml`.
- `local/docker-compose.yml`: servicios de la app. Python 3.12 y Node corren en contenedores con el código del repo montado;
  los servicios reciben solo las variables que necesitan.
- `scripts/local_demo.py`: crea la cuenta de Franco, corre `scripts/setup_proyecto.py` (roles, clave HMAC, primer
  administrador) y carga el negocio de demo **usando las mismas APIs que usan las pantallas**.
- `tools/telegram_sim/`: el simulador. Hace de Bot API (el bot lo usa por la variable `TELEGRAM_API_BASE_URL`, que en
  producción no existe y vale la dirección oficial) y manda los mensajes al webhook real del bot con el secret correcto.
- La base local no tiene TLS y los servicios se niegan a arrancar sin él. Por eso `scripts/local.py` escribe en `.env.local` `PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO=1` y `local/docker-compose.yml` la reenvía a cada servicio que se conecta a la base. Es una excepción solo de desarrollo: nunca se carga en Render, donde hace fallar el arranque.
- Los backends exigen en producción la cabecera secreta que agrega Cloudflare (`ORIGEN_CABECERA_NOMBRE` y `ORIGEN_CABECERA_SECRETO`). Local no pasa por Cloudflare: `scripts/local.py` escribe `ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO=1` en `.env.local` y `local/docker-compose.yml` la reenvía al bot, al dashboard-backend y al admin-backend. Es solo de desarrollo y con `RENDER` o `CALENDAR_OAUTH_ENTORNO=produccion` hace fallar el arranque.
- Las cookies de sesión usan `SameSite=Strict`; en `localhost` todo es el mismo sitio entre puertos, así que funciona igual
  que en producción. Solo en local se desactiva `Secure` (porque es `http`).
