import { diaDe, etiquetaDia, horaDe, sumarDias } from "../../compartido/turnos/fechas";

const HORA_MS = 60 * 60 * 1000;
/** Con menos de este margen para resolver, el vencimiento se destaca. */
const MARGEN_URGENTE_MS = 4 * HORA_MS;

export interface Vencimiento {
  texto: string;
  urgente: boolean;
}

/** Cuánto queda para resolver algo pendiente; `null` si no tiene vencimiento. */
export function vencimiento(iso: string | null, ahora: number): Vencimiento | null {
  if (iso === null) return null;
  const resta = Date.parse(iso) - ahora;
  if (resta <= 0) return { texto: "Vencido", urgente: true };
  const minutos = Math.max(1, Math.floor(resta / 60_000));
  const horas = Math.floor(minutos / 60);
  let cuanto: string;
  if (horas >= 48) cuanto = `${Math.floor(horas / 24)} días`;
  else if (horas >= 6) cuanto = `${horas} h`;
  else if (horas === 0) cuanto = `${minutos} min`;
  else cuanto = minutos % 60 === 0 ? `${horas} h` : `${horas} h ${minutos % 60} min`;
  return { texto: `Vence en ${cuanto}`, urgente: resta < MARGEN_URGENTE_MS };
}

/** "hoy 16:30", "mañana 10:00" o "jueves, 31 de diciembre, 16:00", en hora de Buenos Aires. */
export function cuando(iso: string, hoy: string): string {
  const dia = diaDe(iso);
  if (dia === hoy) return `hoy ${horaDe(iso)}`;
  if (dia === sumarDias(hoy, 1)) return `mañana ${horaDe(iso)}`;
  return `${etiquetaDia(dia)}, ${horaDe(iso)}`;
}
