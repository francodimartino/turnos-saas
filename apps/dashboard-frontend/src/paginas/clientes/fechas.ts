import { ZONA_HORARIA } from "../../compartido/formato";

const DIAS = ["dom", "lun", "mar", "mié", "jue", "vie", "sáb"];
const MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
const DIA_MS = 24 * 60 * 60 * 1000;

interface Dia {
  anio: number;
  mes: number;
  dia: number;
}

/** El día de calendario en el local. Una fecha sin hora ("2026-12-09") ya viene en esa zona y se toma tal cual. */
function diaDe(valor: string | Date): Dia {
  const texto =
    typeof valor === "string" && /^\d{4}-\d{2}-\d{2}$/.test(valor)
      ? valor
      : new Intl.DateTimeFormat("en-CA", { timeZone: ZONA_HORARIA }).format(new Date(valor));
  const [anio = 0, mes = 1, dia = 1] = texto.split("-").map(Number);
  return { anio, mes, dia };
}

const enUtc = ({ anio, mes, dia }: Dia) => Date.UTC(anio, mes - 1, dia);
const diaSemana = (d: Dia) => DIAS[new Date(enUtc(d)).getUTCDay()] ?? "";

/** "9 dic"; con el año si no es el actual. */
export function fechaCorta(valor: string, hoy: Date = new Date()): string {
  const d = diaDe(valor);
  const base = `${d.dia} ${MESES[d.mes - 1]}`;
  return d.anio === diaDe(hoy).anio ? base : `${base} ${d.anio}`;
}

/** "jue 31"; con el mes si no es el actual. */
export function diaDeTurno(valor: string, hoy: Date = new Date()): string {
  const d = diaDe(valor);
  const actual = diaDe(hoy);
  if (d.anio === actual.anio && d.mes === actual.mes) return `${diaSemana(d)} ${d.dia}`;
  return `${diaSemana(d)} ${fechaCorta(valor, hoy)}`;
}

/** "Mié 30 · 17:00". */
export function turnoCorto(valor: string, hoy: Date = new Date()): string {
  const hora = new Intl.DateTimeFormat("es-AR", {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone: ZONA_HORARIA,
  }).format(new Date(valor));
  const dia = diaDeTurno(valor, hoy);
  return `${dia.charAt(0).toUpperCase()}${dia.slice(1)} · ${hora}`;
}

interface Visitas {
  proximo_turno: string | null;
  ultima_visita: string | null;
  para_recuperar: boolean;
}

/** El único dato de visitas de cada fila de la lista, en orden de importancia. */
export function datoDeFila(v: Visitas, hoy: Date = new Date()): string {
  if (v.proximo_turno) return `viene el ${diaDeTurno(v.proximo_turno, hoy)}`;
  if (!v.ultima_visita) return "todavía no vino";
  const semanas = Math.floor((enUtc(diaDe(hoy)) - enUtc(diaDe(v.ultima_visita))) / (7 * DIA_MS));
  if (v.para_recuperar && semanas >= 1) return `no vuelve hace ${semanas} ${semanas === 1 ? "semana" : "semanas"}`;
  return `vino el ${fechaCorta(v.ultima_visita, hoy)}`;
}

/** Cada cuánto viene: en días hasta dos semanas, en semanas de ahí en adelante. */
export function cadaCuanto(dias: number): string {
  if (dias < 14) return `${dias} ${dias === 1 ? "día" : "días"}`;
  return `${Math.round(dias / 7)} sem.`;
}
