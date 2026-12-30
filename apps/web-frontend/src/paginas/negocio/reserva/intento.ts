/**
 * Intento de reserva: la clave de idempotencia (`Idempotency-Key`) con la que se pide un turno.
 *
 * Mientras el pedido no cambia (mismo servicio, horario, profesional y datos) un reintento tras un corte usa la misma
 * clave y el servidor devuelve el turno ya creado en vez de crear otro. Si algo cambia o el intento terminó, la clave es
 * nueva. Vive solo en memoria.
 */

export interface IntentoDeReserva {
  /** Resumen del pedido: si cambia, el intento ya no corresponde. */
  huella: string;
  /** UUID que viaja en `Idempotency-Key`. */
  clave: string;
}

export interface DatosDelPedido {
  servicioId: string;
  inicio: string;
  /** `null` con "cualquiera". */
  profesional: string | null;
  nombre: string | null;
  telefono: string | null;
  aceptaPolitica: boolean;
}

/** Un UUID v4. Sin `randomUUID` (páginas fuera de un contexto seguro) se arma con `getRandomValues`. */
export function claveNueva(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = ((b[6] ?? 0) & 0x0f) | 0x40;
  b[8] = ((b[8] ?? 0) & 0x3f) | 0x80;
  const h = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

export function huellaDelPedido(p: DatosDelPedido): string {
  return JSON.stringify([p.servicioId, p.inicio, p.profesional, p.nombre, p.telefono, p.aceptaPolitica]);
}

/** El intento vigente si el pedido es el mismo; si no, uno nuevo con otra clave. */
export function intentoPara(previo: IntentoDeReserva | null, huella: string): IntentoDeReserva {
  if (previo !== null && previo.huella === huella) return previo;
  return { huella, clave: claveNueva() };
}

/** Guarda el intento en curso entre pantallas: sobrevive a volver a elegir el horario. Solo memoria, nunca almacenamiento. */
export class AlmacenDeIntento {
  private actual: IntentoDeReserva | null = null;

  /** La clave para este pedido: la vigente si es el mismo, una nueva si no. */
  para(huella: string): string {
    this.actual = intentoPara(this.actual, huella);
    return this.actual.clave;
  }

  /** El intento terminó (turno creado) o ya no sirve: el próximo pedido empieza con una clave nueva. */
  olvidar(): void {
    this.actual = null;
  }
}
