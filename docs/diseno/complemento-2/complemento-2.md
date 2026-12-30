# Agendemos: complemento 2

30 dic 2026. Se suma a la guía y al primer complemento, con las mismas reglas comunes (punto 0 de aquel), tokens y modelos de lista, formulario y hoja. **Si chocan, manda este.** Imágenes en `img/`, numeradas desde 49. Son maquetas con datos de ejemplo.

No agrega funciones: ordena las que ya existen. Donde dice **(confirmar)**, el diseño supone un comportamiento que no vi: si la app hace otra cosa, manda la app y se ajusta el texto.

---

## 1. Pedido de cambio de horario

**En Agenda (`49`):** el turno original queda con su color, borde 3 px tinta y "⇄ Pide cambio · {servicio}". En el horario pedido va un bloque sin fondo, borde 3 px punteado tinta, "Pide pasar acá". Se distingue de "por aprobar", que es rayado. Tocar cualquiera de los dos abre el mismo detalle. Si el pedido es para otro día, el bloque punteado aparece en ese día.

**Detalle (`49`, `50`):** nombre, servicio, dos filas "Ahora {día · hora}" y "Pide {día · hora}" (la pedida con borde punteado) y "El pedido vence {cuándo}."

| Estado | Botones |
| --- | --- |
| Vigente | Aprobar cambio (amarillo) · Rechazar cambio |
| Vencido | solo Rechazar cambio, con "El pedido venció. Sigue el horario original." |

- Aprobar: se aplica al tocar. "Cambiado. Le avisamos a {nombre}."
- Rechazar: "¿Rechazar el cambio de {nombre}?" · "Sigue el {día} a las {hora}." · "Sí, rechazar" / "Volver".
- Si el horario pedido se ocupó: "Ese horario ya no está libre." y queda solo Rechazar **(confirmar)**.

**Hoja "Esperan tu OK" (`51`):** dos grupos, "Turnos nuevos" y "Cambios de horario", cada uno por vencimiento. La fila de cambio muestra "{actual} → {pedido}".

**Hoy:** sí, se suma a la misma tarea. Título: "{n} pedidos esperan tu OK" (con uno: "1 pedido espera tu OK"). Texto: "{a} turnos nuevos y {b} cambios. El primero vence {cuándo}.", omitiendo lo que sea cero. La franja de Agenda usa el mismo título. Los vencidos cuentan hasta que se rechacen. **Cambia el primer complemento**, que decía "turnos esperan tu OK".

**Cliente:**

| Momento | Talón | Título y texto | Acciones |
| --- | --- | --- | --- |
| Esperando (`52`) | horario original, AGENDADO | Pediste cambiarlo. / Querés pasar al {día} a las {hora}. Hasta que te respondan, vale este horario: las {hora original}. | Ver mis turnos · Cancelar turno |
| Aprobado | horario nuevo, AGENDADO | Listo, lo cambiamos. | Cambiar algo |
| Rechazado (`53`) | original, AGENDADO | No pudieron cambiarlo. / Tu turno sigue el {día} a las {hora}. | Pedir otro horario · Cancelar turno |
| Vencido | original, AGENDADO | No llegaron a responder. / Tu turno sigue el {día} a las {hora}. | Pedir otro horario · Cancelar turno |

En negocios que aprueban, el botón del paso de cambio dice "Pedir cambio" en lugar de "Guardar cambio".

---

## 2. Acciones de un turno confirmado

Van al pie del talón de detalle (hoja en celular, panel de 410 px en computadora).

| Momento | Principal (amarillo) | Secundario | Enlace |
| --- | --- | --- | --- |
| Antes de la hora (`54`) | Mandar recordatorio | Mover | Cancelar turno |
| Desde la hora de inicio (`55`) | Marcar completado | Mover | Cancelar turno |
| Completado | ninguno: sello HECHO | | |

- **Mover:** abre la frase con el turno cargado; solo día y hora. "Guardar cambio" y después "¿Le avisás por WhatsApp?" · "Abrir WhatsApp" / "Ahora no".
- **Cancelar turno:** "¿Cancelar el turno de {nombre}?" · "Sí, cancelar" / "Volver". Después: "Cancelado. El horario quedó libre."
- **Marcar completado:** si la app permite deshacerlo, se aplica al tocar; si no, "¿Marcar como completado?" · "Sí" / "Volver" **(confirmar)**.
- En la grilla, el completado queda blanco, borde línea y "✓" antes del nombre.
- Si el turno está en un pack, debajo: "Sesión {n} de {total}."

