import { diaDeCalendario as diaDe, fechaCorta, type DiaDeCalendario as Dia } from "../../compartido/fechaCorta";
import { ZONA_HORARIA } from "../../compartido/formato";

export { fechaCorta };

const DIAS = ["dom", "lun", "mar", "mié", "jue", "vie", "sáb"];
const DIA_MS = 24 * 60 * 60 * 1000;

const enUtc = ({ anio, mes, dia }: Dia) => Date.UTC(anio, mes - 1, dia);
const diaSemana = (d: Dia) => DIAS[new Date(enUtc(d)).getUTCDay()] ?? "";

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
