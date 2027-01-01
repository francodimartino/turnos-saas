# web-frontend

SPA de Vite + React + TypeScript (sin SSR) de la web pública de reservas (`agendemos.ar`, ARCHITECTURE.md §2.12). Está
prevista para Vercel (§5.3); todavía no se desplegó.

Rutas:

- `/`: landing comercial para negocios: la propuesta, el botón "Sumar mi negocio" (abre un correo a la casilla de contacto, que también va escrita debajo), tres pasos con forma de talón y la política de privacidad. No llama a la API, así que no tiene estados de carga ni de error.
- `/privacidad`: la política de privacidad (datos, finalidades, proveedores, plazos y derechos de la Ley 25.326). La
  versión es la constante `VERSION_POLITICA` de `src/politica.ts`, y los plazos y proveedores que menciona salen de
  `PLAZOS` y `PROVEEDORES` en el mismo archivo; se cambian ahí cuando cambie el texto o el servicio (un test de pytest
  compara los plazos con los del web-backend).
- `/<slug>`: la página de un negocio. Consulta `GET /negocios/{slug}` y muestra "cargando" (con el lugar del
  encabezado y las opciones reservado, para que nada salte), "esta página no está disponible" (el backend responde 404) o
  un error con el botón "Reintentar" (sin conexión, 5xx o una respuesta que no es JSON). Un nombre reservado
  (`/precios`, `/contacto`...) o con formato inválido nunca se trata como negocio, no se consulta y muestra "no encontramos
  esta página". Un slug anterior lleva al vigente y la barra de direcciones queda con el vigente (ver "Cliente de API").
  Con el negocio cargado muestra el logo (si tiene y carga), el nombre, la dirección, el enlace "Mis turnos" y la reserva
  (ver "Reserva en una página").
- `/<slug>/mis-turnos`: los turnos de la persona en ese negocio (ver "Mis turnos"). Mismas reglas de slug que `/<slug>`.
- `/<slug>/mis-datos`: ver, cambiar y borrar los datos propios (ver "Mis datos"). Mismas reglas de slug.
- `/<slug>/turno#<token>`: un turno desde su enlace privado, sin sesión (ver "Turno desde el enlace"). Mismas reglas de slug.
- `/<slug>/hueco#<token>`: tomar el horario que ofrece un aviso de hueco (ver "Hueco desde el aviso"). Mismas reglas de slug.

## Página del negocio

- **Colores**: la web usa solo el color principal del negocio, validado como `#RRGGBB`; uno inválido o ausente cae al de la
  marca. En la reserva y en la página del enlace, `temaNegocio` (`src/paginas/negocio/reserva/talon/temaNegocio.ts`) decide con él el fondo de la
  página y los colores de texto, botón y acento, siempre con 4,5:1 como mínimo, y suma un contorno cuando el color es casi
  blanco (`src/paginas/negocio/paginaDeNegocio.tsx`). "Mis turnos" y "Mis datos" van sobre el papel con los colores de la
  marca; el del negocio solo llega como `--negocio-acento` (`src/compartido/negocio/colores.ts`). Se aplican solo como
  variables CSS, nunca como texto de estilo.
- **Logo**: solo una URL `https`; la CSP (`vercel.json`) permite en `img-src` únicamente el host exacto del proyecto de
  Supabase Storage (`https://<proyecto>.supabase.co`); si cambia el proyecto hay que actualizarlo ahí y en
  `src/seguridad.test.ts`.
- **Horarios**: se piden 31 días contando hoy (`DIAS_CONSULTADOS`, el máximo de un pedido del backend) y se muestran en la zona horaria del
  negocio, nunca la del navegador. "Cualquiera" pide los horarios de cada profesional del servicio (hasta 3 pedidos a la vez)
  y junta los que coinciden, guardando quién tiene cada uno; si algún pedido falla se muestran los demás con un aviso. Al
  pasar la medianoche del negocio se vuelve a consultar con el día nuevo. Al cambiar servicio o profesional se descarta lo
  elegido después y los pedidos en vuelo.
