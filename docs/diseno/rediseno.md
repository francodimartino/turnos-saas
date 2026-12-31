# Agendemos - Guía de rediseño

29 dic 2026 · @Fran

## Qué documento manda

Esta guía tiene tres complementos posteriores, cada uno en su carpeta con sus imágenes. Si dos se contradicen, gana el primero de esta lista:

1. [Complemento 3](complemento-3/complemento-3.md): corrige el punto 15 del complemento 2 (panel de administración).
2. [Complemento 2](complemento-2/complemento-2.md).
3. [Complemento 1](complemento-1/complemento-guia.md).
4. Esta guía.

Las imágenes `75-soporte-390.png` y `75-soporte-1366.png` que menciona el complemento 2 quedaron sin efecto; las vigentes de ese panel están en el complemento 3. Donde el diseño pide un dato o una función que la aplicación no tiene, manda la aplicación.

## Cómo leer esta guía

- **Manda lo visual:** las medidas y colores salen de la maqueta, cuyas capturas están en esta carpeta (`1 · Hoy@1x.png` y `2 · Agenda@1x.png`).
- **No copiar el código de la maqueta:** hay que rehacerlo con los componentes y el stack del repo.
- **Todo lo escrito acá está decidido**, incluso lo que la maqueta no dibuja. Si algo choca con el repo, consultar antes de cambiarlo. La sección [Decisiones](#decisiones-29122026), al final, manda sobre el resto.
- Los nombres, horarios y cifras son de ejemplo. Nunca van fijos en el código.

## Concepto: cada turno es un talón

Agendemos habla como una persona y trata cada turno como un papelito troquelado que se imprime, se sella y se corta.

1. **Primero la frase, después el dato.** Cada pantalla abre diciendo qué pasa, no mostrando métricas.
2. **Un solo objeto:** el talón. Reserva, tarea y detalle de turno usan la misma forma.
3. **Una acción por cosa.** Cada tarea tiene un solo botón, y el resultado se ve en el lugar.
4. **Hablar en rioplatense:** corto, con voseo y sin jerga de sistema.
5. **Audaz pero legible:** violeta pleno, papel crema y tipografía enorme. Sin degradados, sombras ni íconos de adorno.

## Tokens

Definir estos valores una sola vez y no escribir colores sueltos en los componentes.

```css
:root {
  /* color */
  --tinta: #1b1235;        /* texto, botones primarios, perforaciones */
  --tinta-suave: #5b5378;  /* metadatos */
  --violeta: #3a1fc4;      /* marca, panel cliente, acentos */
  --violeta-suave: #b7abf2;/* onda: poca ocupación */
  --papel: #f3eee3;        /* fondo general y talón */
  --blanco: #ffffff;
  --linea: #d9d1c0;        /* líneas horarias */
  --amarillo: #ffd84d;     /* acción del cliente, tarea hueco */
  --durazno: #ffc4b0;      /* tarea confirmar, profesional 3 */
  --menta: #bfead3;        /* tarea recuperar, profesional 2 */
  --lila: #d9d2ff;         /* profesional 1 */

  /* tipografía */
  --f-titulo: 'Bricolage Grotesque', sans-serif; /* 500, 700, 800 */
  --f-voz: 'Instrument Serif', serif;            /* solo itálica */
  --f-texto: 'DM Sans', sans-serif;              /* 400, 500, 700 */

  /* radios */
  --r-chip: 12px;
  --r-turno: 14px;
  --r-talon: 20px;         /* detalle en Agenda: 24px */
  --r-pill: 999px;
}
```

Las tres fuentes están en Google Fonts.

| Uso | Fuente y peso | Tamaño / interlínea | Tracking |
| --- | --- | --- | --- |
| Titular de Hoy, línea 1 | Título 800 | 92 px / 0,98 | -3 px |
| Titular de Hoy, línea 2 | Voz itálica | 112 px | -2 px |
| Título de Agenda | Título 800 | 52 px | -2 px |
| Hora del talón | Título 800 | 76 px / 1,05 | -3 px |
| Nombre en el detalle | Título 800 | 46 px / 1,05 | -1 px |
| Cifra de tarea | Título 800 | 44 px / 1 | 0 |
| Frase de reserva | Título 700 | 34 px / 1,65 | 0 |
| Logo | Título 800 | 26 px | -1 px |
| Cuerpo | Texto 400 | 14 a 17 px | 0 |
| Metadatos | Texto 400 | 13 a 14 px | 0 |

**Espaciado:** múltiplos de 2. Márgenes de página 32 px arriba y 48 px a los lados; panel lateral 32 × 28 px; separación entre tarjetas 18 px y entre columnas 14 px.

**Movimiento:** solo dos animaciones.

```css
@keyframes sello { from { transform: rotate(-10deg) scale(2.2); opacity: 0 }
                   to   { transform: rotate(-10deg) scale(1);   opacity: 1 } }
@keyframes sale  { from { transform: translateY(-24px) }
                   to   { transform: translateY(0) } }
/* sello: .3s en tareas, .35s en el talón, ease-out. sale: .5s ease-out */
@media (prefers-reduced-motion: reduce) { * { animation: none !important } }
```

## Componentes

### Talón (base)

Dos zonas separadas por una línea punteada de 2 px en tinta, con una muesca circular en cada extremo. La muesca se pinta del **mismo color que el fondo que está detrás** del talón.

```html
<article class="talon">
  <div class="talon-cuerpo">…</div>
  <div class="talon-pie">…</div>
</article>
```

```css
.talon { position: relative; border-radius: var(--r-talon); background: var(--tono); }
.talon-pie { position: relative; border-top: 2px dashed var(--tinta); padding: 14px 16px; }
.talon-pie::before, .talon-pie::after {
  content: ''; position: absolute; top: -12px;
  width: 22px; height: 22px; border-radius: 50%;
  background: var(--fondo);
}
.talon-pie::before { left: -11px; }
.talon-pie::after  { right: -11px; }
```

| Variante | Fondo | Muescas | Contenido |
| --- | --- | --- | --- |
| Tarea (Hoy) | amarillo, durazno o menta | 22 px, color papel | cifra, título, texto y un botón. Cuerpo de 148 px de alto |
| Detalle (Agenda) | papel, radio 24 px | 26 px, violeta | rango, nombre, servicio y notas |
| Turno del cliente | papel, sin radio | sin muescas | encabezado, hora, fecha, servicio y código de barras |

### Sello

Rectángulo con borde violeta, texto violeta en Título 800 y rotación de -10°.

| Texto | Borde / radio | Tamaño | Posición |
| --- | --- | --- | --- |
| HECHO | 4 px / 10 px, fondo blanco | 22 px | arriba 18, derecha 14 |
| AGENDADO | 5 px / 12 px, sin fondo | 28 px | arriba 62, derecha 18 |

### Botones

| Tipo | Estilo | Alto mínimo |
| --- | --- | --- |
| Primario del negocio | tinta con texto blanco, píldora | 48 px |
| Primario del cliente y del panel lateral | amarillo con texto tinta, píldora, 19 px 700 | 64 px |
| Comando (Hacer) | violeta con texto blanco, píldora | 48 px |
| Pestaña activa | fondo tinta, texto blanco, padding 12 × 18 px | 44 px |
| Pestaña inactiva | texto violeta, sin fondo | 44 px |

### Palabra editable (chip de la frase)

Fondo blanco, texto violeta, borde inferior amarillo de 4 px, radio 12 px, padding 0 × 14 px, 30 px, alto mínimo 46 px. Siempre es un botón con etiqueta accesible.

### Logo

`agendemos✳` en minúsculas, con el asterisco en violeta.

## Pantalla 1: Hoy

Es la pantalla de inicio del negocio. **El contenido usa todo el ancho, centrado, con un máximo de 1100 px y sin panel lateral.** El panel violeta de la maqueta es la vista del cliente, que en el producto es una página pública aparte.

De arriba hacia abajo:

1. **Encabezado:** logo, pestañas Hoy y Agenda, y fecha con hora a la derecha.
2. **Titular** (a 40 px del encabezado): dos líneas, la segunda en itálica violeta.
3. **Onda del día** (a 28 px): 104 px de alto, una barra píldora por cada media hora, separadas 5 px. Debajo van las horas.
4. **Tres talones de tarea** (a 32 px), en tres columnas iguales.
5. **Barra “Pedile”**, pegada abajo: píldora blanca con la etiqueta en itálica, el campo y el botón Hacer.

### Onda del día

La altura es proporcional al equipo: `alto = max(14, ocupados / activos × 102)` px. Se destaca un solo hueco por vez, el más próximo.

| Estado de la media hora | Estilo |
| --- | --- |
| Ocupación alta (dos tercios o más) | violeta pleno |
| Ocupación baja | violeta suave |
| Hueco ofrecible | blanco con borde punteado violeta de 2 px |

La onda necesita un texto alternativo que resuma el día, por ejemplo: “Ocupación baja por la mañana y alta desde las 14”.

### Tareas

Al tocar Avisarles, Recordarles o Escribirle se abre una hoja con los destinatarios y el texto, editable. Los mensajes salen por **WhatsApp abierto a mano**, uno por uno:

1. “Abrir WhatsApp” abre el chat de esa persona con el texto listo (enlace `wa.me`, sin API).
2. Al volver, la app pregunta “¿Lo enviaste?”, porque no puede saberlo sola.
3. Con el sí, se guarda el envío y esa persona queda marcada.
4. Cuando están todas, el botón pasa a “Enviado” y cae el sello HECHO.

Cada mensaje lleva un enlace privado: el recordatorio abre el talón con “Confirmo”, “Cambiar” y “Cancelar”; el aviso de hueco abre la reserva de ese horario y se lo queda quien confirme primero.

## Pantalla 2: Agenda

Muestra el día en columnas por profesional, con el talón del turno elegido al costado (410 px, violeta).

- **Título:** “Martes 29,” en Título 800 y “turno por turno” en itálica violeta.
- **Escala:** 70 px por hora, de 9 a 18 (630 px). En el producto sale del horario del local.
- **Columnas:** iguales, separadas 14 px, con el nombre arriba en Título 800 de 19 px. Horas en una columna de 40 px.
- **Líneas horarias:** 1 px en color línea.

```text
top    = (inicio - apertura) * 70 + 2   // px, inicio en horas
height = duración * 70 - 4
```

| Bloque | Estilo |
| --- | --- |
| Turno | color del profesional, borde transparente de 3 px, radio 14 px, nombre 14 px 700 y servicio 13 px |
| Hueco | fondo blanco, borde punteado violeta de 2 px, “Hueco libre / Sin reservar” |
| Seleccionado | borde tinta de 3 px |

**Detalle:** rótulo “El talón que tocaste”, talón con rango y profesional, nombre, servicio en itálica y notas del cliente. El botón amarillo queda abajo.

| Selección | Botón | Después de tocar |
| --- | --- | --- |
| Hueco | Ofrecer este hueco | Lista de espera avisada |
| Turno | Mandar recordatorio | Recordatorio enviado |

Al abrir, queda seleccionado el primer hueco sin terminar que tiene gente en lista de espera; si no hay ninguno, nada, y el panel dice “Tocá un turno o un hueco para verlo.”. En la nota del hueco, el texto es: “Hay {n} personas en lista de espera. Es para el primero que lo pida.”

### Funciones de la primera versión

- **Cambiar de día:** flechas anterior y siguiente junto al título, más un botón “Hoy”.
- **Línea de ahora:** 2 px en violeta, solo en el día actual.
- **Crear turno:** tocar un espacio libre abre en el panel la frase “Turno para **\[cliente\]**: **\[servicio\]** con **\[profesional\]** el **\[día\]** a las **\[hora\]**”, con profesional, día y hora ya completos. El cliente se busca por nombre o se crea con nombre y WhatsApp. Botón “Agendar”.
- **Reprogramar:** la misma frase con el turno cargado. Botón “Guardar cambio” y después se ofrece avisar por WhatsApp.
- **Cancelar:** pide confirmación (“¿Cancelar el turno de {nombre}?”, con “Sí, cancelar” y “Volver”) y libera el horario.

**Equipo:** de 1 a 6 personas. Columnas de 180 px como mínimo; desde la quinta, si no entran, desplazamiento horizontal.

## Reserva del cliente

Es una página pensada para el celular (referencia 390 px), con fondo violeta y texto blanco.

1. Nombre del local, 14 px 700.
2. La frase: “Quiero un **\[servicio\]** con **\[profesional\]** el **\[día\]** a las **\[hora\]**”.
3. Ranura de impresora: barra tinta de 10 px.
4. Talón crema que sale de la ranura (margen lateral 14 px, superposición de 5 px): “TU TURNO” y número, hora gigante, fecha en itálica, servicio con profesional, línea punteada y código de barras decorativo.
5. Botón amarillo “Dale, reservar”, pegado abajo.

El talón se actualiza con cada cambio de la frase. Al reservar cae el sello AGENDADO y el botón pasa a “Cambiar algo”.

### Cómo se elige cada palabra

Tocar una palabra **abre una hoja desde abajo** con todas las opciones disponibles.

| Palabra | La hoja muestra | Si cambia |
| --- | --- | --- |
| Servicio | nombre y duración | recalcula profesionales y horarios |
| Profesional | quienes hacen el servicio, más “cualquiera” | recalcula días y horarios |
| Día | próximos días con lugar | recalcula horarios |
| Hora | horarios libres | actualiza el talón |

### Confirmación y casos especiales

- **Datos:** antes de confirmar se piden solo nombre y WhatsApp, sin cuenta.
- **Sello:** cae recién cuando el servidor confirmó la reserva.
- **Ver todos los horarios:** enlace debajo del botón que abre una lista por día.
- **Horario tomado mientras elegía:** “Uy, ese horario se acaba de ocupar. Probá con estos”, con los tres más cercanos para el mismo servicio, primero del mismo día.
- **Lista de espera:** si no queda lugar, “No queda nada ese día” y “Avisame si se libera”. Guarda nombre, WhatsApp, servicio, profesional o cualquiera, día y franja.
- **Cambiar o cancelar:** desde el enlace privado del talón, difícil de adivinar, hasta 2 horas antes. “Cambiar algo” modifica ese turno y no crea otro. Después del plazo, se muestra el contacto del local.

## Datos, reglas y textos

### Datos que necesita el diseño

| Dato | Para qué |
| --- | --- |
| Turnos: inicio, duración, cliente, servicio, profesional, estado de confirmación | agenda, onda, titular |
| Horario del local y de cada profesional | escala y huecos |
| Lista de espera | tarea y botón del hueco |
| Historial de visitas | “no vuelve hace X semanas” |
| Notas del cliente | detalle del turno |
| Envío de mensajes | recordatorios y avisos |

Antes de usar cada dato hay que revisar si existe. Lo que falte se informa y no se simula.

### Reglas

- **Hueco ofrecible:** espacio libre de 45 minutos o más dentro del horario de un profesional, habiendo gente en lista de espera para ese rango. Se destaca uno por vez: el más próximo.
- **Cliente para recuperar:** pasaron más de 1,5 veces su intervalo habitual desde la última visita, con al menos tres visitas previas.
- **Sin confirmar:** turnos de hoy con recordatorio enviado y sin respuesta.
- **Orden de tareas:** hueco, confirmaciones, recuperación. Si hay menos de tres, se muestran menos.

### Titular del día

Se arma con reglas, sin inteligencia artificial, con estos siete textos tal cual.

- El día se parte en dos mitades según el horario del local.
- Ocupación de una mitad: horas reservadas sobre horas disponibles. **Llena** es dos tercios o más; si no llega, es **floja**.
- **Todo lleno:** las dos mitades llenas. **Todo flojo:** el día completo por debajo de un tercio. **Parejo:** cualquier otro caso con las dos flojas.
- {hora} es la primera media hora en que la ocupación cambia de nivel, en formato de 12 horas (“las 2”).
- Cerrado y con turnos cargados se titula como cualquier día; sin turnos no hay barras.
- Orden de evaluación: sin turnos, todo lleno, todo flojo, mañana y tarde distintas, parejo.

| Situación | Línea 1 | Línea 2 |
| --- | --- | --- |
| Mañana floja, tarde llena | Tranqui hasta las {hora}. | Después, a full. |
| Mañana llena, tarde floja | A full hasta las {hora}. | Después, aflojás. |
| Todo lleno | Hoy no entra | ni un alfiler. |
| Todo flojo | Día tranqui. | Hay lugar para llenar. |
| Parejo | Hoy tenés {n} turnos. | Vas bien. |
| Sin turnos, con el local abierto | Agenda en blanco. | Todavía no entró nadie. |
| Sin turnos, con el local cerrado | Hoy no abrís. | A descansar. |

### Textos fijos

Hoy · Agenda · Avisarles · Recordarles · Escribirle · Abrir WhatsApp · ¿Lo enviaste? · Enviado · HECHO · Quiero un · con · el · a las · TU TURNO · Dale, reservar · Cambiar algo · AGENDADO · Ver todos los horarios · Avisame si se libera · Confirmo · El talón que tocaste · Ofrecer este hueco · Mandar recordatorio · Turno para · Agendar · Guardar cambio · Sí, cancelar · Volver

La frase tiene que concordar en género y número: si un servicio es femenino (“una depilación”), cambia el artículo. Cada servicio guarda su artículo.

### “Pedile”

Interpretar pedidos escritos queda para la segunda versión. **En la primera, la barra no se muestra.**

## Responsive y accesibilidad

**El panel en el celular es clave:** dueño y equipo lo usan ahí, así que se diseña y se prueba primero en 360 a 390 px. La maqueta no lo dibuja; se arma así.

| Ancho | Hoy | Agenda |
| --- | --- | --- |
| 1200 px o más | como la referencia | columnas y detalle al costado |
| 768 a 1199 px | márgenes de 32 px, titular de 68 / 82 px | detalle como cajón lateral |
| Menos de 768 px | titular de 48 / 58 px, tareas apiladas | un profesional por vez, detalle como hoja inferior |

En celular, la onda se mantiene con separación de 2 px y horas cada dos.

- Todo lo tocable mide al menos 44 px.
- Contraste mínimo 4,5:1 en texto normal. Verificar cada combinación con una herramienta.
- Nada depende solo del color: el hueco tiene borde punteado y texto, y la selección tiene borde.
- Foco visible en todos los controles, con contorno de 3 px (tinta sobre claro, amarillo sobre violeta).
- Los sellos se anuncian con `aria-live="polite"`.
- La hoja inferior atrapa el foco, se cierra con Escape y devuelve el foco a la palabra.
- Respetar `prefers-reduced-motion`.

## Plan y criterios de aceptación

Una fase por vez, con revisión visual antes de seguir.

1. **Base:** tokens, fuentes, botones, logo.
2. **Talón y sello:** componentes con sus tres variantes.
3. **Reserva del cliente:** frase, hojas de opciones, lista completa, datos, confirmación, cambio, cancelación y lista de espera.
4. **Agenda:** grilla, detalle, cambio de día, línea de ahora, crear, reprogramar y cancelar.
5. **Hoy:** titular, onda, tareas y envíos por WhatsApp.
6. **Pulido:** responsive, accesibilidad, estados vacíos y de carga.

El diseño está terminado cuando:

- [ ] No quedan estilos del diseño viejo en estas pantallas.
- [ ] No hay colores ni fuentes escritos fuera de los tokens.
- [ ] No hay datos de ejemplo fijos en el código.
- [ ] Ningún sello aparece sin confirmación del servidor.
- [ ] Se puede reservar de punta a punta desde un celular de 360 px sin desplazamiento horizontal.
- [ ] Se puede reservar usando solo el teclado.
- [ ] Los estados sin turnos, sin horarios, cargando y con error se ven diseñados.
- [ ] Lo que ya funcionaba sigue funcionando y los tests pasan.

* [ ] El dueño puede ver el día, crear, reprogramar y cancelar un turno desde el celular.
* [ ] Ningún mensaje queda marcado como enviado sin que alguien lo haya confirmado.
* [ ] Dos personas no pueden quedarse con el mismo horario.

## Decisiones (29/12/2026)

Ajustes del dueño del producto a lo que dice la guía.

- **Identificación al reservar:** se mantiene el código que llega por email. La reserva no queda solo con nombre y WhatsApp.
- **Colores:** el panel usa la paleta fija de la guía. En la página de reservas, el color de cada negocio ocupa el lugar del violeta y el resto de la paleta se conserva, con contraste de 4,5:1 o más sobre ese color.
- **Cambiar o cancelar:** el plazo lo configura cada negocio, con 2 horas por defecto.
- **Menú del panel:** pestañas Hoy, Agenda y Clientes; el resto de las secciones va en "Más".
- **Fuentes:** se sirven desde el propio sitio, en woff2 y con su licencia OFL, sin pedir nada a Google Fonts.
