/**
 * Intento de reserva: la clave de idempotencia (`Idempotency-Key`) con la que se pide un turno.
 *
 * Mientras el pedido no cambia (mismo servicio, horario, profesionales y datos) un reintento tras un corte usa la misma
 * clave y el servidor devuelve el turno ya creado en vez de crear otro. Si algo cambia o el intento terminó, la clave es
 * nueva. Vive solo en memoria.
 */

export interface IntentoDeReserva {
  /** Resumen del pedido: si cambia, el intento ya no corresponde. */
  huella: string;
  /** UUID que viaja en `Idempotency-Key`. */
  clave: string;
  /** Profesional (entre los candidatos del horario) al que va este intento. */
  indice: number;
}

export interface DatosDelPedido {
  servicioId: string;
  inicio: string;
  profesionales: readonly string[];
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
  return JSON.stringify([p.servicioId, p.inicio, p.profesionales, p.nombre, p.telefono, p.aceptaPolitica]);
}

/** El intento vigente si el pedido es el mismo; si no, uno nuevo con otra clave y desde el primer candidato. */
export function intentoPara(previo: IntentoDeReserva | null, huella: string): IntentoDeReserva {
  if (previo !== null && previo.huella === huella) return previo;
  return { huella, clave: claveNueva(), indice: 0 };
}

/** Pasa al siguiente profesional: es otro pedido, así que lleva otra clave. */
export function siguienteCandidato(previo: IntentoDeReserva): IntentoDeReserva {
  return { huella: previo.huella, clave: claveNueva(), indice: previo.indice + 1 };
}

/** Guarda el intento en curso entre pantallas: sobrevive a volver a elegir el horario. Solo memoria, nunca almacenamiento. */
export class AlmacenDeIntento {
  private actual: IntentoDeReserva | null = null;

  /** El intento para este pedido: el vigente si es el mismo, uno nuevo si no. */
  para(huella: string): IntentoDeReserva {
    this.actual = intentoPara(this.actual, huella);
    return this.actual;
  }

  /** Pasa al siguiente profesional (otra clave). */
  avanzar(): IntentoDeReserva | null {
    if (this.actual !== null) this.actual = siguienteCandidato(this.actual);
    return this.actual;
  }

  /** El intento terminó (turno creado) o ya no sirve: el próximo pedido empieza con una clave nueva. */
  olvidar(): void {
    this.actual = null;
  }
}
