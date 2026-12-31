import { ErrorApi, ErrorRed } from "../../../api/cliente";
import { fechaEnZona, fechaLarga, horaEnZona, sumarDias } from "../../../compartido/horarios/fechas";
import { conEspera, textoEspera } from "../../../compartido/mensajesDeError";

/** Textos y cuentas de la pantalla del enlace privado de un turno. */

export type AccionDelEnlace = "confirmar" | "cancelar" | "cambiar";

export function esEnlaceInvalido(e: unknown): boolean {
  return e instanceof ErrorApi && e.codigo === "enlace_no_disponible";
}

/** Por qué no se pudo mostrar el turno. */
export function mensajeAlVerElTurno(e: unknown, que = "tu turno"): string {
  if (e instanceof ErrorRed && e.causa === "sin_conexion") return "Sin conexión. Revisá internet y probá de nuevo.";
  if (e instanceof ErrorApi && e.codigo === "demasiados_intentos") {
    const espera = e.reintentarEnSeg === null ? "en un rato" : `en ${textoEspera(e.reintentarEnSeg)}`;
    return `Probaste muchas veces. Probá de nuevo ${espera}.`;
  }
  if (e instanceof ErrorApi && e.estado === 503) return conEspera("El servicio no está disponible en este momento.", e);
  return `No pudimos cargar ${que}. Probá de nuevo en unos instantes.`;
}

const SIN_CONFIRMAR: Record<AccionDelEnlace, string> = {
  confirmar: "No pudimos confirmar si quedó anotado que venís.",
  cancelar: "No pudimos confirmar si se canceló.",
  cambiar: "No pudimos confirmar si se cambió.",
};

/** El pedido pudo haberse hecho o no: se dice que no se sabe, nunca que no se hizo. */
export function sinConfirmar(accion: AccionDelEnlace): string {
  return SIN_CONFIRMAR[accion];
}

/** "las 13:00 de hoy", "las 13:00 de mañana" o "las 13:00 del viernes 1 de enero", en el reloj del negocio. */
export function hastaCuando(limite: Date, ahora: Date, zona: string): string {
  const dia = fechaEnZona(limite, zona);
  const hoy = fechaEnZona(ahora, zona);
  const hora = `las ${horaEnZona(limite, zona)}`;
  if (dia === hoy) return `${hora} de hoy`;
  if (dia === sumarDias(hoy, 1)) return `${hora} de mañana`;
  return `${hora} del ${fechaLarga(dia)}`;
}

export function esHuecoNoDisponible(e: unknown): boolean {
  return e instanceof ErrorApi && e.codigo === "hueco_no_disponible";
}
