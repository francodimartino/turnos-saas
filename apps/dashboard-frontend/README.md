# dashboard-frontend

SPA de Vite + React + TypeScript (sin SSR) del panel de cada negocio. Se despliega en Vercel (ARCHITECTURE.md §5.3).
Esta primera versión trae el esqueleto, el login, la verificación y el alta de MFA TOTP, la aceptación de invitación,
las rutas protegidas y el marco con navegación filtrada por permisos. Las pantallas de negocio se suman después.

## Comandos

```
npm ci            # instala con el lockfile (versiones fijas)
npm run dev       # servidor de desarrollo en http://localhost:5173
npm run lint      # eslint
npm run typecheck # tsc --noEmit
npm run build     # typecheck + build de producción en dist/
npm test          # vitest (componentes con Testing Library)
npm run api:generar   # regenera src/api/generado/contrato.ts desde contratos/dashboard-backend.openapi.json
npm run api:verificar # falla si ese archivo no coincide con el contrato
```

Requiere Node 22 (la versión que usan el CI y Vercel; se fija en `engines`). Las pruebas piden 22.22.2 o más (en la línea 24, 24.15 o más): es el mínimo de jsdom.

## Tipos de la API

Los tipos de `src/api/*` salen del contrato OpenAPI del backend (`contratos/dashboard-backend.openapi.json`, que
regenera `python scripts/contrato_openapi.py`), no se escriben a mano. `openapi-typescript` (versión exacta en
`devDependencies`) genera `src/api/generado/contrato.ts`, que se versiona y no se edita. Al cambiar una ruta o un
modelo del backend: regenerar el contrato y después `npm run api:generar`; el test `src/api/contrato.test.ts` (y por
lo tanto el CI) falla si el archivo quedó desactualizado. En el código se usan como `Esquemas["ServicioOut"]`
(`src/api/tipos.ts`); cualquier campo renombrado en el contrato rompe `npm run typecheck`. Las respuestas sin cuerpo
(204) usan `solicitarSinContenido`.

## Hoy

`/` (`src/paginas/hoy/`) es la pantalla de inicio: la fecha y la hora del servidor, el titular en dos líneas, la onda del
día (una barra por media hora, con el hueco destacado) y hasta tres tareas en el orden en que llegan: pedidos por
aprobar, hueco libre, turnos de hoy sin confirmar (solo los que todavía no empezaron) y cliente para recuperar. Todo sale de `GET /hoy`; los textos del titular no
se arman acá. Se ve con `view_bookings` (sin él no se pide nada).

- Aprobar y enviar requieren `approve_bookings`; sin él los talones solo informan.
- "Revisar" abre la hoja "Esperan tu OK", la misma de la Agenda (`src/compartido/turnos/`, lo que usan las dos áreas).
  Lo resuelto sale de la lista sin esperar la recarga, y si la red o el servidor fallan al actuar no se afirma que no se
  hizo: se avisa "No sabemos si se guardó." y "Ver cómo quedó" vuelve a pedir.
- "Avisarles", "Recordarles" y "Escribirle" abren una hoja con las personas y el mensaje de cada una, editable. El
  borrador se pide recién al abrir (`POST /mensajes/borradores/...`). La hoja lleva el texto del botón que la abrió y
  cuántas personas van ("{n} de {total} enviados"; quien no tiene teléfono no cuenta). "Abrir WhatsApp" abre el chat en
  otra pestaña, no anota nada y deja en su lugar "¿Lo enviaste?": solo "Sí, lo envié" registra el envío
  (`POST /mensajes/envios`, con `Idempotency-Key`) y "Todavía no" vuelve atrás sin registrar. Las marcas "Enviado" de
  Hoy las guarda el servidor; las de la oferta de un hueco en la Agenda duran lo que se esté en ese día. Con todas las
  personas enviadas, la tarea dice "Enviado" y lleva el sello HECHO.
- Se actualiza sola (`useResumen.ts`): un pedido por minuto por pestaña a la vista, muy por debajo de los topes de la
  API (300 por minuto por sesión y 900 por negocio), y otro al volver a mirarla o al recuperar la conexión (como mucho
  uno cada 10 segundos). Con la pestaña oculta o con una hoja abierta no pide nada. Cambia en silencio: no mueve el foco,
  las tareas conservan su orden y se compensa el desplazamiento. Un fallo suelto no se muestra; dos seguidos dejan fijo
  abajo "Sin conexión. Ves lo último que se cargó, de las …" con "Reintentar". Ante un 429 espera lo que indique
  `Retry-After`. Lo que pide sola va con `X-Pedido-Automatico` y el servidor no lo cuenta como uso de la sesión; montada con la pestaña oculta, espera a que se la mire.

## Hojas y títulos

- Las hojas se titulan con el texto del botón que las abrió (las preguntas, con la pregunta), se cierran con un solo
  botón ("Cerrar", o solo "Volver" con una confirmación abierta), no se cierran mientras guardan y miden como mucho el 88% del alto.
- Los títulos con datos cargados (nombres de personas, servicios o el negocio) achican la letra de a 2 px hasta 24 y
  recién después se cortan con guion (`compartido/ui/useTituloAjustado.ts`), al cargar y al cambiar el ancho.