- **Ver más fechas**: la respuesta de horarios trae `limite_alcanzado` (la ventana llega al último día reservable del
  negocio, hoy más su anticipación máxima) y `ultima_fecha`. Mientras alguna fuente diga `limite_alcanzado: false` el
  selector ofrece "Ver más fechas", que pide la ventana siguiente (31 días más) y suma lo que trae a lo ya cargado; si esa
  ventana falla, se conserva lo cargado y se avisa. Al llegar al límite, el botón se reemplaza por un aviso con los días de
  anticipación del negocio y su último día para reservar (sale de `ultima_fecha`, no de una constante del frontend). Vale
  igual al reservar y al mover un turno.
- **`src/compartido/horarios/`**: el selector de día y hora (`SelectorDeHorarios`), el formato de fechas en la zona del
  negocio, los mensajes de error de horarios y `useHorarios`, que recibe una o más fuentes de horarios (cada profesional del
  servicio al reservar; el turno al moverlo) y las consulta de a 3. El selector no conoce el endpoint: recibe el estado de la
  consulta. Lo usan la página del negocio y "mis turnos".
- **Elección y nueva consulta**: al volver a pedir los horarios (Reintentar, cambio de día a medianoche) el horario elegido se
  revalida contra la respuesta nueva: si sigue libre se conserva con sus profesionales actuales; si no, se limpia con un aviso.
  Los datos de la elección nunca van a la URL ni a ningún almacenamiento.

## Reserva en una página

`src/paginas/negocio/Reserva.tsx` arma el turno como una frase ("Quiero un corte con ... el ... a las ...") sobre su talón.
Cada palabra abre una hoja con las opciones; arranca con el primer servicio, "cualquiera" si hay más de un profesional y el
primer horario libre, y "Ver todos los horarios" abre el selector completo. Los pasos siguientes (datos y código) van en la
misma dirección: el número de paso viaja en el historial, así Atrás vuelve uno sin perder lo escrito. El talón se sella
("AGENDADO" o "EN ESPERA") solo con la respuesta del servidor.

El talón de un turno, el sello y la hoja son las piezas de la reserva (`src/paginas/negocio/reserva/talon/`: `Talon`, `Sello`, `Hoja`). Los pasos de la landing usan el talón del sistema de diseño (`src/compartido/ui/Talon.tsx`).

## Reserva con código por email

`src/paginas/negocio/reserva/` (`FlujoDeReserva.tsx`) lleva el horario elegido hasta la reserva:

1. **Sesión.** `GET /negocios/{slug}/sesion` (`consultarSesion` en `src/api/sesion.ts`): un 401 es "no hay sesión". Con sesión
   se saltea el código y solo se confirma; si la ficha no tiene nombre, teléfono o la aceptación de la política (422
   `datos_requeridos` o `consentimiento_requerido`) se pide ese formulario, sin email.
   Para que en un dispositivo compartido se sepa con quién se reserva, la pantalla muestra sus datos
   (`GET /mis-datos`, que el servidor entrega solo si el código se verificó hace poco) o, si no, el `email_enmascarado` de la
   sesión tal cual; si viene `null` dice "Ya ingresaste en este dispositivo". "No soy {nombre}" o "No soy yo" llama a `POST /sesion/cerrar`
   (`cerrarSesion`), descarta lo escrito y el intento con su `Idempotency-Key` y vuelve al ingreso (datos, código); si el cierre falla, avisa
   en la misma pantalla y deja reintentar o confirmar. Nada de esto usa `sessionStorage` ni `localStorage`.
2. **Datos y consentimiento** (sin sesión): nombre, WhatsApp, email y la casilla de la política (sin marcar, con enlace a
   `/privacidad` en otra pestaña para no perder lo escrito; se manda `VERSION_POLITICA`). El teléfono se normaliza a E.164
   argentino con las mismas reglas del servidor (`src/compartido/telefono.ts`, contrastado caso por caso con `normalizar_e164`) y el email
   se recorta y pasa a minúsculas antes de enviar; los errores se muestran antes de pedir nada.
3. **Turnstile** (`src/compartido/acceso/WidgetTurnstile.tsx`, copia del que usan el dashboard y el admin: no hay paquete
   compartido entre apps) y
   `POST /codigos`. El token es de un solo uso: si el pedido falla, el desafío se reinicia, y reenviar el código pide una
   verificación nueva.
4. **Código** de 6 dígitos (se envía al escribir el sexto; "Reenviar código" aparece a los 30 segundos; `inputmode="numeric"`, `autocomplete="one-time-code"`; acepta "123 456") y `POST /sesion`. El
   servidor rechaza con el mismo 401 cualquier código: la pantalla dice "venció" si ya pasó la vigencia que informó y
   el 429 `demasiados_intentos` deja el código por gastado ("probaste muchas veces", con la espera que informe el servidor). Siempre se puede
   pedir un código nuevo y lo escrito se conserva.
