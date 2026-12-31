import { ErrorApi, ErrorRed } from "../api/cliente";
import { describirInstante, fechaEnZona, fechaLarga, horaEnZona, instanteDe, numeroDeDia } from "./horarios/fechas";

/** Lo que comparten las pantallas donde la persona cambia sus turnos o sus datos. */

/**
 * La respuesta no dice si el pedido se hizo: se cortó la red, no contestó a tiempo o el servidor falló a mitad de
 * camino. Ante esto no se afirma que no se hizo: se relee el estado.
 */
export function resultadoIncierto(e: unknown): boolean {
  return e instanceof ErrorRed || (e instanceof ErrorApi && e.estado >= 500);
}

/** Texto del tope de movimientos: dice cuál se alcanzó (el del turno o el de la persona) si el servidor lo informó. */
export function textoDemasiadosCambios(motivo: string | null): string {
  if (motivo === "turno") return "Este turno ya se movió el máximo de veces permitido. Para cambiarlo, comunicate con el negocio.";
  if (motivo === "cliente") return "Llegaste al máximo de cambios de horario permitidos para tus turnos. Para cambiar este, comunicate con el negocio.";
  return "Llegaste al máximo de cambios de horario permitidos. Para cambiar este turno, comunicate con el negocio.";
}

/** "viernes 18 de diciembre, 10:00 hs"; vacío si el texto no es una fecha. */
export function descripcion(inicio: string, zona: string): string {
  const instante = instanteDe(inicio);
  return instante === null ? "" : describirInstante(instante, zona);
}

/** "Miércoles 30 a las 15:00.": de qué turno se habla al confirmar la cancelación. */
export function cuandoEs(inicio: string, zona: string): string {
  const instante = instanteDe(inicio);
  if (instante === null) return "";
  const fecha = fechaEnZona(instante, zona);
  const [dia = ""] = fechaLarga(fecha).split(/[ ,]+/);
  return `${dia.replace(/^./, (c) => c.toUpperCase())} ${numeroDeDia(fecha)} a las ${horaEnZona(instante, zona)}.`;
}
