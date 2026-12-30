# Agendemos: complemento de la guía "Cada turno es un talón"

30 dic 2026. Completa la guía del 29 dic. **Si los dos documentos chocan, manda este** (lista al final de cada punto y en el anexo).

Las imágenes de `img/` son maquetas con datos de ejemplo, no capturas de la app. `-390` es celular y `-1366` computadora. No fijar nombres, precios ni horarios en el código.

## 0. Reglas comunes

Tokens: los de la guía, sin colores nuevos. Fuentes: las tres de la guía, servidas desde el propio sitio.

| Pieza | Medida |
| --- | --- |
| Botón primario | píldora, alto 48, 16/700, fondo tinta, texto blanco |
| Botón secundario (nuevo) | igual, sin fondo, borde 2 px tinta, texto tinta |
| Botón principal de una pantalla | amarillo, alto 64, 19/700 |
| Campo | alto 48, radio 12, borde 1,5 px tinta-suave, texto 16; etiqueta 14/700 arriba, a 6 px |
| Campo con error | borde 3 px tinta + mensaje sobre durazno, `role="alert"` |
| Tarjeta / lista | blanco, radio 20, padding 20 |
| Fila de lista | alto mínimo 64, padding 10 × 18, línea 1 px `--linea`; toda la fila es el botón |
| Hoja (celular) | desde abajo, radio 24 arriba, borde superior 2 px tinta, velo tinta al 55 %, alto máximo 88vh |
| Hoja (≥768) | ventana centrada de 480 px |
| Márgenes | 16 en celular; contenido centrado de 1100 máx. en computadora |
| Formularios (≥768) | ancho máximo 560 |

Toda hoja se cierra con Escape, con "Cerrar" o "Volver" y tocando el velo; el foco vuelve a lo que la abrió.

---

## 1. La base (fotos 1 a 8)

**Respeta la guía:** fondo papel, logo, fuentes, pestañas píldora, contenido centrado a 1100 px y hoja "Más".

**Corregir:**

1. **Encabezado derecho:** reemplazar "Panel del negocio / Belgrano 1234" por el selector de negocio: píldora blanca, borde 1 px línea, alto 44, "{negocio} ▾", una sola línea con puntos suspensivos (máx. 200 px en celular). La dirección en 11 px queda por debajo del mínimo de 13.
2. **Hoy:** sacar "Sesión iniciada como dueño…". Es texto de sistema.
3. **Agenda:** el contenido arranca unos 24 px más adentro que el logo. Alinear todo al mismo margen.
4. **Agenda:** el bloque de pendientes usa un granate que no está en los tokens. Usar el diseño del punto 4.
5. **Clientes en celular:** los botones "Ver {nombre}" se parten en tres líneas. Sacar la tabla: filas tocables, con `aria-label="Ver {nombre}"`.
6. **Clientes:** ocultar "Anteriores / Siguientes" si hay una sola página. Teléfono con formato "+54 9 11 5550-0101".
7. **Menú Más:** agregar título oculto para lectores ("Más") y botón de cierre accesible. En computadora es un desplegable de 260 px bajo la pestaña (`28-menu-mas-compu`).
8. **Reserva (fotos 7 y 8):** los enlaces del pie toman el color del negocio. Con amarillo no se leen: aplicar el punto 3. El logo grande de agendemos no va en la página del cliente; queda "con agendemos✳" al pie.

**A revisar (no es de diseño):** en la foto 3, "Cambios de horario pendientes" lista turnos "Confirmado" sin decir qué cambio está pendiente. Quien lo implemente tiene que explicar qué es esa lista antes de tocarla. Si son turnos que quedaron fuera de horario, va como aviso igual al de "por aprobar": "{n} turnos quedaron fuera de horario · Revisar", con Mover y Cancelar en la hoja.

---

## 2. Reserva: datos y código

Tres pasos en la misma página, sin cambiar de dirección. El botón Atrás del teléfono vuelve un paso sin perder lo escrito.