5. **Reserva** (`POST /reservas`). Con "Cualquiera" va con `profesional_id` nulo y el servidor lo asigna; el talón final
   muestra a quien devolvió. Si el horario ya pasó, se avisa sin pedirle nada al servidor. Un horario ocupado abre una hoja
   (`HojaDeOcupado`) con las `alternativas` del 409: con "cualquiera", o si `de_otros_profesionales` es verdadero, cada una
   dice con quién es, y tocarla reserva con esa persona. Uno fuera de rango lleva de vuelta a elegir, con lo escrito intacto.
   El resultado distingue "confirmado" de "pendiente de aprobación".
6. **Reintento seguro.** Cada intento lleva una clave UUID (`crypto.randomUUID`, con respaldo de `getRandomValues`) en la
   cabecera `Idempotency-Key` (`reserva/intento.ts`). Si la respuesta se pierde (corte de red, tiempo agotado, un 5xx o algo
   que no se entiende; un 503 con código propio es un rechazo declarado), la pantalla dice que no se sabe si quedó guardado y
   solo ofrece "Ver cómo quedó" (ver "No se sabe si se guardó"). Si después la persona vuelve a pedir el mismo turno, va la
   misma clave y el mismo cuerpo: si ya se había creado, el servidor devuelve ese turno (`Idempotent-Replayed`). La clave cambia
   solo si cambia el pedido (servicio, horario, profesional, nombre, teléfono o aceptación), si la reserva termina o si el
   servidor dice que ya no sirve. La
   clave vive solo en memoria, en la pantalla de la reserva, y sobrevive a volver a la frase: elegir el mismo horario tras un corte
   conserva la clave. Errores: 409 `reintentar_reserva` y `reserva_no_completada` se reintentan con la misma clave;
   409 `reserva_ya_no_vigente` (el turno de esa clave se canceló, venció o ya pasó), 409 `clave_reutilizada` y 422
   `clave_idempotencia_invalida` explican qué pasó y ofrecen "Reservar de nuevo" con una clave nueva.
   Lo que quedó sin respuesta se recuerda en memoria aunque se salga a "Mis turnos", y se olvida al cerrar la sesión, al
   ingresar con otro email o al recargar la página.

Cada botón se deshabilita mientras su pedido está en vuelo y un segundo toque no manda otro. Lo escrito vive solo en la
memoria de la pantalla: nada va a `localStorage`, `sessionStorage`, la URL ni Sentry, y el código del frontend nunca lee la
cookie de sesión (`HttpOnly`).

## Si la sesión vence

Lo escrito es de quien había ingresado (`reserva/useLoEscrito.ts`). Al vencer la sesión sale de la pantalla y la reserva pide solo el email: con el mismo, tras confirmar el código vuelven los datos y la clave del intento (un reintento no duplica el turno); con otro, o si no se puede saber de quién era, se borra todo. La lista de espera descarta además los pedidos, el resultado y las respuestas que lleguen tarde.

## Lista de espera

Con los horarios ya consultados, debajo de la frase está "¿No te sirve ninguno? Anotate en la lista de espera", que abre una
hoja (`src/paginas/negocio/reserva/espera/`) con el servicio y el profesional de la frase ("cualquiera" va sin profesional),
la franja (mañana, tarde o cualquiera) y el día (de hoy en adelante y, cuando ya se conoce, hasta el último día reservable).
El título dice "No queda nada ese día." mientras el día sea el que tenía al abrirse la hoja y se sepa que no tiene ningún
horario libre; con cualquier otro día dice "Lista de espera".

- **Acceso.** El mismo de la reserva: sesión (`useSesionDelNegocio`), datos y aceptación de la política con Turnstile
  (`DatosConVerificacion`) y código por email (`CodigoDeReserva`). Con sesión se anota sin código y "No soy {nombre}" la cierra.
- **Alta.** `POST /negocios/{slug}/lista-espera` (`src/api/espera.ts`). El mismo pedido repetido devuelve el que ya está, así
  que ante la red caída o un 5xx la pantalla no dice que falló: avisa que no pudo confirmarlo y ofrece "Reintentar".
