/**
 * Fechas y horas en la zona horaria del negocio, nunca la del navegador: una persona en otra zona ve el mismo horario
 * que el negocio (un turno a las 10:00 de Rosario es "10:00" en cualquier lado).
 */

export const ZONA_POR_DEFECTO = "America/Argentina/Buenos_Aires";

/** La zona que informó el backend si el navegador la conoce; si no, la de Argentina. */
export function zonaValida(zona: string): string {
  try {
    new Intl.DateTimeFormat("es-AR", { timeZone: zona });
    return zona;
  } catch {
    return ZONA_POR_DEFECTO;
  }
}

function partes(instante: Date, zona: string, opciones: Intl.DateTimeFormatOptions): Record<string, string> {
  const resultado: Record<string, string> = {};
  for (const p of new Intl.DateTimeFormat("es-AR", { timeZone: zona, ...opciones }).formatToParts(instante)) {
    resultado[p.type] = p.value;
  }
  return resultado;
}

/** Día del calendario del negocio (`AAAA-MM-DD`) en el que cae `instante`. */
export function fechaEnZona(instante: Date, zona: string): string {
  const p = partes(instante, zona, { year: "numeric", month: "2-digit", day: "2-digit" });
  return `${p["year"]}-${p["month"]}-${p["day"]}`;
}

/** Hora del reloj del negocio (`HH:mm`, 24 horas) a la que cae `instante`. */
export function horaEnZona(instante: Date, zona: string): string {
  const p = partes(instante, zona, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  return `${p["hour"]}:${p["minute"]}`;
}

function aUtc(fecha: string): Date {
  const [a = 0, m = 1, d = 1] = fecha.split("-").map(Number);
  return new Date(Date.UTC(a, m - 1, d));
}

/** Suma días al calendario (`AAAA-MM-DD`), sin pasar por ninguna zona horaria. */
export function sumarDias(fecha: string, dias: number): string {
  const f = aUtc(fecha);
  f.setUTCDate(f.getUTCDate() + dias);
  return f.toISOString().slice(0, 10);
}

/** Cantidad de días del calendario de `desde` a `hasta` (negativa si `hasta` es anterior). */
export function diasEntre(desde: string, hasta: string): number {
  return Math.round((aUtc(hasta).getTime() - aUtc(desde).getTime()) / 86_400_000);
}

/** Milisegundos hasta que empieza el próximo día del calendario del negocio. */
export function msHastaMedianoche(ahora: Date, zona: string): number {
  const p = partes(ahora, zona, { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
  const transcurridos = (Number(p["hour"]) * 60 + Number(p["minute"])) * 60 + Number(p["second"]);
  return (24 * 3600 - transcurridos) * 1000 - ahora.getMilliseconds();
}

const FORMATO_UTC = { timeZone: "UTC" } as const;

/** "mié", "jue"... del día del calendario. */
export function diaCorto(fecha: string): string {
  return new Intl.DateTimeFormat("es-AR", { ...FORMATO_UTC, weekday: "short" }).format(aUtc(fecha)).replace(".", "");
}

/** "dic", "ene"... */
export function mesCorto(fecha: string): string {
  return new Intl.DateTimeFormat("es-AR", { ...FORMATO_UTC, month: "short" }).format(aUtc(fecha)).replace(".", "");
}

export function numeroDeDia(fecha: string): string {
  return String(aUtc(fecha).getUTCDate());
}

/** "miércoles 18 de diciembre". */
export function fechaLarga(fecha: string): string {
  const p = partes(aUtc(fecha), "UTC", { weekday: "long", day: "numeric", month: "long" });
  return `${p["weekday"]} ${p["day"]} de ${p["month"]}`;
}

/** Instante de un horario del backend; `null` si no es una fecha válida. */
export function instanteDe(texto: string): Date | null {
  const instante = new Date(texto);
  return Number.isNaN(instante.getTime()) ? null : instante;
}

/** "3 de noviembre de 2026": el día del instante en el calendario del negocio, con el año. */
export function fechaConAnio(instante: Date, zona: string): string {
  const p = partes(instante, zona, { day: "numeric", month: "long", year: "numeric" });
  return `${p["day"]} de ${p["month"]} de ${p["year"]}`;
}

/** "viernes 18 de diciembre, 10:00 hs": el instante en el calendario y el reloj del negocio. */
export function describirInstante(instante: Date, zona: string): string {
  return `${fechaLarga(fechaEnZona(instante, zona))}, ${horaEnZona(instante, zona)} hs`;
}