## Turnos y cambios de horario

- `/turnos` (pestaña "Agenda"): el día en una grilla por profesional (uno por vez en celular) o la semana, el talón de
  cada turno (panel al costado desde 1200 px; hoja debajo de ese ancho), y el alta. Gestionar turnos (aprobar,
  rechazar, mover, cancelar, completar, crear) requiere `approve_bookings` y `view_bookings`; sin `approve_bookings` la
  pantalla es de solo lectura.
  La vista elegida (Día o Semana) se recuerda en el dispositivo.
- Los horarios de atención, los días cerrados y la ocupación salen de las reglas y los bloqueos de disponibilidad
  (`paginas/turnos/horarios.ts`). Si no se pueden leer, la agenda se muestra igual y lo avisa. Los turnos cancelados no
  se piden salvo que se elija ese estado en el filtro.
- Huecos libres (vista de día sin filtro de estado, `GET /agenda`): bloques "Hueco libre / Sin reservar" de los espacios
  que no terminaron, de 30 minutos o más (o más cortos si alguien los espera); con gente en lista de espera van en
  amarillo con "{n} en lista de espera". En el panel queda elegido el primero de esos; si no hay ninguno, nada. "Ofrecer este hueco" (con `approve_bookings`, si el servidor lo marca ofrecible) abre la hoja de mensajes; a
  quién escribirle lo decide el servidor. "Lista de espera avisada" se recuerda solo mientras se está en ese día: la API
  no lista los avisos enviados. Si `/agenda` falla, los turnos se ven igual y se puede reintentar.
- "Mandar recordatorio" en un turno confirmado que no empezó y sin pedido de cambio sin resolver usa la misma hoja de Hoy (`compartido/mensajes/`); con
  `recordatorio_enviado` dice "Recordatorio enviado".
- El estado `confirmed` se lee "Agendado". Si el cliente confirmó desde su enlace (`cliente_confirmo`), la grilla y la
  semana en columnas muestran "✓" antes del nombre y el talón "✓ Viene", con el recordatorio como botón secundario. La
  base borra esa marca cuando el turno cambia de horario.
- "Anular el enlace del cliente" (`AnularEnlace.tsx`) aparece en el talón de un turno futuro cuyo detalle trae
  `enlace_en_uso`, con `approve_bookings` y `view_bookings`; pregunta antes, no toca el turno y no le avisa a nadie. El
  detalle se vuelve a pedir al cerrar la hoja de mensajes, porque mandar uno puede haber creado un enlace.
- "Lista de espera (n)" (sin número si no hay nadie o no se pudo saber) abre una hoja con los pedidos de hoy en adelante (`GET /lista-espera`) y, con `approve_bookings`, la
  baja de cada uno (`DELETE`).
- Notas internas (`compartido/NotasInternas.tsx`), en el talón del turno y en la ficha del cliente: se editan con
  `manage_customers` y se guardan al salir del campo. La API no versiona las notas, así que antes de guardar se relee la
  ficha y, si otra persona las cambió, no se pisan y se pregunta (entre esa lectura y el guardado queda una ventana
  mínima).
- Las notas y los datos adicionales avisan que no se carguen datos de salud ni otros sensibles
  (`compartido/datosSensibles.ts`), igual que la sección donde se definen esos datos en `/local`.
- Cerrar la hoja, salir de la ficha o elegir otro turno guarda lo escrito y espera a que el guardado termine: si la
  nota cambió mientras tanto o no se pudo guardar, la vista no se cierra y se elige qué hacer. Cada pedido del guardado
  se da por sin respuesta a los 15 segundos. Si cambió la persona o el negocio, o venció la sesión, se
  descarta sin mandar nada (`api/personaActiva.ts`).
- Rechazar un turno por aprobar admite un motivo opcional (hasta 200 caracteres), que ve el cliente.
- Pedidos que esperan respuesta (`approve_bookings`): una franja en la agenda abre la hoja "Esperan tu OK", con los
  turnos nuevos y los cambios de horario (`GET /turnos?cambio_pendiente=true`, sin rango de fechas), cada grupo por
  vencimiento. La grilla marca el turno que pide cambio y, mientras el pedido está vigente, el horario pedido, aunque
  caiga otro día (esto se ve también sin el permiso de aprobar).
- Si al aprobar el horario pedido ya está ocupado, se dice "Ese horario ya no está libre." y queda solo rechazar. Ante un
  corte de red o un 5xx en una acción sobre un turno (aprobar, rechazar, mover, cancelar, completar, resolver un cambio)
  no se afirma que no se hizo: se dice "No sabemos si se guardó." y "Ver cómo quedó" vuelve a pedir los datos. Lo mismo al crear un turno,
  que además conserva lo escrito y reintenta con la misma `Idempotency-Key`. "No se guardó" no se usa para estos casos; un
  rechazo (4xx) muestra su motivo.
- Aprobar un cambio se aplica al tocar y rechazarlo pide confirmación (`POST /turnos/{id}/cambio/aprobar` y `/rechazar`).
  Un cambio vencido (venció, el horario propuesto ya pasó o el turno original ya empezó: la misma regla del servidor,
  `cambioVencido` en `fechas.ts`) solo admite rechazar.