- **Pedidos activos.** Con sesión, la hoja los lista (`GET`) y permite "Dar de baja" cada uno (`DELETE`); sin sesión, "Ver o
  dar de baja mis pedidos" ingresa por código sin salir de la hoja. Cada consulta cancela la anterior.
- **Sin aviso automático.** La aplicación no avisa sola cuando se libera un lugar, y los textos no lo prometen: dicen que el
  local puede escribir y que el turno no se reserva solo.

Mientras hay un pedido en vuelo la hoja no se cierra (botón, Escape ni velo) y ningún botón manda otro.

## Denunciar un negocio

Al pie de `/<slug>` hay un formulario "Reportar este negocio" (`src/paginas/negocio/reporte/`, llamada en
`src/api/reportes.ts`). No pide sesión ni datos de quien denuncia.

- **Motivo** (obligatorio, uno de la lista): `suplantacion`, `contenido_inapropiado`, `fraude`, `spam` u `otro`.
- **Detalle**: texto de hasta 500 caracteres (contados en caracteres, ya sin espacios en los bordes), sin `<` ni `>` ni
  caracteres de control. Es opcional salvo con `otro`, que pide al menos 10 caracteres. La validación local (`validacion.ts`) corre antes
  de enviar y no gasta el token de verificación.
- **Turnstile**: con la clave configurada el envío queda bloqueado hasta resolver el desafío y el token viaja como
  `turnstile_token`; tras un envío rechazado el desafío se reinicia y pide un token nuevo.
- **Envío**: `POST /negocios/{slug}/reportes`. El servidor responde 202 igual exista o no el negocio y la denuncia llega
  por email a la casilla de reportes de la plataforma (`REPORTES_EMAIL_DESTINO`); no se guarda.
- **Errores** (`mensajes.ts`): 400 o `turnstile_invalido` pide repetir la verificación; 429 (`demasiados_pedidos`) y
  503 (`turnstile_no_disponible`, `envio_no_disponible`) muestran el tiempo de espera de `Retry-After` si vino; 422 pide
  revisar motivo y detalle; la red caída y el tiempo agotado tienen su aviso.

## No se sabe si se guardó

`src/compartido/NoSabemos.tsx` es la pantalla común para un pedido sin respuesta: "No sabemos si tu turno (o tu cambio, o tu
baja) quedó guardado.", con un solo botón, "Ver cómo quedó", que no repite nada: muestra el estado real (relee lo que
corresponda o lleva a "Mis turnos", donde se ingresa si la sesión venció). Si todavía no hay conexión dice "Seguimos sin
conexión. Probá de nuevo en un rato." y el botón queda. La usan la reserva, el hueco, el enlace de un turno, "Mis turnos",
la baja de la lista de espera y "Mis datos" (editar y borrar). Cuando la relectura automática prueba que el pedido se hizo,
se muestra el resultado y no esta pantalla. Anotarse en la lista de espera conserva su "Reintentar" (no se anota dos veces).

## Mis turnos

`src/paginas/misTurnos/` (`PanelDeMisTurnos.tsx`) trabaja con la sesión del negocio (cookie `HttpOnly`):

- **Lista.** `GET /negocios/{slug}/mis-turnos`: un 401 es "hay que ingresar", no un error. Cada turno por venir es un talón
  con día y hora en la zona del negocio, servicio, profesional, código y estado ("Agendado" o "En espera"), y "Ver talón",
  que abre una hoja (`HojaDeTurno.tsx`) con "Cambiar" y "Cancelar". Si tiene un cambio de horario esperando al negocio, se
  ven el horario vigente y el propuesto (con hasta cuándo vence) y no se ofrece cambiar hasta que responda. Debajo,
  "No se hicieron" lista lo que devuelve `cancelados` (cancelados, rechazados y vencidos, hasta 7 días después del horario), con
  el motivo del negocio si lo dio y sin acciones. "Salir" llama a `POST /sesion/cerrar`.
- **Ingreso.** Sin sesión o con la sesión vencida: email, Turnstile y código, con los mismos pasos que la reserva
  (`src/compartido/acceso/`: `useAccesoPorCodigo`, `PasoCodigo`, `Casilleros`, `CampoEmail`, `WidgetTurnstile`). El código
  se envía al escribir el sexto número.