---

## 3. Vista semanal (`56`)

**Se mantiene.** Selector "Día / Semana" bajo el título; recuerda la última elegida en ese dispositivo. Título "Semana *del {d} al {d}*". Las flechas avanzan 7 días y "Hoy" vuelve a la actual. Filtro: "Todo el equipo" o una persona.

- **Computadora (≥768):** 7 columnas iguales, separación 8 px. Cada turno: radio 10, hora en 700 y nombre, 13 px, color del profesional. Hoy lleva borde 2 px violeta. Tocar un turno abre su detalle; tocar el nombre del día abre Día.
- **Celular:** 7 filas, una por día: nombre, "{n} turnos" (más "· {m} esperan tu OK") y barra de ocupación de 8 px (horas reservadas sobre disponibles). Tocar la fila abre ese día.
- Vacíos: "Sin turnos" y "Cerrado".

---

## 12. Cliente que ya entró (`57`)

Después de "Dale, reservar": talón chico y "¿Lo confirmamos?", tarjeta blanca con nombre, WhatsApp y email, botón "Confirmar turno" (si el negocio aprueba: "Pedir turno") y enlace "No soy {nombre de pila}".

- Confirmar: "Confirmando…", después el sello. No pide código.
- "No soy {nombre}": cierra la sesión de ese dispositivo y va al paso de datos vacío.
- Si la sesión venció (más de 30 días), sigue el camino normal sin mensaje de error.
- No repite la casilla de privacidad, salvo que hoy la app la pida de nuevo **(confirmar)**.
- Los datos se corrigen en "Mis datos".

---

## 13. Control anti-robots (`58`)

En el paso de datos, **entre la casilla de privacidad y "Mandame el código"**, a 12 px de cada uno. Widget de Cloudflare Turnstile con `data-size="flexible"` (ancho 100 %, mínimo 300 px, alto 65) y `data-theme="light"`. Si el contenedor mide menos de 300 px, `compact` (150 × 140) centrado. El recuadro de la imagen es un dibujo: el real lo pinta Cloudflare.

- El botón queda activo. Si se toca sin verificar: "Falta la verificación. Completá el recuadro."
- Falla o vence: "No pudimos verificar que sos una persona. Probá de nuevo." y se reinicia el widget.
- Reservar el espacio de 65 px desde el principio para que el botón no salte.
- "Reenviar código" en el paso 3: si el servidor pide verificación nueva, el widget aparece sobre el enlace **(confirmar)**.
- No aparece para el cliente del punto 12.

---

## 4. Packs de sesiones (`59`, `60`)

**En los dos lugares.** En la ficha se asigna y se consulta lo de esa persona; en "Más → Packs" está la lista general que hoy vive en Turnos (modelo lista). Se saca de Turnos. **El menú Más suma "Packs"**, después de Servicios.

- **Ficha:** sección "Packs" antes de los próximos turnos, con "Asignar pack". Cada pack es un talón: servicio, "{usadas} de {total} usadas", un punto de 18 px por sesión (con más de 20, barra), y al pie "{origen} · vence el {fecha}" o "sin vencimiento".
- **Lista general:** fila con cliente, "{servicio} · {usadas} de {total}" y vencimiento. Vacío: "Todavía no hay packs." + "Asignar pack".
- **Formulario (hoja):** Cliente (ya puesto desde la ficha; buscador desde la lista), Servicio, Cantidad de sesiones, Vence (opcional). "Asignar pack".
- Errores: "Elegí un cliente." · "Elegí un servicio." · "Poné cuántas sesiones." · "La fecha ya pasó."
- Éxito: "Pack asignado."
- Agotado o vencido: talón con borde línea, al final, con "Agotado" o "Venció el {fecha}".

---

## 5. Unir y anonimizar (`61`, `62`)

Al pie de la ficha, separados por una línea y como enlaces, lejos de las acciones de todos los días.

