/**
 * El negocio con el que opera ESTA pestaña. Viaja en `X-Negocio-Id` con cada pedido (lo pone `cliente.ts`) y el
 * backend confirma en vivo que la cuenta pertenece a él: acá solo se recuerda cuál eligió la persona.
 *
 * Se guarda en `sessionStorage`: sobrevive a recargar y no se comparte entre pestañas, así dos pestañas con negocios
 * distintos no se pisan. Es el único dato que se guarda ahí.
 */
const CLAVE = "negocio-activo";

/** Respaldo para navegadores que bloquean el almacenamiento. */
let enMemoria: string | null = null;
let cambios = 0;

export function negocioActivo(): string | null {
  try {
    return window.sessionStorage.getItem(CLAVE);
  } catch {
    return enMemoria;
  }
}

function guardar(id: string | null): void {
  if (id !== negocioActivo()) cambios += 1;
  enMemoria = id;
  try {
    if (id === null) window.sessionStorage.removeItem(CLAVE);
    else window.sessionStorage.setItem(CLAVE, id);
  } catch {
    // Sin almacenamiento, vale lo que está en memoria.
  }
}

export function fijarNegocio(id: string): void {
  guardar(id);
}

export function olvidarNegocio(): void {
  guardar(null);
}

/** Cambia cada vez que la pestaña pasa a otro negocio: quien tiene una acción pendiente no la repite en otro. */
export function contarCambiosDeNegocio(): number {
  return cambios;
}