- **Cancelar.** La hoja pregunta "¿Cancelar tu turno?" ("Sí, cancelar" o "Volver").
- **Cambiar.** Los horarios salen de `GET .../reservas/{id}/huecos` (servicio y profesional son los del turno y el propio
  turno no cuenta como ocupado); el selector es el mismo de la página del negocio, con el mismo "Ver más fechas" hasta el
  límite de anticipación (esta ruta también responde `limite_alcanzado` y `ultima_fecha`). Si el negocio aprueba el cambio
  (`pendiente_de_aprobacion`), el aviso dice que el horario original se mantiene hasta que responda.
- **Errores.** `fuera_de_plazo` dice "Fuera de plazo: contactá al negocio" con las horas del plazo; `demasiados_cambios`,
  que se comunique con el negocio; `turno_no_modificable`, `cambio_ya_pendiente` y `no_encontrado` actualizan la lista;
  `horario_ocupado`, `horario_pasado`, `horario_sin_cambios` y `anticipacion_insuficiente` limpian el horario elegido y
  vuelven a pedir los horarios.
- **Respuesta incierta** (red caída, tiempo agotado o 5xx al cancelar o cambiar): no se dice que falló. Se relee la lista; si
  no prueba que se hizo, queda la pantalla de "No se sabe si se guardó".
- **Cambio de persona.** Cuando la sesión vence (401), al "Salir" y al volver a ingresar, la pantalla se monta desde cero:
  no queda lista, hoja, aviso, error ni pedido en vuelo de antes. La hoja que estaba abierta al vencer la sesión se reabre
  solo si la lista de quien entra trae ese mismo turno; nada se confirma solo.
- Un solo pedido a la vez: mientras hay uno en vuelo ningún botón actúa y la hoja no se cierra.

**Cambio de quien atiende** (`compartido/QuienAtiende.tsx`, en "Mis turnos" y en el enlace): con `atendia_antes` se dice quién atendía y quién ahora; con `profesional_atiende: false`, "Cambiar" no pide horarios y manda a escribir al local.

## Turno desde el enlace

`/<slug>/turno#<token>` (`src/paginas/TurnoDelEnlace.tsx` y `src/paginas/negocio/enlace/`) muestra un solo turno sin sesión,
con las rutas `POST /negocios/{slug}/enlace-turno` y sus `confirmar`, `cancelar`, `horarios` y `mover` (`src/api/enlace.ts`).

- **El token** llega en el fragmento, que el navegador no manda al servidor, y viaja siempre en el cuerpo del `POST`. Al
  abrir se saca de la dirección (se reemplaza la entrada del historial) y queda en el estado de esa entrada, no en
  `localStorage`, `sessionStorage` ni cookies: **recargar o volver atrás sigue funcionando** en esa pestaña, y copiar la
  dirección o abrir `/<slug>/turno` sin el fragmento muestra "Este enlace no funciona.". La dirección con el fragmento puede
  haber quedado en el historial general del navegador antes del reemplazo. Sentry no recibe la dirección ni el estado
  (`limpiarEvento`), y `vercel.json` manda `Referrer-Policy: no-referrer`.
- **Acciones.** "Confirmo" (también con el turno por aprobar o fuera de plazo), "Cambiar" (solo día y hora; no se ofrece con
  un cambio ya pedido) y "Cancelar" (con pregunta previa). Fuera de plazo queda "Confirmo" y el contacto del negocio como
  texto: es un campo libre y no se arma un enlace con él.
- **Respuestas.** 404 `enlace_no_disponible` (incluye turnos cancelados, rechazados o ya empezados): "Este enlace no
  funciona.", con el camino a "Mis turnos". 409 `turno_no_modificable` saca las acciones; `horario_ocupado` ofrece las
  alternativas; `fuera_de_plazo`, `demasiados_cambios` y 429 `demasiados_intentos` se explican. Al cancelar, el código del
  comprobante sale de la respuesta, porque el enlace deja de servir.
- **Respuesta incierta** (al confirmar, cancelar o cambiar): como en "Mis turnos". Si al releer el enlace ya no sirve
  (cancelar lo revoca), tampoco se sabe: queda la misma pantalla y "Ver cómo quedó" lleva a "Mis turnos". "Este enlace no
  funciona." es solo para el que ya no servía antes del pedido.
- Esta pantalla solo atiende enlaces ya emitidos: la web no emite ninguno.

## Hueco desde el aviso