- Un turno confirmado se puede mover y cancelar; desde su hora de inicio también marcar como completado, con
  confirmación porque no se puede deshacer.
- El estado "en vuelo" se comparte por turno (`compartido/turnos/enVuelo.tsx`): mientras una de sus acciones espera al
  servidor, todos los botones de ese turno quedan deshabilitados, en el talón y en la hoja de pedidos.
- Los 409 `cambio_no_pendiente`, `cambio_vencido` y `turno_vencido` vuelven a pedir los datos y dejan el mensaje arriba,
  porque el pedido puede desaparecer (un proceso revierte los vencidos); `horario_ocupado`, `operacion_concurrente`, 403,
  404 y 422 se muestran junto a los botones.
- Cada acción confirma lo que hizo ("Aprobado.", "Cambiado.", "Cancelado. El horario quedó libre.", etc.) y agrega "Le
  avisamos a {nombre}" solo si el servidor responde `programado`.
- Tras cualquier acción sobre un turno se muestra, si corresponde, qué pasó con Google Calendar y con el aviso al cliente
  (`aviso` de la respuesta). Con `programado` (se envía al instante) y `no_aplica` no hay texto. `pendiente_de_envio` dice
  que el aviso quedó en cola, sin envío inmediato (no afirma cuántos canales tiene el cliente ni cuándo se manda);
  `error`, `sin_integracion`, `cliente_anonimizado` y `sin_canal` tienen su propio texto. Los textos salen de
  `avisoDeResultado` (`compartido/turnos/errores.ts`) y `errores.test.ts` comprueba que cada estado siga existiendo en el backend.

- `/cancelar-por-email` (`approve_bookings` y `view_bookings`): cancelación en bloque de los turnos futuros de un cliente por su email, en
  tres pasos ("Paso n de 3"): buscar el email, ver cuántos turnos hay y confirmar con un motivo.
  - La cuenta sale de `POST /turnos/cancelar-por-email` sin `confirmar`; al confirmar se manda esa
    `cantidad_esperada`. Ante un 409 `cantidad_distinta` vuelve a contar y muestra la cantidad nueva.
  - Cancela como máximo `tope` turnos por pedido (50, los más próximos); si quedan, "Seguir con los que quedan" vuelve a
    contar y lleva al paso 3 con el mismo motivo. El cliente recibe un aviso por pedido, con los turnos de ese pedido.
  - El resultado dice cuántos se cancelaron y cuántos no porque cambiaron de estado mientras tanto, y si en alguno falló
    Google Calendar o el aviso. No lista los turnos: la respuesta solo trae su id.
  - Si al confirmar se corta la red o responde un 5xx, la pantalla dice que no se sabe si se cancelaron y manda a revisar
    la agenda: no afirma que no se canceló.

## Guardados con resultado desconocido

Ante un corte de red, un 5xx o `pedido_en_curso`, ningún guardado del panel dice que no se hizo ni ofrece repetirlo:
muestra "No sabemos si se guardó." con un solo botón, "Ver cómo quedó", que vuelve a pedir los datos
(`compartido/useSinSaber.tsx`). Bloqueos y horarios semanales conservan lo escrito y, ya releído, dicen si quedó
guardado. Servicios, profesionales, clientes, packs de la ficha e invitaciones cierran el formulario y muestran lo
que hay en el servidor. En "Mi cuenta", el email relee la sesión y la contraseña, que no tiene nada que releer, vuelve con los campos
vacíos. Aceptar la invitación a un negocio mira si ya aparece en la lista de negocios y, si está, entra.

Las pantallas sin sesión siguen la misma regla en lo que guarda algo: crear la cuenta desde la invitación, fijar la
contraseña nueva y activar la verificación en dos pasos. "Ver cómo quedó" lleva a comprobarlo (al ingreso, o adentro si
ya hay sesión). No la usan, porque no guardan datos y repetirlos no cambia nada de lo cargado: ingresar, verificar el
código, pedir el enlace de recuperación, elegir negocio, "Conectar" Google Calendar y preparar un mensaje.

## Clientes, equipo y Google Calendar

- `/clientes` (`view_bookings`): lista y ficha. Desde 900 px la ficha va al costado de la lista; más angosto es una
  pantalla aparte con "‹ Clientes". `?cliente=<id>` abre una ficha.
  - Lista: el buscador busca solo, 250 ms después de la última tecla (o con Enter). Cada fila muestra el teléfono y un
    dato de visitas, en este orden: "viene el …", "no vuelve hace … semanas", "vino el …", "todavía no vino"
    (`paginas/clientes/fechas.ts`). La API no informa el total: con exactamente 50 clientes igual aparece "Siguientes".
  - Ficha: contacto, canales, datos adicionales (`end_customer_extra_fields` de los ajustes del local), visitas, "viene
    cada" (con menos de tres visitas, "—"), última vez, packs de sesiones y próximo turno. Asignar un pack requiere
    `approve_bookings`. La lista general de packs está en `/packs`.
