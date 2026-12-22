import { ErrorApi, ErrorRed } from "../api/cliente";

/** Textos de error comunes a las pantallas que hablan con el servidor. */

/** Texto del tiempo de espera de un `Retry-After`: "30 segundos", "2 minutos". */
export function textoEspera(segundos: number): string {
  if (segundos < 60) return `${segundos} ${segundos === 1 ? "segundo" : "segundos"}`;
  const minutos = Math.ceil(segundos / 60);
  return `${minutos} ${minutos === 1 ? "minuto" : "minutos"}`;
}

const SIN_CONEXION = "No hay conexión con el servidor. Revisá tu internet e intentá de nuevo.";
const TIEMPO_AGOTADO = "El servidor tardó demasiado en responder. Intentá de nuevo.";
export const GENERICO = "Algo salió mal. Probá de nuevo en unos instantes.";

export function deRed(e: unknown): string | null {
  if (!(e instanceof ErrorRed)) return null;
  if (e.causa === "sin_conexion") return SIN_CONEXION;
  if (e.causa === "tiempo_agotado") return TIEMPO_AGOTADO;
  return GENERICO;
}

/** Espera pedida por el servidor, si la hay: " Probá de nuevo en 30 segundos." */
export function conEspera(base: string, e: ErrorApi): string {
  return e.reintentarEnSeg === null ? `${base} Probá de nuevo en unos instantes.` : `${base} Probá de nuevo en ${textoEspera(e.reintentarEnSeg)}.`;
}

/** Por qué no se pudo cerrar la sesión. */
export function mensajeAlCerrarSesion(e: unknown): string {
  const red = deRed(e);
  if (red !== null) return `No pudimos cerrar la sesión. ${red}`;
  if (e instanceof ErrorApi && e.estado === 503) return conEspera("No pudimos cerrar la sesión.", e);
  return "No pudimos cerrar la sesión. Probá de nuevo en unos instantes.";
}