`/<slug>/hueco#<token>` (`src/paginas/HuecoDelEnlace.tsx` y `src/paginas/negocio/enlace/PanelDelHueco.tsx`) muestra el horario
que ofrece un aviso de lista de espera (`POST /negocios/{slug}/aviso-hueco`: servicio, profesional y horario) y lo toma con
`POST .../aviso-hueco/confirmar`. El token se maneja igual que en el enlace de un turno (`RutaDeEnlace`).

- **Ingreso.** Tomarlo exige la sesión del email con el que la persona se anotó: sin sesión se pide el código (los mismos
  pasos de la reserva) y con el código se toma. Con sesión, se confirma con un botón. Si el servidor pide datos o la
  política, aparece el formulario de la reserva.
- **Lo toma quien confirma primero.** Con 409 `horario_ocupado` se dice que ya no está libre y se ofrece elegir otro.
- **Enlace que no sirve** (404 `hueco_no_disponible`): vencido, usado, revocado e inválido responden igual, así que se
  explica con un solo texto.
- **Otro email** (403): se puede ingresar con otro. **Sesión vencida** (401): se pide un código nuevo.
- **Cambio de persona.** Cuando la sesión vence o se cierra, la pantalla se vuelve a montar desde cero (`key`), como Mis
  turnos y Mis datos: queda solo el horario ofrecido.
- **Sin respuesta o 5xx al confirmar.** La ruta no tiene `Idempotency-Key`: se busca el turno en `mis-turnos`; si no figura
  (o la sesión venció), queda la pantalla de "No se sabe si se guardó", sin volver a confirmar.

## Mis datos

`src/paginas/misDatos/` (`PanelDeMisDatos.tsx`) muestra lo que el negocio guarda de la persona y deja cambiarlo o borrarlo:

- **Datos.** `GET /negocios/{slug}/mis-datos`: nombre, WhatsApp y email en un formulario, los canales de contacto (con si
  están verificados) y la política de privacidad aceptada (versión y fecha en la hora del negocio).
- **Código reciente.** Ver, cambiar o borrar exige, además de la sesión, un código verificado hace menos de 10 minutos. Si
  el servidor responde 403 `requiere_codigo_reciente`, no es un error: la pantalla pide el email, el Turnstile y un código
  nuevo y lo canjea con `POST /sesion/reautenticar` (`reautenticar` en `src/api/sesion.ts`); después vuelve a pedir los
  datos. Sin sesión (401 `sesion_invalida`) hace el ingreso completo
  (`POST /sesion`). Los dos usan `src/compartido/acceso/AccesoConCodigo.tsx`, el mismo de "Mis turnos".
- **Cambio de persona.** Cuando la sesión vence y en cada ingreso, el contenido se monta desde cero: datos, formulario,
  errores, mensajes, paso del código y pedidos en vuelo. Lo escrito sin guardar vuelve (sin mandarse solo) únicamente si
  entra quien tiene el mismo email que la ficha en la que se escribió; si no se puede saber, se borra.
- **Editar** (`EditarDatos.tsx`). `PATCH /negocios/{slug}/mis-datos` lleva solo lo que cambió (nombre y teléfono, este
  normalizado). El email se cambia aparte: `POST .../mis-datos/email/codigos` (con Turnstile) manda un código a la dirección
  nueva y `POST .../mis-datos/email` lo confirma. Ante una respuesta incierta se releen los datos y, si no prueban que se
  guardó, queda la pantalla de "No se sabe si se guardó".
- **Borrar.** "Borrar mis datos" abre una hoja que dice qué se borra (nombre, teléfono, email, política y canales), que se
  cierran todas las sesiones, que se cancelan los turnos pendientes de aprobación que todavía no empezaron y que los
  confirmados quedan en la agenda sin los datos. Recién con "Sí, borrar mis datos" llama a
  `DELETE /negocios/{slug}/mis-datos` (un solo pedido aunque se toque dos veces) y vuelve a `/<slug>`, que avisa que se
  borraron los datos y se cerró la sesión. Si el código venció justo antes (403) se verifica de nuevo y el borrado no se
  confirma solo. Un 503 `borrado_no_disponible` asegura que los datos siguen como estaban; con la red caída, el tiempo
  agotado u otro 5xx queda la pantalla de "No se sabe si se guardó".