| Paso | Qué se ve | Botón | Imagen |
| --- | --- | --- | --- |
| 1. Frase | frase + talón completo | Dale, reservar | `06`, `07` |
| 2. Datos | talón chico + formulario | Mandame el código | `08` |
| 3. Código | talón chico + 6 casilleros | Confirmar turno | `09` a `11` |
| Final | talón con código K7M4 y sello | Cambiar algo | `12` |

**Talón chico:** sin ranura ni código de barras; hora a 48 px, fecha a 22 px.

**Paso 2.** Título "¿A nombre de quién?". Campos: Nombre (`autocomplete="name"`), WhatsApp (`type="tel"`), Email (`type="email"`), con la ayuda "Ahí te llega el código para confirmar." Casilla **sin marcar**: "Acepto la política de privacidad." (el enlace abre la política sin perder los datos). El botón está siempre activo; si falta algo, se marca el campo y se le da el foco:

- "Decinos tu nombre."
- "Revisá el número de WhatsApp."
- "Revisá el email."
- "Para seguir, aceptá la política de privacidad."

**Paso 3.** Título "Revisá tu email". Texto: "Mandamos 6 números a **{email}**. El horario queda tuyo cuando confirmás." Es un solo `input` con `inputmode="numeric"` y `autocomplete="one-time-code"`, dibujado como 6 casilleros de 64 px de alto; admite pegar. Al completar el sexto número se envía solo.

| Caso | Texto | Qué pasa |
| --- | --- | --- |
| Incorrecto | Ese código no es. Revisalo y probá de nuevo. | Quedan los números, seleccionados |
| Vencido | El código venció. Pedí uno nuevo. | Casilleros vacíos; el botón pasa a "Mandame otro código" |
| Demasiados intentos | Probaste muchas veces. Pedí un código nuevo. | Igual que vencido |
| Reenvío | Reenviar en {s} s → Reenviar código | 30 s entre envíos; al enviar: "Listo, va otro." |
| Email mal escrito | Cambiar email | Vuelve al paso 2 con todo cargado |
| Falla el envío | No pudimos mandar el código. Probá de nuevo. | Se queda en el paso 2 |
| Horario tomado | Uy, ese horario se acaba de ocupar. Probá con estos: | Hoja `21`; al elegir, confirma sin pedir otro código |

Vigencia (10 min), intentos (5) y espera (30 s) son valores propuestos: **si el backend ya tiene los suyos, mandan los del backend.** El sello cae solo cuando el servidor confirmó.

**Código del turno:** 4 caracteres de `ABCDEFGHJKMNPQRSTUVWXYZ23456789`, sin repetirse entre turnos futuros del mismo negocio. Aparece recién con el turno creado. Es para nombrarlo, **no da acceso**: el enlace privado usa su propio token largo.

**Cambiar y reprogramar (`20`):** servicio y profesional se muestran como texto fijo; solo día y hora son palabras tocables. Botón "Guardar cambio".

**Lista de espera (`22`):** "Mañana", "Tarde", "Cualquiera"; nombre, WhatsApp, email y la casilla de privacidad. Botón "Avisame si se libera". Confirmación: "Listo. Si se libera, te escribimos."

**Choca con la guía:** se pedían solo nombre y WhatsApp. Ahora se suma email, privacidad y código.

---

## 3. Reserva con el color del negocio

| Parte | Color |
| --- | --- |
| Fondo de la página y muescas | color del negocio (`--negocio-fondo`) |
| Texto sobre el fondo y enlaces | blanco o tinta, el que contraste más |
| Fecha en itálica, sello, palabras de la frase | `--negocio-acento` |
| Botón principal | amarillo; si no se distingue del fondo, tinta o blanco |
| Ranura | tinta; blanca sobre fondos muy oscuros |
| **Fijo siempre** | talón papel, texto tinta, chips y hojas blancos, errores durazno |

