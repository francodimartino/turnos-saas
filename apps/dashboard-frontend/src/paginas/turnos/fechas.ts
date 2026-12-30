import { formatearFechaHora, isoALocal, localAIso } from "../../compartido/formato";

/** Los "días" son textos AAAA-MM-DD del calendario de Buenos Aires; la aritmética se hace en UTC para no depender del equipo. */
export type Vista = "dia" | "semana";

export function hoy(): string {
  return isoALocal(new Date().toISOString()).slice(0, 10);
}

export function sumarDias(dia: string, n: number): string {
  const d = new Date(`${dia}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

/** Lunes de la semana del día dado. */
export function inicioSemana(dia: string): string {
  const diaSemana = (new Date(`${dia}T00:00:00Z`).getUTCDay() + 6) % 7;
  return sumarDias(dia, -diaSemana);
}

/** Rango consultado: de las 00:00 del primer día a las 00:00 del día siguiente al último (hora de Buenos Aires). */
export function rango(dia: string, vista: Vista): { desde: string; hasta: string; dias: string[] } {
  const primero = vista === "dia" ? dia : inicioSemana(dia);
  const cantidad = vista === "dia" ? 1 : 7;
  const dias = Array.from({ length: cantidad }, (_, i) => sumarDias(primero, i));
  return { desde: localAIso(`${primero}T00:00`), hasta: localAIso(`${sumarDias(primero, cantidad)}T00:00`), dias };
}

export function diaDe(iso: string): string {
  return isoALocal(iso).slice(0, 10);
}

export function horaDe(iso: string): string {
  return isoALocal(iso).slice(11, 16);
}

function formatoDia(dia: string, opciones: Intl.DateTimeFormatOptions): string {
  return new Intl.DateTimeFormat("es-AR", { ...opciones, timeZone: "UTC" }).format(new Date(`${dia}T00:00:00Z`));
}

/** 0 = domingo ... 6 = sábado, como las reglas de disponibilidad. */
export function diaDeSemana(dia: string): number {
  return new Date(`${dia}T00:00:00Z`).getUTCDay();
}

export function numeroDeDia(dia: string): number {
  return Number(dia.slice(8, 10));
}

const conMayuscula = (texto: string) => texto.charAt(0).toUpperCase() + texto.slice(1);

/** "Miércoles 30" (título de la agenda). */
export function tituloDia(dia: string): string {
  return `${conMayuscula(formatoDia(dia, { weekday: "long" }))} ${numeroDeDia(dia)}`;
}

/** "mié 30" (dentro de una frase o de una fila). */
export function diaCorto(dia: string): string {
  return `${formatoDia(dia, { weekday: "short" }).replace(".", "")} ${numeroDeDia(dia)}`;
}

/** "Mié 30" (encabezado de columna y fila de la semana). */
export function diaDeColumna(dia: string): string {
  return conMayuscula(diaCorto(dia));
}

/** "mié 30 · 10:00" */
export function diaYHora(iso: string): string {
  return `${diaCorto(diaDe(iso))} · ${horaDe(iso)}`;
}

/** "hoy a las 09:30", "mañana a las 09:00" o "el jue 31 a las 09:00". */
export function cuando(iso: string, ahora: number = Date.now()): string {
  const dia = diaDe(iso);
  const actual = diaDe(new Date(ahora).toISOString());
  const nombre = dia === actual ? "hoy" : dia === sumarDias(actual, 1) ? "mañana" : `el ${diaCorto(dia)}`;
  return `${nombre} a las ${horaDe(iso)}`;
}

/** Minutos desde las 00:00 de `dia` (hora de Buenos Aires); puede ser negativo o pasar de 24 h. */
export function minutosDelDia(dia: string, iso: string): number {
  return (Date.parse(iso) - Date.parse(localAIso(`${dia}T00:00`))) / 60_000;
}

/** "08/10/2026 10:00 a 10:30" (hora de Buenos Aires); el cierre repite el día solo si es otro. */
export function rangoLegible(inicio: string, fin: string): string {
  const cierre = diaDe(inicio) === diaDe(fin) ? horaDe(fin) : formatearFechaHora(fin);
  return `${formatearFechaHora(inicio)} a ${cierre}`;
}

interface CambioDeTurno {
  starts_at_propuesto: string | null;
  start_at: string;
  cambio_pendiente_expira_at: string | null;
}

/**
 * El cambio ya no se puede aprobar (solo rechazar): venció, el horario propuesto ya pasó o el turno original ya empezó.
 * Es la misma regla del servidor, que vuelve a verificarla.
 */
export function cambioVencido(t: CambioDeTurno, ahora: number = Date.now()): boolean {
  if (t.starts_at_propuesto === null) return false;
  const vencimiento = t.cambio_pendiente_expira_at === null ? ahora : Date.parse(t.cambio_pendiente_expira_at);
  return vencimiento <= ahora || Math.min(Date.parse(t.starts_at_propuesto), Date.parse(t.start_at)) <= ahora;
}