- `/packs` ("Más" → "Packs", `view_bookings`): la lista de los packs de todo el negocio (cliente, servicio, sesiones
  usadas y vencimiento; los agotados y los vencidos, al final). Es de consulta: se asignan en la ficha.
  - Alta y edición (`manage_customers`), asignar pack, unión y anonimización se abren en la hoja compartida
    (`compartido/ui/Hoja.tsx`): se cierran con Escape, con su botón o tocando el velo (no con un pedido en curso) y
    devuelven el foco a lo que las abrió. En alta, edición y asignar pack, salir con algo cambiado (también con Atrás,
    cerrando la pestaña o siguiendo "Ver el cliente existente") pregunta antes.
  - Unir con otra ficha (`manage_customers`): se busca la otra y se elige cuál queda (ninguna viene marcada). Antes
    de confirmar se ve con qué email se va a entrar a los turnos de las dos (`GET /clientes/{id}/unir`); sin ese dato,
    o si no se pueden unir, "Unir fichas" queda apagado. El email mostrado viaja con la confirmación: si cambió
    mientras tanto no se une, se avisa y se vuelven a pedir el email y las dos fichas. La otra ficha queda anonimizada.
  - Teléfono sin comprobar (`telefono_sin_comprobar`, lo escribió la persona en la web): se ve la etiqueta "Sin
    comprobar" y, con `manage_customers`, "Es su teléfono" (`ConfirmarTelefono.tsx`), que pregunta antes y manda el
    número que se vio. Si ese número ya está en otra ficha, avisa que nadie lo comprobó, muestra las dos y propone
    volver; unirlas se puede, pero nunca solo.
  - Anonimizar (`delete_customers`): irreversible; se confirma escribiendo ANONIMIZAR (y, según la cuenta, con la
    contraseña actual o un código TOTP). Después se vuelve a la lista.
  - Cargas: bloques a los 300 ms. Errores de lectura: "Algo se trabó." con "Reintentar". Sin conexión o con una falla del
    servidor, el alta, la edición y asignar pack dicen "No sabemos si se guardó." (ver abajo). Unir y
    anonimizar no se pueden deshacer: muestran "No sabemos si se guardó." y, con "Ver cómo quedó", vuelven a pedir la
    ficha y la lista.
  - Un error de campo marca el campo y le da el foco. Después de guardar, asignar un pack, unir o anonimizar, el foco
    queda en algo que no desaparece (buscador, nombre de la ficha o la confirmación).
- `/equipo` (`manage_staff`): la lista y, al tocar una persona, su ficha: desactivar (con confirmación) o reactivar (queda como
  invitación pendiente hasta que la persona acepte);
  invitar, editar permisos (un interruptor por permiso) y dar/quitar owner solo lo ve el owner.
  El catálogo de permisos con su descripción está en `src/paginas/staff/catalogoPermisos.ts`.
- Google Calendar, en la ficha de cada profesional (`/profesionales`). La vuelta de Google puede llegar a
  `/profesionales?google_calendar=<resultado>&profesional=<id>` (redirect del backend) o a `/calendar/callback`
  (`GOOGLE_OAUTH_REDIRECT_URI` apuntando al dashboard), que canjea `code`/`state` con `POST /calendar/callback` y vuelve
  a `/profesionales`; así las cookies pueden ser `SameSite=Strict`. Si la persona se fue de la pantalla antes de la
  respuesta, no se la mueve.
  Con una cuenta ya conectada, quien puede conectarla tiene además "Cambiar de cuenta": es la misma conexión, sin
  desconectar antes, así que si se cancela o falla queda la que estaba. Google deja elegir la cuenta.

## Baja de quien atiende

- **Desactivar una cuenta** (`paginas/staff/HojaDesactivar.tsx`) y **dar de baja o eliminar un perfil** (`paginas/catalogo/HojaBajaProfesional.tsx`) dicen cuántos turnos futuros hay antes de confirmar. La baja va siempre antes de pasar turnos y ningún turno se cancela solo.
- Con turnos futuros, "Eliminar profesional" no borra: deja el perfil inactivo. Sin turnos futuros pide el borrado y, si la API responde `en_uso`, lo deja inactivo y lo dice.
- `/profesionales/:id/turnos` (`paginas/traspaso/`) pasa los turnos a otra persona, de a uno o todos, en pedidos de 20 con su propia clave cada uno; lo que no se pudo queda en la lista. Ahí no se ofrece mover: sin nadie libre, se cancela (o se rechaza, si estaba por aprobar). Pide `view_bookings` y `approve_bookings`; quien no los tiene hace la baja sin ver la cantidad y lee "Si tenía turnos, los resuelve quien maneja la agenda.". Si una tanda queda sin respuesta se repite una vez con la misma clave; si tampoco responde, se dice que puede haber clientes sin avisar.
- Lo que queda sin resolver se ve en Profesionales, como primera tarea de Hoy (no cuenta para las tres) y en la Agenda, con borde de guiones. Esos turnos no ofrecen aprobar (tampoco en "Esperan tu OK"), mover ni recordatorio.

## Secciones con lista y formulario