```js
const TINTA='#1b1235', PAPEL='#f3eee3', AMARILLO='#ffd84d', BLANCO='#ffffff';
const rgb = h => [1,3,5].map(i => parseInt(h.slice(i,i+2),16));
const lum = h => { const [r,g,b] = rgb(h).map(v => { v/=255;
  return v<=.03928 ? v/12.92 : ((v+.055)/1.055)**2.4; });
  return .2126*r + .7152*g + .0722*b; };
const cr = (a,b) => { const [x,y] = [lum(a),lum(b)].sort((m,n)=>n-m); return (x+.05)/(y+.05); };
const oscurecer = (h,k) => '#' + rgb(h).map(v => Math.max(0,Math.round(v*(1-k))).toString(16).padStart(2,'0')).join('');

export function temaNegocio(color) {
  let fondo = color;
  if (Math.max(cr(color,BLANCO), cr(color,TINTA)) < 4.5)
    for (let k=.02; cr(fondo,BLANCO) < 4.5; k+=.02) fondo = oscurecer(color,k);
  const texto = cr(fondo,BLANCO) >= cr(fondo,TINTA) ? BLANCO : TINTA;
  let acento = color;
  for (let k=.02; Math.min(cr(acento,BLANCO), cr(acento,PAPEL)) < 4.5; k+=.02) acento = oscurecer(color,k);
  const [boton, botonTexto] = cr(AMARILLO,fondo) >= 3 ? [AMARILLO,TINTA]
    : texto === TINTA ? [TINTA,BLANCO] : [BLANCO,TINTA];
  return { fondo, texto, acento, boton, botonTexto,
    ranura: cr(TINTA,fondo) >= 1.5 ? TINTA : BLANCO,
    contorno: cr(PAPEL,fondo) < 1.25 };
}
```

| Color elegido | Resultado | Imagen |
| --- | --- | --- |
| Negro | texto blanco, botón amarillo, ranura blanca | `15` |
| Amarillo | texto tinta, botón tinta, acento oliva, talón con contorno | `16` |
| Blanco | texto tinta, botón tinta, acento gris, talón con contorno | `17` |
| Rojo medio `#e8474c` | texto tinta, botón tinta, acento rojo más oscuro | `18` |
| Azul `#0b4f8a` | texto blanco, botón amarillo | `19` |

**Contorno:** sobre fondos muy claros el talón lleva `filter: drop-shadow(±1.5px 0 0 tinta) drop-shadow(0 ±1.5px 0 tinta)`. Es un borde, no una sombra. La palabra editable subraya con el color del botón (amarillo si el botón es blanco).

En Apariencia, mostrar una vista previa y, si el color se ajustó: "Oscurecimos un poco tu color para que se lea bien."

**Choca con la guía:** el fondo violeta pasa a ser el color del negocio; el violeta queda como valor por defecto.

---

## 4. Turnos por aprobar

**El horario queda bloqueado** mientras espera (confirmar que el backend ya lo hace).

**En Agenda (`03`):** bloque rayado a 135° (color del profesional y blanco, franjas de 10 px), borde 3 px tinta, segunda línea "Por aprobar · {servicio}". Arriba de la grilla, si hay pendientes de cualquier día: franja lila "{n} turnos esperan tu OK" + "Revisar".

**Dónde se decide:** en el detalle del turno (`03`, `04`) o en la hoja "Esperan tu OK" (`02`), ordenada por vencimiento.

- **Aprobar** (amarillo): se aplica al tocar. Aviso: "Aprobado. Le avisamos a {nombre}."
- **Rechazar** (secundario): abre "¿Rechazar el turno de {nombre}?", "Motivo (opcional)", "Se lo mandamos por email.", "Sí, rechazar" / "Volver" (`05`).
- Si venció mientras mirabas: "Este pedido ya venció. El horario quedó libre."