- **Privacidad.** Los datos viven solo en el estado de la pantalla: nada va a `localStorage`, `sessionStorage`, cookies de
  JavaScript, la URL ni Sentry. El aviso de borrado viaja en el estado de la navegación (solo "se borraron") y se limpia al
  mostrarse.

## Cliente de API

`src/api/` es la única puerta al `web-backend`:

- `generado/contrato.ts`: tipos generados de `contratos/web-backend.openapi.json` (`npm run api:generar`; no se edita a
  mano). `npm run api:verificar` falla si no coinciden con el contrato y `src/api/contrato.test.ts` también. Orden al
  cambiar una ruta del backend: `python scripts/contrato_openapi.py` y después `npm run api:generar` acá.
- `cliente.ts`: `solicitar<T>` y `solicitarSinContenido`, con tiempo máximo (15 s), `credentials: "include"`, cabeceras extra opcionales (`cabeceras`, por ejemplo `Idempotency-Key`) y sin
  `Authorization`: la sesión es una cookie `HttpOnly` por negocio que el JavaScript nunca lee. Los errores del backend
  (`{detail: {codigo, mensaje}}`) salen como `ErrorApi` (`estado`, `codigo`, `campos`, `horasPlazo`, `slugVigente` y
  `reintentarEnSeg`, de `Retry-After`); la red caída, el tiempo agotado y una respuesta que no es JSON, como `ErrorRed`.
- `negocios.ts`: `verNegocio(slug)` y `verHuecos(slug, consulta)`. `sesion.ts`: `consultarSesion`, `pedirCodigo`, `iniciarSesion`,
  `reautenticar` y `cerrarSesion`. `datos.ts`: `verMisDatos`, `editarMisDatos`, `pedirCodigoDeEmail`, `cambiarEmail` y `borrarMisDatos`. `enlace.ts`: las cinco llamadas del enlace privado y las dos del aviso de hueco (`verHueco`, `tomarHueco`). `reservas.ts`: `reservar` (con la clave de idempotencia). `reportes.ts`: `denunciarNegocio`. `turnos.ts`: `verMisTurnos`, `cancelarTurno`, `moverTurno` y `verHuecosDeTurno`. Con un slug anterior el backend responde 301 y `fetch` lo sigue solo hasta el
  vigente (el 301 lleva CORS), así que `Negocio.slug` es siempre el vigente y la pantalla reemplaza la dirección.
- `entorno.ts`: valida `VITE_API_URL`.
- `relojDelServidor.ts`: la diferencia entre la hora del servidor (cabecera `Date` de cualquier respuesta, `cliente.ts` la
  registra) y la del navegador, solo en memoria. `ahoraDelServidor()` es la hora que usan "hoy" en los horarios y el chequeo
  de horario vencido. Con el reloj del navegador desfasado, el primer pedido puede salir con `fecha_fuera_de_rango`: su
  respuesta trae la fecha del servidor y `useHorarios` reconsulta solo con el rango correcto; si el error persiste, se
  muestra con "Reintentar". Una cabecera ausente o inválida se ignora. El backend expone `Date` (junto con `Retry-After`)
  en `Access-Control-Expose-Headers`, así que el navegador la lee en los pedidos entre orígenes; `test_app_unitario.py`
  del web-backend lo fija y `useHorarios.fecha-servidor.test.ts` prueba el reintento con la fecha del servidor.

## Comandos

```
npm ci            # instala con el lockfile (versiones fijas)
npm run dev       # servidor de desarrollo en http://localhost:5175
npm run lint      # eslint
npm run typecheck # tsc --noEmit
npm run build     # typecheck + build de producción en dist/
npm run api:generar   # regenera los tipos desde el contrato del backend
npm run api:verificar # falla si los tipos no coinciden con el contrato
npm test          # vitest (componentes con Testing Library)
```

Requiere Node 22 (la versión que usan el CI y Vercel; se fija en `engines`). Las pruebas piden 22.22.2 o más (en la línea 24, 24.15 o más): es el mínimo de jsdom.

## Reglas

- **Nombres reservados de slug**: `src/slugs/reservados.ts`. Es la misma lista que `slug_reservado()` en la base y
  `SLUGS_RESERVADOS` de `platform_admin`; `tests/test_listas_sincronizadas.py` las compara.
- **Sentry sin datos personales** (`src/observabilidad/sentry.ts`): `CAMPOS_PII` incluye los campos de `PII_CAMPOS` de
  Python más `codigo` y `token`; el mismo test lo compara.
