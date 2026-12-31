import { ZONA_HORARIA } from "./formato";

const MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

export interface DiaDeCalendario {
  anio: number;
  mes: number;
  dia: number;
}

/** El día de calendario en el local. Una fecha sin hora ("2026-12-09") ya viene en esa zona y se toma tal cual. */
export function diaDeCalendario(valor: string | Date): DiaDeCalendario {
  const texto =
    typeof valor === "string" && /^\d{4}-\d{2}-\d{2}$/.test(valor)
      ? valor
      : new Intl.DateTimeFormat("en-CA", { timeZone: ZONA_HORARIA }).format(new Date(valor));
  const [anio = 0, mes = 1, dia = 1] = texto.split("-").map(Number);
  return { anio, mes, dia };
}

/** "9 dic"; con el año si no es el actual. */
export function fechaCorta(valor: string, hoy: Date = new Date()): string {
  const d = diaDeCalendario(valor);
  const base = `${d.dia} ${MESES[d.mes - 1]}`;
  return d.anio === diaDeCalendario(hoy).anio ? base : `${base} ${d.anio}`;
}