**En Hoy (`01`):** sí aparece, como primer talón, lila: cifra {n}, "turnos esperan tu OK", "El primero vence {cuándo}.", botón "Revisar". Con uno: "turno espera tu OK". El orden pasa a ser **aprobar, hueco, confirmar, recuperar**; se muestran tres. En la onda cuentan como ocupados. No llevan recordatorio hasta aprobarse.

**Para el cliente:** si el negocio aprueba a mano, el botón dice "Pedir turno" en lugar de "Dale, reservar".

| Estado | Sello | Título | Texto | Botón |
| --- | --- | --- | --- | --- |
| Esperando (`13`) | EN ESPERA, borde punteado | Falta el OK del local. | {negocio} tiene hasta {cuándo}. Te avisamos por email. | Ver mis turnos · Cancelar pedido |
| Aprobado (`12`) | AGENDADO | Listo, {nombre}. | Te mandamos el talón por email… | Cambiar algo |
| Rechazado (`14`) | NO SALIÓ | Ese turno no salió. | El local no pudo tomarlo. Probá con otro horario. (+ motivo) | Elegir otro horario |
| Vencido | NO SALIÓ | No llegaron a confirmarte. | El horario se liberó. Probá con otro. | Elegir otro horario |

**Choca con la guía:** se agrega un estado y una tarea; cambia el orden de tareas.

---

## 5. Clientes (`23`, `24`)

**Lista:** título, "Nuevo cliente", buscador "Buscar por nombre o teléfono" (filtra al escribir, espera 250 ms). Segunda línea de cada fila: teléfono y **un** dato, en este orden: "viene el {día}", "no vuelve hace {n} semanas", "vino el {fecha}", "todavía no vino". Sin resultados: "No encontramos a «{texto}»." + "Crear cliente".

**Ficha:** en computadora al costado de la lista (410 px); en celular, pantalla aparte con "‹ Clientes".

1. Nombre, WhatsApp, email.
2. "Nuevo turno" (abre la frase con el cliente puesto), "Escribirle" (WhatsApp a mano), "Editar".
3. Tres cifras: visitas, "viene cada", "última vez". Con menos de 3 visitas, "viene cada" muestra "—" y debajo "Todavía no hay un ritmo".
4. Próximos turnos como talones chicos.
5. "Notas internas", con "Solo las ve tu negocio." Se guardan al salir del campo: "Guardado".
6. Anteriores, los últimos 10 y "Ver más".

Las notas nunca se envían a una página ni a un email del cliente.

---

## 6. Secciones de "Más"

**Modelo lista (`25`):** título, botón "Nuevo/a {cosa}", filas con nombre, un dato y "›". Vacío: texto de la tabla + el mismo botón.

**Modelo formulario (`26`):** "‹ {sección}", título, campos en una tarjeta, "Guardar" a lo ancho, borrar como enlace abajo. Al guardar: "Guardado". Al borrar: "¿Eliminar {nombre}?" · "Sí, eliminar" / "Volver". Si se sale con cambios: "Tenés cambios sin guardar." · "Seguir editando" / "Salir igual".

**Los campos son los que ya existen hoy; no agregar ni quitar.** Excepción: Servicios suma el artículo ("Se dice: un / una"), que pide la frase.

| Sección | Modelo | Fila | Vacío |
| --- | --- | --- | --- |
| Servicios | lista + formulario | duración · precio | Cargá tu primer servicio. |
| Profesionales | lista + formulario | servicios que hace | Sumá a quien atiende. |
| Equipo | lista + formulario (invitar) | rol · invitación pendiente | Por ahora estás solo vos. |
| Datos del local | formulario | | |
| Apariencia | formulario + vista previa de la reserva | | |
| Avisos | formulario de interruptores | | |
| Cancelar por email | formulario | | |
| Mi cuenta | formulario | | |

Interruptor: fila de 64 px, nombre y explicación a la izquierda; encendido en tinta, con "Sí/No" escrito.