Servicios, Profesionales y Equipo comparten el mismo modelo (`src/compartido/listas.css` sobre `ajustes.css`): la
lista con su botón de alta y filas que se tocan enteras y, en su lugar, el formulario con "‹ {sección}"
(`FormularioDeSeccion`).

- En Profesionales, lo que hace cada uno (una casilla por servicio y cómo se confirma) se guarda con el mismo "Guardar"
  que sus datos, con un pedido por servicio que cambió.
- Borrar, desactivar, conectar y desconectar se confirman en una hoja (`HojaDeConfirmacion`).
- Cargando, error de carga y sin permiso: `src/compartido/EstadosDeSeccion.tsx`.
- Foco (`useListaYFormulario`): al abrir va al título y al volver, a la fila o al botón que abrió; si ya no está, al
  título de la sección.

## Pantallas de ajustes

Datos del local, Apariencia, Avisos, Mi cuenta y Cancelar por email comparten el mismo modelo (`src/compartido/ajustes.css`): el enlace
"‹ Hoy" (`VolverAHoy`), título, campos en tarjetas y el botón a lo ancho.

- Foco (`useFocoEnError`): después de enviar va al primer campo con error y, si no hay, al mensaje de resultado.
- Cambios sin guardar (`AvisoDeCambios`): pregunta "Seguir editando" o "Salir igual" al seguir un enlace, al ir Atrás
  o Adelante, al cerrar sesión y al cambiar de negocio; al cerrar o recargar pregunta el navegador. Atrás se resuelve
  en `src/compartido/salidas.ts`, sin agregar entradas al historial (usa `history.state.idx`, que numera el
  enrutador). Una acción nueva que saque de la pantalla sin ser un enlace tiene que pasar por `pedirSalida`. La hoja de
  la pregunta (`HojaDePregunta`) también sirve para confirmar un borrado.
- Tests: `src/salidas.test.tsx` (cada salida) y `src/ajustesTactil.test.tsx` (44 px).

## Disponibilidad

`/disponibilidad` (`src/paginas/disponibilidad/`): la lectura es de cualquier staff; cambiar requiere `manage_schedule`.
Un selector "Horarios / Bloqueos" separa las dos partes. Usa el modelo de las pantallas de ajustes (`ajustes.css`).

- Horarios: se elige el profesional y la semana se ve con una fila por día. Cada franja es una regla semanal; un día
  puede tener varias y el panel no rechaza las que se superponen. Agregar, cambiar, quitar y prender o apagar un día
  solo cambian la pantalla: "Guardar horarios" manda un pedido por franja (altas, cambios y, al final, bajas). Si uno
  falla, se vuelve a leer lo guardado para que reintentar no repita lo que ya entró. Las franjas que acá no se tocaron
  quedan como estén en el servidor (otra persona pudo cambiarlas o quitarlas) y, si las dos tocaron la misma, se avisa
  antes de reintentar (`rebasar` en `franjas.ts`).
- Bloqueos (feriados y vacaciones): los que no terminaron, de todo el local o de un profesional, con alta, edición (el
  alcance no se cambia) y borrado con confirmación. Las fechas se muestran y se cargan en la zona del negocio.
  Si guardar o borrar falla sin respuesta clara (red, 5xx), se vuelve a leer la lista antes de decir que no se hizo.
- Ninguna de las dos avisa de turnos que queden fuera de un horario o dentro de un bloqueo; no se cancelan solos.

## Apariencia y avisos al negocio

- `/apariencia` (`manage_schedule`, oculta sin ese permiso): logo, color del negocio y plazo de cancelación, con vista previa ("Así se ve": fondo, frase y botón
  como los pinta la página de reservas; `temaDeReserva.ts` repite la cuenta de `temaNegocio` de la web).
  - Logo: `POST` y `DELETE /local/logo`. Una imagen de más de 2048 px de lado (hasta 4096) se achica en el navegador
    antes de enviarla (`achicarLogo.ts`), porque el backend no acepta más de 2048. El archivo se valida antes de enviarlo (PNG, JPG o WebP por tipo MIME **y**
    extensión, hasta 1 MB = 1 048 576 bytes, sin SVG); el backend vuelve a validar por los bytes. El cuerpo viaja como
    binario (`solicitar(..., { binario })`), no multipart. `GET /local/settings` y las respuestas de subir y quitar el
    logo traen `logo_url`, la URL pública del logo guardado (`null` si no hay logo o no se pudo armar): la vista previa
    la muestra al entrar, al recargar y tras subir, reemplazar o quitar. Un archivo elegido que todavía no se subió se
    previsualiza antes con un `blob:` local. Si la imagen no carga, o hay logo guardado pero sin URL, la vista previa
    avisa que hay un logo guardado en vez de mostrar una imagen rota. Guardar el color o el plazo no cambia el logo
    mostrado; `logo_ruta` sigue en los settings y es lo que indica que hay un logo guardado.
  - El color secundario no se muestra ni se envía: el que el negocio tenga guardado queda como está (la web de
    reservas ya no lo usa).
  - Color del negocio (`color_principal`, `#RRGGBB`, vacío = sin color propio) y plazo de cancelación (entero de 0 a 720 horas, vacío = 2 horas):
    `PATCH /local/apariencia`, que solo recibe lo que cambió (`null` borra la clave). Con un resultado desconocido se avisa "No sabemos si se guardó." y el formulario se vuelve a armar con lo guardado. `logo_ruta` no se edita por
    `PATCH /local/settings` (422 `logo_no_editable`).
  - Los mensajes de error se arman por código (`mensajes.ts`), nunca con el texto del backend.
