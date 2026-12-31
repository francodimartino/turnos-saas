import { solicitar } from "./cliente";
import type { Cancelacion, Movimiento } from "./turnos";
import type { HuecosParaMover } from "./negocios";
import type { Reserva } from "./reservas";
import type { Esquemas } from "./tipos";

/**
 * El enlace privado de un turno. El token es la única credencial y viaja siempre en el cuerpo de un `POST`: nunca en la
 * ruta ni en la query.
 */

export type TurnoDelEnlace = Esquemas["EnlaceTurnoOut"];

const ruta = (slug: string, accion = "") => `/negocios/${encodeURIComponent(slug)}/enlace-turno${accion}`;

export function verEnlace(slug: string, token: string, senal?: AbortSignal): Promise<TurnoDelEnlace> {
  return solicitar<TurnoDelEnlace>(ruta(slug), { metodo: "POST", cuerpo: { token }, senal });
}

/** "Confirmo": anota que la persona va a asistir. Repetirlo no cambia nada. */
export function confirmarAsistencia(slug: string, token: string, senal?: AbortSignal): Promise<TurnoDelEnlace> {
  return solicitar<TurnoDelEnlace>(ruta(slug, "/confirmar"), { metodo: "POST", cuerpo: { token }, senal });
}

/** Cancela el turno; desde ahí el enlace deja de servir, así que el código del comprobante es el de esta respuesta. */
export function cancelarPorEnlace(slug: string, token: string, senal?: AbortSignal): Promise<Cancelacion> {
  return solicitar<Cancelacion>(ruta(slug, "/cancelar"), { metodo: "POST", cuerpo: { token }, senal });
}

export function horariosDelEnlace(slug: string, token: string, rango: { desde: string; hasta: string }, senal?: AbortSignal): Promise<HuecosParaMover> {
  return solicitar<HuecosParaMover>(ruta(slug, "/horarios"), { metodo: "POST", cuerpo: { token, desde: rango.desde, hasta: rango.hasta }, senal });
}

export function moverPorEnlace(slug: string, token: string, inicio: string, senal?: AbortSignal): Promise<Movimiento> {
  return solicitar<Movimiento>(ruta(slug, "/mover"), { metodo: "POST", cuerpo: { token, inicio }, senal });
}

export type HuecoOfrecido = Esquemas["HuecoOfrecidoOut"];
export type TomarHueco = Esquemas["TomarHuecoIn"];

const rutaDelHueco = (slug: string, accion = "") => `/negocios/${encodeURIComponent(slug)}/aviso-hueco${accion}`;

/** Lo que ofrece el enlace de un aviso de hueco. Sin sesión y sin escribir nada. */
export function verHueco(slug: string, token: string, senal?: AbortSignal): Promise<HuecoOfrecido> {
  return solicitar<HuecoOfrecido>(rutaDelHueco(slug), { metodo: "POST", cuerpo: { token }, senal });
}

/** Toma el hueco (crea el turno). Exige la sesión de la misma persona que se anotó en la lista de espera. */
export function tomarHueco(slug: string, pedido: TomarHueco, senal?: AbortSignal): Promise<Reserva> {
  return solicitar<Reserva>(rutaDelHueco(slug, "/confirmar"), { metodo: "POST", cuerpo: pedido, senal });
}
