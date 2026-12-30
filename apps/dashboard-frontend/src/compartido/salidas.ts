/**
 * Las salidas de una pantalla con cambios sin guardar que no son un enlace: el botón o el gesto Atrás (y Adelante),
 * y las acciones del marco (cerrar sesión, cambiar de negocio). Quien tiene cambios anota cómo preguntar; quien va a
 * sacar a la persona de la pantalla pasa por `pedirSalida`.
 */

type Preguntar = (salir: () => void) => void;

const anotados: Preguntar[] = [];
/** Posición en el historial de la pantalla con cambios (la numera el enrutador en `history.state.idx`). */
let posicion: number | null = null;

function posicionActual(): number | null {
  const estado = window.history.state as { idx?: unknown } | null;
  return typeof estado?.idx === "number" ? estado.idx : null;
}

export const hayCambiosSinGuardar = (): boolean => anotados.length > 0;

/** Hace `salir` enseguida si no hay cambios; si los hay, pregunta antes. */
export function pedirSalida(salir: () => void): void {
  const preguntar = anotados[0];
  if (preguntar === undefined) salir();
  else preguntar(salir);
}

// El historial ya se movió cuando llega el aviso: se vuelve sobre los pasos, sin agregar ni borrar entradas, y el
// enrutador no llega a enterarse (este escucha en captura, antes que el suyo).
function alMoverse(e: PopStateEvent) {
  const destino = posicionActual();
  if (posicion === null || destino === null) return;
  e.stopImmediatePropagation();
  const salto = destino - posicion;
  if (salto === 0) return; // Es la vuelta que se pidió acá abajo.
  window.history.go(-salto);
  pedirSalida(() => {
    olvidarTodo();
    window.history.go(salto);
  });
}

function olvidarTodo() {
  anotados.length = 0;
  window.removeEventListener("popstate", alMoverse, true);
}

/** Anota que hay cambios; devuelve cómo darlos de baja. */
export function anotarCambios(preguntar: Preguntar): () => void {
  if (anotados.length === 0) {
    posicion = posicionActual();
    window.addEventListener("popstate", alMoverse, true);
  }
  anotados.push(preguntar);
  return () => {
    const i = anotados.indexOf(preguntar);
    if (i >= 0) anotados.splice(i, 1);
    if (anotados.length === 0) window.removeEventListener("popstate", alMoverse, true);
  };
}