- `/avisos` (`manage_staff`, oculta sin ese permiso): quién del equipo recibe los avisos del negocio y por qué canal
  (`GET` y `PUT /local/avisos`). Los cambios de varias personas viajan en un solo pedido (así se puede pasar el aviso de
  una persona a otra); "Volver al default" borra la configuración propia de esa persona. WhatsApp se muestra
  deshabilitado con su aclaración: el backend lo rechaza (`canal_no_disponible`). Cada opción es un interruptor de
  64 px con "Sí" o "No" escrito. Quien no ve y aprueba turnos (`puede_recibir` en falso) se muestra apagado, sin poder
  prenderlo, con la explicación.

## Datos del local y mi cuenta

- `/local` (`manage_schedule`; solo lectura sin ese permiso): datos de contacto y horarios. El campo de anticipación
  máxima de reserva (`booking_max_advance_days`: entero de 1 a 365 días, 90 por defecto) lo edita solo el owner, con
  `PATCH /local/settings`; el backend la devuelve siempre en `GET` y `PATCH`, y un valor inválido es 422
  `anticipacion_maxima_invalida`.
- `/cuenta` (cualquier persona con sesión): cambiar la propia contraseña (`POST /cuenta/contrasena`) y el email
  (`POST /cuenta/email`; el enlace de confirmación llega al email nuevo y abre `/cuenta/confirmar-email`, que llama a
  `POST /cuenta/email/confirmar`). Ambos piden reautenticación: el owner o una sesión `aal2` manda su contraseña actual
  y un código TOTP reciente (sin él, 403 `reautenticacion_requerida`: no se navega a `/mfa/verificar`, se abre el diálogo de
  `useReautenticar` (`src/auth/Reautenticacion.tsx`), que verifica el código con `POST /auth/mfa/verificar` y reintenta
  una sola vez; si se cancela, no se hace el cambio); el staff sin segundo factor confirma solo con su contraseña actual. Al cambiar la contraseña se cierran las
  demás sesiones.

## Regla central: el navegador nunca habla con Supabase

Todo (login, MFA, invitación, datos) va contra `dashboard-backend` (ARCHITECTURE.md §3.1.5), que hace de proxy de
Supabase Auth. En este paquete no hay SDK de Supabase ni claves de Supabase. Lo hace cumplir:

- una regla de ESLint (`no-restricted-imports` sobre `@supabase/*`), y
- `src/seguridad.test.ts`, que falla si aparece una dependencia o un import de Supabase, un uso de
  `localStorage`/`sessionStorage` o una variable `VITE_` que no sea una de las permitidas.

Las únicas variables de entorno son públicas (Vite las incrusta en el bundle; nunca van secretos):

| Variable | Uso |
|---|---|
| `VITE_API_URL` | URL del `dashboard-backend`. |
| `VITE_SENTRY_DSN` | DSN de Sentry (público por diseño). Vacío = Sentry apagado. |
| `VITE_TURNSTILE_SITE_KEY` | Site key pública de Cloudflare Turnstile. Vacía = sin widget (login, invitación y recuperación de contraseña no mandan `turnstile_token`). |

## Dónde vive el token de sesión (decisión)

**En ningún lugar al que llegue el JavaScript.** El backend entrega la sesión en cookies `HttpOnly`, `Secure`,
`SameSite=Strict` (`__Host-dash_acceso` y `__Host-dash_refresco`) y nunca en el cuerpo de una respuesta. El frontend solo hace
`fetch(..., { credentials: "include" })` (`src/api/cliente.ts`). Consecuencias:

- No se guarda nada de la sesión en `localStorage` ni en `sessionStorage`: un XSS no puede robar el token. Las cuatro
  únicas cosas que se guardan no son credenciales: el negocio de la pestaña (`sessionStorage`,
  `src/api/negocioActivo.ts`), la invitación que falta aceptar (`localStorage` con caducidad,
  `src/auth/invitacionPendiente.ts`), la marca al azar del aviso entre pestañas (`localStorage`,
  `src/api/avisoDeSesion.ts`; ARCHITECTURE.md, «Varias pestañas») y la vista de la agenda, Día o Semana (`localStorage`,
  `src/paginas/turnos/preferenciasLocales.ts`). Cerrar sesión borra las dos primeras; la vista es una preferencia del
  dispositivo, sin datos de la cuenta ni del negocio.
- Que la sesión venza limpia lo mismo que cerrar sesión (negocio, claves de idempotencia, MFA e invitación). La
  excepción es la invitación anotada sin haber ingresado: no se sabe de quién es y se conserva, para retomarla en el
  primer ingreso o después de recuperar la contraseña. La que ya pasó por una sesión queda marcada y se borra al vencer.