"Cancelar por email" lo definí como formulario sin haber visto esa pantalla. Si es una lista, usar el modelo lista.

**Disponibilidad (`27`):** chips de profesional; una fila por día con interruptor Sí/No, sus franjas y "+ Otro horario". Tocar una franja abre "Desde" / "Hasta" y "Quitar". "Copiar lunes a otros días" abre los días con casillas. "Guardar horarios".

- "La hora de fin tiene que ser después del inicio."
- "Estos horarios se superponen."
- Con turnos afuera: "Quedan {n} turnos fuera de horario. No se cancelan solos." · "Guardar igual" / "Volver".

---

## 7. Entrar al panel

Tarjeta de 440 px máx., logo arriba, sin menú.

| Pantalla | Título | Contenido y botón | Errores | Imagen |
| --- | --- | --- | --- | --- |
| Ingresar | Hola de nuevo. | Email, Contraseña, "Ingresar", "Olvidé mi contraseña" | El email o la contraseña no coinciden. | `29` |
| Segundo factor | Un paso más. | 6 dígitos, "Verificar" | Ese código no es. Probá con el nuevo. | `30` |
| Recuperar | ¿Te olvidaste? | Email, "Mandame el enlace" | Siempre responde: "Si ese email tiene cuenta, te llega un enlace." | `31` |
| Nueva contraseña | Nueva contraseña | dos campos, "Guardar contraseña" | No coinciden. / El enlace venció. Pedí otro. | `32` |
| Elegir negocio | ¿A cuál entrás? | filas con negocio y rol | | `33` |
| Invitación | Te invitaron. | "Aceptar invitación", "No soy yo" | La invitación venció. Pedí que te inviten de nuevo. | `34` |

- El texto del segundo factor supone app de verificación. Si el código llega por email o SMS: "Te mandamos un código a {destino}." El método no cambia.
- Invitación sin cuenta: botón "Crear mi cuenta" y luego dos campos de contraseña.
- "No soy yo" cierra la sesión y vuelve a Ingresar.
- Con un solo negocio no se muestra "Elegir negocio".

**Selector (`35`):** el nombre del encabezado abre "Tus negocios", con ✓ en el actual. Al cambiar va a Hoy de ese negocio. Con uno solo es texto, sin ▾. Si hay cambios sin guardar, avisa antes.

---

## 8. Páginas del cliente fuera de la reserva

**Turno desde el enlace (`36`):** con color del negocio. "¿Venís, {nombre}?" · "Podés cambiarlo o cancelarlo hasta {cuándo}." · "Confirmo", "Cambiar", "Cancelar".

- Confirmo: sello CONFIRMADO, "Genial. Te esperamos." Desaparece el botón.
- Cambiar: paso 1 con solo día y hora (`20`).
- Cancelar (`37`): "¿Cancelar tu turno?" · "Sí, cancelar" / "Volver". Luego sello CANCELADO y "Sacar otro turno".
- Fuera de plazo (`38`): "Ya no se puede cambiar online." · "Para cambios, escribile al local." · "Escribir por WhatsApp".
- Turno pasado: "Este turno ya pasó." · "Sacar otro turno".
- Enlace inválido: "Este enlace no funciona." · "Ver mis turnos".
- El plazo es el de cada negocio (2 h por defecto).

**Mis turnos (`39`, `40`):** ingreso con email y código (mismas pantallas y textos del punto 2). Próximos como talones con estado y "Ver talón"; "Anteriores" en lista; "Sacar otro turno", "Mis datos", "Salir". Vacío: "No tenés turnos por venir." La respuesta al pedir código es igual exista o no el email.

Estas páginas van sobre papel; el color del negocio queda para reserva y talón.

**Mis datos (`41`):** Nombre, WhatsApp, Email ("Si lo cambiás, te pedimos un código."), "Guardar". Si hoy existe el pedido de borrado de datos, va acá como enlace "Borrar mis datos", con confirmación.

