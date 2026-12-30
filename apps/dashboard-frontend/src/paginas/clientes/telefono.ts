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
