/**
 * Reloj del servidor: la diferencia entre la hora que dice el servidor (cabecera `Date` de sus respuestas) y la del
 * navegador. Con el reloj del navegador desfasado, el rango de fechas que la web pide queda fuera de la ventana que el
 * backend acepta y el error sería permanente; con esta diferencia, "hoy" es el de verdad.
 *
 * Vive solo en memoria del módulo (nada se guarda en el navegador) y es una diferencia, no una hora fija: sigue andando
 * con el paso del tiempo.
 *
 * Para que el navegador pueda leer `Date` en un pedido entre orígenes, el backend tiene que exponerla
 * (`Access-Control-Expose-Headers`); si no la expone, `headers.get("Date")` devuelve `null` y se usa el reloj del
 * navegador, como antes.
 */

/** Formato de fecha de HTTP (RFC 9110): `Tue, 22 Dec 2026 18:00:00 GMT`. Todo lo demás se descarta, no se interpreta. */
const FECHA_HTTP = /^[A-Z][a-z]{2}, \d{2} [A-Z][a-z]{2} \d{4} \d{2}:\d{2}:\d{2} GMT$/;

let diferenciaMs = 0;

/** Registra la cabecera `Date` de una respuesta. Una ausente o inválida se ignora y deja la última diferencia conocida. */
export function registrarFechaDelServidor(cabecera: string | null): void {
  if (cabecera === null || !FECHA_HTTP.test(cabecera)) return;
  const servidor = Date.parse(cabecera);
  if (Number.isNaN(servidor)) return;
  diferenciaMs = servidor - Date.now();
}

/** El instante actual según el servidor (el del navegador, corregido por la última diferencia conocida). */
export function ahoraDelServidor(): Date {
  return new Date(Date.now() + diferenciaMs);
}

/** Olvida la diferencia (los tests). */
export function reiniciarRelojDelServidor(): void {
  diferenciaMs = 0;
}