---

## 9. Página de inicio (`42`)

Identidad del panel. Titular "Turnos online / *para tu negocio.*"; texto: "Tus clientes van a poder reservar, cambiar y cancelar solos, desde el celular. Vos te dedicás a atender. Estamos preparando el servicio: todavía no está abierto." Botón "Sumar mi negocio" (`mailto:hola@agendemos.ar`, con el email escrito debajo). Tres talones: "Armás tu negocio", "Compartís tu link", "Tus clientes reservan". Pie: política de privacidad.

Cuando abra el servicio, cambiar el texto y sacar la última oración.

---

## 10. Panel de administración (`43`, `44`)

Misma tipografía y componentes, **distinguible a simple vista:** barra superior tinta a lo ancho, asterisco amarillo y etiqueta "ADMIN" amarilla. Nunca usa el color de un negocio.

- **Negocios:** buscador y filas con nombre, dirección web y estado (activo / invitación pendiente). Acciones que ya existan, dentro de la ficha.
- **Alta:** Nombre del negocio, Dirección web, Email del dueño, "Dar de alta e invitar". Errores: "Esa dirección ya está en uso." · "Revisá el email." Éxito: "Listo. Le mandamos la invitación a {email}."

---

## 11. Estados

**Cargando (`45`):** bloques color línea con la forma final; sin giradores. Aparecen después de 300 ms. `aria-busy="true"`. En botones: "Guardando…", "Mandando…", "Confirmando…", deshabilitados.

**Vacío:**

| Pantalla | Texto | Acción |
| --- | --- | --- |
| Hoy sin turnos (`46`) | Agenda en blanco. / Compartí tu link. | Copiar link → "Copiado" |
| Hoy sin tareas | Todo al día. | |
| Agenda, día libre | Nadie todavía. | Nuevo turno |
| Agenda, local cerrado | Hoy no abrís. | |
| Clientes | Todavía no hay clientes. | Nuevo cliente |
| Por aprobar | No hay nada esperando. | |
| Reserva sin servicios | Este local todavía no carga turnos online. | |
| Admin | Todavía no hay negocios. | Dar de alta |

**Error (`47`):** "Algo se trabó." · "No pudimos cargar {la agenda / tus turnos / los clientes}. Tus turnos siguen guardados." · "Reintentar". Al guardar: "No se guardó. Probá de nuevo.", sin borrar lo escrito.

**Sin conexión (`48`):** franja durazno "Sin conexión. Ves lo último que se cargó, de las {hora}." · "Reintentar". Se deshabilita todo lo que guarda. Si no hay nada cargado: "Sin conexión. Revisá internet y probá de nuevo." No hace falta guardar datos para uso sin internet.

**Sin permiso:** "Esta parte la maneja quien administra el negocio." **No existe (404):** "Acá no hay nada." · "Ir al inicio".

---

## Anexo: qué cambia de la guía

| Tema | Ahora |
| --- | --- |
| Datos al reservar | nombre, WhatsApp, email, privacidad y código |
| Fondo de la reserva | color del negocio |
| Número de turno | código de 4 caracteres |
| Encabezado del panel | selector de negocio; la fecha va sobre el titular de Hoy |
| Titular de Hoy en celular | `clamp(37px, 7vw, 92px)` en la primera línea |
| Tareas de Hoy | aprobar va primero |
| Plazo de cambio | por negocio, 2 h por defecto |
| Cambiar / reprogramar | solo día y hora (también en el panel) |
| Sellos | se suman EN ESPERA, NO SALIÓ, CONFIRMADO, CANCELADO |

## Orden sugerido

1. Correcciones del punto 1. 2. Puntos 2 y 3. 3. Punto 4. 4. Puntos 5 y 6. 5. Puntos 7 y 8. 6. Puntos 9 y 10. El punto 11 se hace junto con cada pantalla.
