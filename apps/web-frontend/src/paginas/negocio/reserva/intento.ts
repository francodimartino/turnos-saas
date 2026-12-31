/**
 * Intento de reserva: la clave de idempotencia (`Idempotency-Key`) con la que se pide un turno.
 *
 * Mientras el pedido no cambia (mismo servicio, horario, profesional y datos) un reintento tras un corte usa la misma
 * clave y el servidor devuelve el turno ya creado en vez de crear otro. Si algo cambia o el intento terminó, la clave es
 * nueva. Vive solo en memoria. Si un pedido quedó sin respuesta, además sobrevive a salir a "Mis turnos" para ver cómo
 * quedó, hasta que cambie la persona.
 */

import { alCambiarDeSesion } from "../../../api/sesion";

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

interface SinRespuesta {
  intento: IntentoDeReserva;
  pedido: DatosDelPedido;
  /** Con qué email se había ingresado en esta pestaña; `null` si no se sabe. */
  de: string | null;
}

const sinRespuesta = new Map<string, SinRespuesta>();
const ingresos = new Map<string, string>();

alCambiarDeSesion((slug, email) => {
  if (email === null) ingresos.delete(slug);
  else ingresos.set(slug, email);
  if (email === null || sinRespuesta.get(slug)?.de !== email) sinRespuesta.delete(slug);
});

/** Borra lo que quedó en memoria entre pantallas (las pruebas lo usan para no arrastrarlo de una a otra). */
export function reiniciarIntentos(): void {
  sinRespuesta.clear();
  ingresos.clear();
}

/** Guarda el intento en curso entre pantallas: sobrevive a volver a elegir el horario. Solo memoria, nunca almacenamiento. */
export class AlmacenDeIntento {
  private actual: IntentoDeReserva | null = null;
  private readonly slug: string | undefined;

  /** Sin `slug`, un intento sin respuesta no sobrevive a este almacén. */
  constructor(slug?: string) {
    this.slug = slug;
  }

  private pendiente(): SinRespuesta | undefined {
    return this.slug === undefined ? undefined : sinRespuesta.get(this.slug);
  }

  /**
   * El pedido a mandar. Si este mismo turno quedó sin respuesta y ahora se confirma sin volver a escribir los datos (ya con
   * sesión, de vuelta de "Mis turnos"), va el mismo pedido de entonces: con otro cuerpo el servidor no lo reconocería.
   */
  completar(pedido: DatosDelPedido): DatosDelPedido {
    const previo = this.pendiente()?.pedido;
    if (previo === undefined || pedido.nombre !== null || pedido.telefono !== null) return pedido;
    const mismoTurno = previo.servicioId === pedido.servicioId && previo.inicio === pedido.inicio && previo.profesional === pedido.profesional;
    return mismoTurno ? previo : pedido;
  }

  /** La clave para este pedido: la vigente si es el mismo, una nueva si no. */
  para(huella: string): string {
    const previo = this.actual?.huella === huella ? this.actual : (this.pendiente()?.intento ?? null);
    this.actual = intentoPara(previo, huella);
    return this.actual.clave;
  }

  /** No se sabe si el turno se creó: se recuerda con qué clave y qué cuerpo se pidió. */
  quedoSinRespuesta(pedido: DatosDelPedido): void {
    if (this.slug !== undefined && this.actual !== null) sinRespuesta.set(this.slug, { intento: this.actual, pedido, de: ingresos.get(this.slug) ?? null });
  }

  /** El intento terminó (turno creado) o ya no sirve: el próximo pedido empieza con una clave nueva. */
  olvidar(): void {
    this.actual = null;
    if (this.slug !== undefined) sinRespuesta.delete(this.slug);
  }
}