- Un pedido que salió antes de salir, de perder la sesión o de ingresar (`contarSesiones`, `src/api/cliente.ts`) no se
  renueva, no se reenvía ni se repite, y su respuesta se descarta. Ingresar y salir esperan al refresco en curso (también
  al que se pide al aceptar una invitación) y, mientras duran, ningún 401 lanza otro.
- Las cookies son del navegador: tras renovar, y antes de reenviar, se pregunta a `GET /auth/sesion` de quién es la
  sesión. Si es de otra persona (ingresó en otra pestaña), no se reenvía y la pestaña carga la sesión nueva sin nada de
  la anterior. Si no se puede averiguar (429, error del servidor, sin conexión o respuesta ilegible), la comprobación queda pendiente:
  no sale ningún pedido de la sesión hasta confirmarlo, y no se da la sesión por perdida.
  A una cuenta invitada que todavía no tiene negocio `/auth/sesion` la rechaza: de ella se pregunta a `GET /auth/cuenta`.
  Si la pestaña no sabe de quién es la sesión, tras renovar repite las lecturas pero no lo que escribe.
- Ingresar sin haber salido: si quien ingresa es otra persona, se olvida lo de la anterior (invitación, negocio, claves y
  factor); si es la misma, se conserva. Una invitación anotada que ya pasó por una sesión no viaja en el pedido de
  ingreso: se retoma recién después de leer la sesión nueva.
- El estado de "quién soy" (`user_id`, `tenant_id`, `is_owner`, `aal`, `permisos` y `factor_mfa_id`) se pide a
  `GET /auth/sesion` al cargar la app y se mantiene en memoria. Con `factor_mfa_id` se puede confirmar una acción
  crítica con el código TOTP también después de recargar. Si el access token venció, se renueva con `POST /auth/refrescar` y se reintenta una vez.
- El paso de MFA pendiente tras el login o al cambiar de negocio (enrolar o verificar y el `factor_id`) también vive
  solo en memoria: si se recarga la página en medio del flujo, se pierde. Se descarta además al salir de esas pantallas,
  al entrar a un negocio y al perderse la sesión; con sesión abierta, las dos pantallas tienen un enlace para volver.
- Frontend y backend tienen que ser del mismo sitio (por ejemplo `panel.ejemplo.com` y `api.ejemplo.com`), si no el
  navegador no envía la cookie `SameSite=Strict`. El backend también exige que `DASHBOARD_ORIGIN` sea exactamente el
  origen de esta app (CORS con credenciales y comprobación de `Origin` en los métodos que escriben).
- Un 401 sin posibilidad de renovar equivale a sesión cerrada: se vuelve a `/login`.
- Un 429 no es una sesión cerrada, venga de donde venga. El del refresco (`POST /auth/refrescar`) sale de `solicitar`
  como `ErrorApi` 429 con su `reintentarEnSeg`, para todas las peticiones que compartían la renovación y sin avisar que
  se perdió la sesión; solo un refresco fallido por otra causa la cierra. En un pedido común lo muestra la pantalla, que
  conserva lo escrito. Al cargar la sesión (`/auth/sesion`, o la lista de negocios sin uno elegido),
  `RutaProtegida`, `/elegir-negocio` y `/cuenta/confirmar-email` muestran `src/auth/DemasiadosPedidos.tsx`, con un botón
  "Reintentar" que espera lo que diga `Retry-After` (sin ese header queda habilitado enseguida).

## Flujo de autenticación y MFA (ARCHITECTURE.md §3.6)

`POST /auth/login` y `POST /auth/invitacion/aceptar` devuelven `siguiente_paso`:

- `listo`: se consulta `/auth/sesion` y se entra al panel.
- `verificar_mfa` (con `factor_id`): pantalla `/mfa/verificar`, pide el código de 6 dígitos.
- `enrolar_mfa` (owner sin factor): pantalla `/mfa/enrolar`, muestra el QR y la clave, y pide el primer código. Es la
  única pantalla a la que llega un owner con sesión `aal1`.

`RutaProtegida` manda a `/login` sin sesión y manda a MFA a un owner con `aal` distinto de `aal2`. Es experiencia de
usuario: la barrera real es el backend, que rechaza esas sesiones.

«Olvidé mi contraseña» (`/recuperar`, desde el login) pide el enlace; el email de recuperación debe apuntar a
`/recuperar/nueva#token_hash=...` (`supabase/templates/recovery.html`). Esa pantalla saca el token de la URL, fija la
contraseña (con el código de verificación si la cuenta tiene segundo factor) y manda a ingresar.

El mail de invitación debe apuntar a `/invitacion#token_hash=...` de esta app (el token va en el fragmento, que no llega
a los servidores; la pantalla también acepta `?token_hash=...`, la forma de los mails ya enviados).

Las invitaciones sin aceptar también se listan (`GET /auth/invitaciones`) en "Sin acceso", al elegir negocio y en Mi cuenta, y
cada una lleva a la misma pantalla: así se llega sin el enlace del email, por ejemplo cuando confirmar la cuenta no
aceptó ninguna por haber más de una.