**Unir con otra ficha:** (a) hoja con buscador "¿Con cuál la unís?"; (b) "¿Cuál ficha queda?", las dos con teléfono, visitas y packs, la actual preseleccionada; aviso "Los turnos de «{otra}» pasan a «{queda}» y la otra ficha desaparece. No se puede deshacer."; "Unir fichas" / "Volver". Qué datos, notas y packs se conservan lo define la app: el aviso tiene que decir eso mismo **(confirmar)**.

**Anonimizar ficha:** "¿Anonimizar a {nombre}?" · "Se borran sus datos para siempre. No se puede deshacer." · campo "Escribí ANONIMIZAR para confirmar" · el botón se habilita solo con esa palabra. Después: "Ficha anonimizada." y vuelve a la lista. Si tiene turnos futuros y la app no lo permite: "Primero cancelá sus turnos."

---

## 6. Bloqueos (`63`)

Quedan en Disponibilidad, con un selector "Horarios / Bloqueos". Modelo lista: título "Feriados y vacaciones", "Nuevo bloqueo"; fila con fecha o rango y "Todo el local" o el nombre (+ motivo si existe).

Alta (modelo formulario): "¿De quién?" (Todo el local / cada profesional), Desde, Hasta, y los campos que ya existan. "Guardar bloqueo". Con turnos en esas fechas: "Hay {n} turnos en esas fechas. No se cancelan solos." · "Guardar igual" / "Volver". Borrar: "¿Quitar este bloqueo?". Vacío: "No hay bloqueos cargados."

---

## 7. Google Calendar (`64`, `65`)

Tarjeta dentro de la ficha del profesional.

| Estado | Texto | Botón |
| --- | --- | --- |
| Conectado | Conectado desde el {d} de {mes}. | Desconectar |
| No conectado | No está conectado. | Conectar |
| Sin permiso | No está conectado. / Solo puede conectarlo quien tenga permiso. Pedíselo a quien administra el negocio. | ninguno |

- Conectar: confirma "Vas a ir a Google para dar el permiso." · "Seguir" / "Volver". Al volver: "Listo, quedó conectado." o "No se conectó. Probá de nuevo."
- Desconectar: "¿Desconectar el calendario de {nombre}?" · "Se deja de sincronizar. Los turnos de Agendemos no se borran." **(confirmar)** · "Sí, desconectar" / "Volver".

---

## 8. Profesionales (`64`)

Formulario: Datos, "Qué hace", Google Calendar, "Guardar". En "Qué hace", una casilla por servicio; al marcarla aparece debajo "Se confirma solo / Lo apruebo yo".

Esto supone que la aprobación se guarda por profesional y servicio. Si se guarda solo por servicio, el selector va en el formulario de Servicios ("¿Cómo se confirma?") y acá quedan solo las casillas **(confirmar)**.

---

## 9. Equipo

Modelo lista (nombre; rol; "desactivada" o "invitación pendiente") y modelo formulario con interruptores, sin imagen nueva. Un interruptor por cada permiso que ya existe, con su nombre en palabras comunes y una línea que diga qué deja hacer. No inventar permisos.

Al pie: "Desactivar a {nombre}" → "¿Desactivar a {nombre}?" · "No va a poder entrar al panel. Lo que hizo queda guardado." · "Sí, desactivar" / "Volver". Desactivadas: al final de la lista, en tinta suave, con "Reactivar" solo si hoy existe. Nadie puede desactivarse a sí mismo: ocultar el enlace.

---

## 10. Apariencia (`66`, `67`)

- **Logo:** en el encabezado de todas las páginas del cliente, a la izquierda del nombre, 40 × 40, radio 12, sobre placa blanca con borde 1 px línea, `object-fit: contain`. No va dentro del talón. Sin logo: solo el nombre.
- **Color secundario: deja de usarse.** Ocultar el campo sin borrar el dato. Los demás colores salen de `temaNegocio()`.
- Formulario: Logo ("Cambiar logo", "Quitar logo"), Color del negocio, vista previa "Así se ve", "Guardar".
- Errores: "Ese archivo pesa demasiado." · "Subí una imagen." (límites y formatos: los de hoy).

---

## 11. Cancelar por email (`68` a `71`)

Modelo formulario en tres pasos, con "Paso {n} de 3". Reemplaza lo dicho en el primer complemento.

