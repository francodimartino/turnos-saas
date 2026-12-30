# Agendemos: complemento 3

30 dic 2026. Corrige el punto 15 del complemento 2 para que coincida con la app. **Si chocan, manda este.** Mismas reglas comunes y modelos. Imágenes en `img/` (390 y 1366 px), con datos de ejemplo. No agrega funciones.

**Antes de copiar:** borrá `img/75-soporte-390.png` y `img/75-soporte-1366.png`, que ya no valen. Las imágenes 72, 73 y 74 se reemplazan.

## Barra de administración

Tres secciones: **Negocios, Avisos con fallas, Configuración.** La actual va en amarillo. Se saca "Auditoría". En la ficha, la auditoría y la consulta de soporte, "Negocios" queda marcada.

## Ficha del negocio (`72`, `73`)

Orden de tarjetas: Datos, **Soporte y registro**, Facturación, Bot de Telegram, Acceso del dueño, Zona de peligro. Se saca el botón "Entrar como soporte".

"Soporte y registro" tiene dos filas tocables, modelo lista:

| Fila | Segunda línea | Abre |
| --- | --- | --- |
| Consulta de soporte | Ver sus datos, sin cambiar nada | motivo (`75`) |
| Auditoría | Lo que pasó en este negocio | registro (`74`) |

La hoja de baja (`73`) no cambia.

## Auditoría de un negocio (`74`)

"‹ {negocio}", título "Auditoría", "Verificar integridad" **(confirmar que está en esta pantalla)** y la lista. Sin buscador.

- Fila: acción; "{quién} · {fecha y hora}" y, si fue una consulta, "· Motivo: {motivo}". Los nombres de las acciones son los que ya da la app. Las filas no se tocan.
- Verificando: "Verificando…"
- Bien (menta): "Registro íntegro. Verificado hoy a las {hora}."
- Mal (durazno): "El registro no coincide. Revisalo antes de seguir."
- Vacío: "Todavía no hay nada registrado."
- Error: "No pudimos cargar la auditoría." · "Reintentar"

## Consulta de soporte: el motivo (`75`)

- "‹ {negocio}"
- Título: **Consulta de soporte**
- Texto: "Vas a ver los datos de {negocio}, sin poder cambiar nada. Cada consulta queda en la auditoría con este motivo."
- Campo "Motivo", área de 110 px, con "Obligatorio."
- Botón: **Ver datos**. Al tocar abre Turnos. Mientras: "Abriendo…"
- Sin motivo: "Escribí el motivo."

Reemplaza la hoja "¿Entrar al panel de {negocio}?".

## Las cinco listas (`76` a `80`)

Siguen dentro de administración: barra tinta, franja, título, selector y lista.

**Franja sí, marco no.** No hay un estado "adentro" del que salir, así que se quitan el marco, las rayas y "Salir". Queda una franja amarilla lisa, borde inferior 3 px tinta, `sticky`, para que se sepa de quién son los datos:

- "**Solo lectura · {negocio}**"
- "Motivo: {motivo}" (una línea, con puntos suspensivos)
- "Volver a la ficha" (solo navega)

Título de la pestaña: "Consulta · {negocio}".

**Selector:** Turnos · Clientes · Servicios · Profesionales · Packs. El título es el de la lista elegida.

| Lista | Fila | A la derecha | Vacío |
| --- | --- | --- | --- |
| Turnos (`76`) | día · hora · cliente / servicio con profesional | estado | No hay turnos. |
| Clientes (`77`) | nombre / teléfono · email | | No hay clientes. |
| Servicios (`78`) | nombre / duración · precio | | No hay servicios. |
| Profesionales (`79`) | nombre / servicios que hace | | No hay profesionales. |
| Packs (`80`) | cliente / servicio · usadas | vencimiento o "Agotado" | No hay packs. |

- **Solo lectura:** filas sin "›", sin hover ni clic. Sin botones de crear, editar, borrar, buscar ni exportar.
- **Columnas:** las de la tabla son las que propongo. Se muestran solo los datos que la app ya devuelve; no agregar ninguno **(confirmar)**.
- Paginado: "Anteriores" y "Siguientes" solo si la app ya pagina.
- Cargando: bloques color línea. Error: "No pudimos cargar esta lista." · "Reintentar".
- Si se recarga la página y el motivo se pierde, vuelve a `75` **(confirmar)**.
