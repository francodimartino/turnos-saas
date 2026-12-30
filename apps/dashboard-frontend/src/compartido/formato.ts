/** Zona horaria en la que se muestran y cargan fechas del local. Argentina no tiene horario de verano (UTC-3). */
export const ZONA_HORARIA = "America/Argentina/Buenos_Aires";
const DESFASE_MS = 3 * 60 * 60 * 1000;

export function formatearDinero(valor: string | number): string {
  const n = Number(valor);
  if (Number.isNaN(n)) return String(valor);
  return new Intl.NumberFormat("es-AR", { style: "currency", currency: "ARS" }).format(n);
}

export function formatearFechaHora(iso: string): string {
  return new Intl.DateTimeFormat("es-AR", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone: ZONA_HORARIA,
  }).format(
    new Date(iso),
  );
}

/** Valor de un `<input type="datetime-local">` ("AAAA-MM-DDTHH:mm", hora de Buenos Aires) a ISO con zona. */
export function localAIso(valor: string): string {
  return `${valor}:00-03:00`;
}

/** ISO con zona a valor de `<input type="datetime-local">` en hora de Buenos Aires. */
export function isoALocal(iso: string): string {
  return new Date(new Date(iso).getTime() - DESFASE_MS).toISOString().slice(0, 16);
}

export function horaCorta(hora: string): string {
  return hora.slice(0, 5);
}

/** Códigos de área argentinos de tres cifras; el 11 es el de dos y el resto tiene cuatro. */
const AREAS_DE_TRES = new Set(
  (
    "220 221 223 230 236 237 249 260 261 263 264 266 280 291 294 297 298 299 336 341 342 343 345 348 351 353 358 " +
    "362 364 370 376 379 380 381 383 385 387 388"
  ).split(" "),
);

/**
 * Teléfono para mostrar ("+54 9 11 5550-0101"). Solo cambia lo que se ve: un número de otro país, o uno que no tenga
 * la forma argentina completa, se muestra tal cual está guardado.
 */
export function formatearTelefono(telefono: string): string {
  const partes = /^\+54(9?)([1-9]\d{9})$/.exec(telefono);
  if (!partes) return telefono;
  const [, movil, numero = ""] = partes;
  const largoArea = numero.startsWith("11") ? 2 : AREAS_DE_TRES.has(numero.slice(0, 3)) ? 3 : 4;
  const abonado = numero.slice(largoArea);
  return `+54 ${movil ? "9 " : ""}${numero.slice(0, largoArea)} ${abonado.slice(0, -4)}-${abonado.slice(-4)}`;
}

/** Lo que se busca: si es un teléfono escrito como se muestra, sin espacios ni guiones, como está guardado. */
export function textoDeBusqueda(escrito: string): string {
  return /^[+\d\s()-]*\d[+\d\s()-]*$/.test(escrito) ? escrito.replace(/[\s()-]/g, "") : escrito;
}