| Paso | Contenido | Botón |
| --- | --- | --- |
| 1 | "¿De quién son los turnos?" · Email del cliente | Buscar turnos |
| 2 | "Tiene {n} turnos futuros" · email | Seguir / Volver |
| 3 | "Vas a cancelar {n} turnos" · Motivo (obligatorio) · "No se puede deshacer." | Cancelar {n} turnos / Volver |
| Resultado | "Listo." · "Cancelamos {a} turnos. {b} no se pudieron cancelar." · lista con estado | Volver al inicio |

- Sin turnos: "No tiene turnos futuros."
- Más de 50: en el paso 2, "Tiene {n}. Se cancelan 50 por vez."; en el resultado, "Quedan {m}." + "Seguir con los que quedan" (vuelve al paso 3).
- Sin motivo: "Escribí el motivo."
- Mientras cancela: "Cancelando…", sin poder tocar de nuevo.

---

## 14. Ficha del negocio en administración (`72`, `73`)

Título con píldora de estado (Activo en menta; Suspendido o Dado de baja en durazno). Tarjetas, en este orden:

1. **Datos:** nombre, dirección web, "Entrar como soporte".
2. **Facturación:** los campos actuales.
3. **Bot de Telegram:** los campos actuales.
4. **Acceso del dueño:** "Reenviar invitación" (solo si está pendiente), "Reiniciar segundo factor".
5. **Zona de peligro:** borde 3 px tinta. "Suspender negocio" o "Reactivar negocio", y "Dar de baja".

| Acción | Confirmación |
| --- | --- |
| Cambiar dirección web | ¿Cambiar la dirección? El enlace anterior puede dejar de andar. **(confirmar)** |
| Reenviar invitación | sin confirmación: "Invitación enviada." |
| Reiniciar segundo factor | ¿Reiniciar el segundo factor? Va a tener que configurarlo de nuevo. |
| Suspender | ¿Suspender {negocio}? Deja de funcionar hasta que lo reactives. |
| Reactivar | ¿Reactivar {negocio}? |
| Dar de baja (`73`) | escribir la dirección web del negocio para habilitar el botón |

Lo que pasa al suspender o dar de baja (reservas, datos, si se puede volver atrás) tiene que decirlo cada hoja según lo que la app hace **(confirmar)**.

---

## 15. Resto de administración (`74`, `75`)

Navegación en la barra tinta: Negocios, Auditoría, Avisos con fallas, Configuración. La actual, en amarillo.

- **Auditoría (`74`):** modelo lista con buscador y "Verificar integridad". Resultado fijo arriba: "Registro íntegro. Verificado hoy a las {hora}." (menta) o "El registro no coincide. Revisalo antes de seguir." (durazno) + el detalle que dé la app. Mientras: "Verificando…".
- **Avisos con fallas:** modelo lista: negocio, canal, motivo y fecha; acciones que ya existan en la ficha. Vacío: "Todo se está entregando."
- **Configuración:** modelo formulario.

**Entrar como soporte (`75`):** antes, "¿Entrar al panel de {negocio}?" · "Vas a ver y tocar sus datos." (+ "Queda registrado en la auditoría." si es así) · "Entrar" / "Volver".

Mientras dura, en todas las pantallas:

- Franja fija arriba, a rayas amarillo y tinta, con "SOPORTE · Estás dentro de {negocio}" y "Salir".
- Marco amarillo de 6 px alrededor de toda la ventana.
- Título de la pestaña: "SOPORTE · {negocio}".
- No se puede cerrar ni ocultar; queda por encima de hojas y velos; en celular es `sticky`.
- "Salir" termina el acceso y vuelve a la ficha. Si vence solo: "Se terminó el acceso de soporte."

---

## Anexo: qué cambia de lo anterior

| Tema | Ahora |
| --- | --- |
| Tarea de Hoy | "pedidos esperan tu OK" (turnos y cambios) |
| Menú Más | suma Packs |
| Disponibilidad | selector Horarios / Bloqueos |
| Color secundario | oculto |
| Cancelar por email | tres pasos |
| Barra de admin | cuatro secciones |
| "Cambios de horario pendientes" | resuelto en el punto 1; reemplaza la nota del primer complemento |

## Orden sugerido

1, 2, 3, 12 y 13; después 4 y 5; 6 a 11; 14 y 15.