- **Nada de datos de personas en el navegador**: ni `localStorage` ni `sessionStorage` (lo impide eslint y
  `src/seguridad.test.ts`). La sesión va en una cookie `HttpOnly` del backend.
- **Estructura**: `src/paginas/` (una por pantalla) y `src/compartido/` (lo usado por 2 o más páginas: el selector de horarios, el formato del teléfono,
  el acceso por código, `ConsultaDeNegocio` y el encabezado con los colores del negocio).
- **CSP** (`vercel.json`): el propio origen, el backend de la web (`https://reservas-api.agendemos.ar`), el host de Supabase Storage para el logo, Turnstile
  (`https://challenges.cloudflare.com` solo en `script-src` y `frame-src`) y el envío de errores a Sentry; sin `unsafe-inline` ni `unsafe-eval`. `src/seguridad.test.ts` fija la política exacta.
- **Sin patrones XSS ni navegación armada con datos** (ARCHITECTURE.md §3.8): las reglas de eslint (`no-restricted-syntax` y `no-restricted-globals`) y `src/seguridadXss.test.ts` (recorre las fuentes y prueba una lista de fragmentos de ataque; una vía nueva se agrega ahí) rechazan: `dangerouslySetInnerHTML`, `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval`, `new Function` y `javascript:`; un `href` JSX que no sea un literal ni un `mailto:` con una constante; el `to` de `<Link>`, `<NavLink>` y `<Navigate>` y el argumento de `navigate()` que no sean un literal o una plantilla que empiece con `/` (excepciones declaradas en `eslint.config.js`: `s.ruta`, `destinoMfa` y `rutaDe(...)`); un spread de props sobre `a`, `form`, `<Link>`, `<NavLink>` y `<Navigate>`; una propiedad `href` en un objeto (spread JSX, `createElement`); asignar `.href` o `location` (también con `['href']` o `['location']`); `setAttribute`; `open`, `location.assign` y `location.replace`; y `open`, `location`, `self`, `top` y `parent` como globales. Este frontend no tiene un módulo de navegación externa: ningún archivo usa `open` ni `location`, salvo leer `window.location` o llamar a `reload()`. Límites: no se detecta una plantilla `/${x}` cuyo `x` empiece con `/` (los `x` son ids y slugs del propio sitio) ni el acceso al objeto global por un alias que no sea `window`, `self`, `globalThis`, `top`, `parent` o `document`.

## Variables de entorno

Públicas (Vite las incrusta al compilar):

- `VITE_API_URL`: origen del `web-backend` (`https://reservas-api.agendemos.ar`; en local, `http://localhost:8000`).
  Solo el origen, `https` (`http` solo hacia localhost). Si es inválida falla `vite build` y `vite`; si falta, falla el
  build de Vercel y la página al abrirse. Copiá `.env.example` a `.env.local` para desarrollar.
- `VITE_SENTRY_DSN`: vacío = Sentry apagado.
- `VITE_TURNSTILE_SITE_KEY`: site key pública del widget de Turnstile que se muestra al pedir el código por email. Va en par con
  `TURNSTILE_SECRET_KEY` del `web-backend`. **El build de producción (`vite build`, modo `production`) la exige**: si falta, está
  vacía o tiene espacios en el medio, falla con "Falta VITE_TURNSTILE_SITE_KEY…" (los espacios en los bordes se recortan). El
  desarrollo (`npm run dev`) y los tests no la exigen: vacía = no se carga el widget ni se manda token (solo para desarrollo
  local: con la secret en el backend, nadie podría pedir códigos). La regla está en `vite.config.ts` y
  `validarClaveTurnstile` (`src/api/entorno.ts`), con tests en `src/api/configuracionBuild.test.ts`.
  - **Vercel**: es un requisito del entorno de producción (Settings > Environment Variables, entorno Production): la site
    key real del widget de Cloudflare. El build de Vercel (`VERCEL=1`) rechaza además las claves de prueba de Cloudflare.
  - **CI y verificación local** (`python scripts/verificar.py build`): compilan con la clave de prueba pública de Cloudflare
    `1x00000000000000000000AA` (siempre pasa; no es un secreto). Para compilar a mano: `VITE_TURNSTILE_SITE_KEY=1x00000000000000000000AA npm run build`.
    Nunca se versiona una clave real.