Quien ya confirmó su cuenta recibe en cambio `/invitaciones/{tenant_user_id}`: la pantalla manda `tenant_user_id` en el login
si todavía no hay sesión, llama a `POST /auth/invitaciones/{id}/aceptar`, renueva el token y entra al negocio. Con sesión
abierta, "No soy yo" la cierra y vuelve a ingresar sin olvidar la invitación. Si ya la había aceptado, lo dice ("Ya sos parte
de este equipo") y entra con "Ir al panel".

### Pantallas para entrar

Ingreso, segundo factor, recuperación, contraseña nueva, elegir negocio, invitaciones y "Sin acceso" usan el mismo marco
(`src/compartido/Entrada.tsx` y `entrada.css`): logo, una tarjeta de hasta 440 px y sin menú. Cuando el título visible es
un saludo, `proposito` agrega un segundo encabezado solo para lectores de pantalla que dice para qué sirve. Un error de un
campo queda pegado a él y le da el foco; los demás van sobre el botón. Mientras se envía, el botón lo dice y queda
deshabilitado; al cargar se ven bloques recién a los 300 ms.

Sin red al cargar la sesión tampoco se va al ingreso: las mismas rutas muestran `src/auth/SinConexion.tsx`, con
"Reintentar".

## Varios negocios en una cuenta

Con más de uno se elige en cada ingreso (`/elegir-negocio`, que muestra el rol en cada uno) y el encabezado permite
cambiar sin cerrar sesión. El
negocio activo es por pestaña y viaja en `X-Negocio-Id` con cada pedido. Al cambiar se rehace el panel entero.

## Permisos y navegación

`src/layout/secciones.ts` es el registro de secciones del panel; cada una declara el `permission_key` (§2.4) que la
habilita. El owner ve todo; el resto, solo lo que tiene asignado. Ocultar una sección no protege nada: cada endpoint
del backend vuelve a chequear el permiso.

Los permisos salen del campo `permisos` de `GET /auth/sesion` (lista de `permission_key`).

## Sentry sin datos personales

`src/observabilidad/sentry.ts`: `dataCollection` con todo apagado (usuario, cookies, headers, cuerpos, query), sin trazas y un `beforeSend` (equivalente al `before_send`
de los backends) que elimina usuario, request (cookies, headers, cuerpo, URL), breadcrumbs y datos extra, y redacta
emails y teléfonos en los mensajes de error. Los datos de Sentry se guardan en EE.UU. (§6.1).

## Despliegue

`vercel.json` reescribe todas las rutas a `index.html` (SPA) y agrega cabeceras de seguridad (CSP, `nosniff`,
`X-Frame-Options`, `Referrer-Policy`). En Vercel: framework Vite, directorio raíz `apps/dashboard-frontend`,
variables `VITE_API_URL`, `VITE_SENTRY_DSN` y, opcional, `VITE_TURNSTILE_SITE_KEY`. La CSP es la misma política estricta de la web, sin `unsafe-inline` ni `unsafe-eval` (`src/seguridad.test.ts` fija el texto exacto): el propio origen, el backend (`https://api.agendemos.ar`) y la ingesta de Sentry (`https://*.ingest.us.sentry.io`) en `connect-src`, `https://challenges.cloudflare.com` solo en `script-src` y `frame-src`, y, en `img-src`, `blob:` (vista previa del logo antes de subirlo) y el host del proyecto de Supabase (`https://<proyecto>.supabase.co`, donde el bucket público `logos` sirve el logo guardado); si cambia el proyecto, hay que actualizar ese host en `vercel.json`.

**Sin patrones XSS ni navegación armada con datos** (ARCHITECTURE.md §3.8): las reglas de eslint (`no-restricted-syntax` y `no-restricted-globals`) y `src/seguridadXss.test.ts` (recorre las fuentes y prueba una lista de fragmentos de ataque; una vía nueva se agrega ahí) rechazan: `dangerouslySetInnerHTML`, `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval`, `new Function` y `javascript:`; un `href` JSX que no sea un literal ni un `mailto:` con una constante; el `to` de `<Link>`, `<NavLink>` y `<Navigate>` y el argumento de `navigate()` que no sean un literal o una plantilla que empiece con `/` (excepciones declaradas en `eslint.config.js`: `s.ruta`, `destinoMfa` y `rutaDe(...)`); un spread de props sobre `a`, `form`, `<Link>`, `<NavLink>` y `<Navigate>`; una propiedad `href` en un objeto (spread JSX, `createElement`); asignar `.href` o `location` (también con `['href']` o `['location']`); `setAttribute`; `open`, `location.assign` y `location.replace`; y `open`, `location`, `self`, `top` y `parent` como globales. La única excepción es `src/compartido/navegacion.ts`, el único módulo que navega hacia afuera: `irAUrlExterna` lanza un error si la URL no es `https` y recién entonces llama a `location.assign`, y `abrirWhatsapp` abre en otra pestaña (`noopener,noreferrer`) un destino fijo, `https://wa.me/`, al que solo le agrega los dígitos del teléfono y el texto codificado (`src/compartido/navegacion.test.ts`). Límites: no se detecta una plantilla `/${x}` cuyo `x` empiece con `/` (los `x` son ids y slugs del propio sitio) ni el acceso al objeto global por un alias que no sea `window`, `self`, `globalThis`, `top`, `parent` o `document`.
