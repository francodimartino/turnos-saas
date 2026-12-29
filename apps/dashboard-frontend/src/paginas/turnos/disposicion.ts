import type { Turno } from "../../api/turnos";
import { isoALocal } from "../../compartido/formato";
import { diaDe } from "./fechas";

/** Cómo se ubican los turnos en la agenda: por profesional (columnas) y por hora de Buenos Aires (alto y carril). */

/** Un turno más corto ocupa igual este alto, para poder tocarlo (también cuenta para detectar superposiciones). */
export const MINUTOS_MINIMOS = 30;

const MINUTOS_DEL_DIA = 24 * 60;

/** Minutos desde las 00:00 de `dia`; lo que cae antes o después del día queda en sus bordes. */
export function minutosDelDia(iso: string, dia: string): number {
  const suDia = diaDe(iso);
  if (suDia !== dia) return suDia < dia ? 0 : MINUTOS_DEL_DIA;
  const [h = 0, m = 0] = isoALocal(iso).slice(11, 16).split(":").map(Number);
  return h * 60 + m;
}

function tramo(t: Turno, dia: string): { desde: number; hasta: number } {
  const desde = Math.min(minutosDelDia(t.start_at, dia), MINUTOS_DEL_DIA - MINUTOS_MINIMOS);
  return { desde, hasta: Math.max(minutosDelDia(t.end_at, dia), desde + MINUTOS_MINIMOS) };
}

/** Horas en punto entre las que entran todos los turnos del día. */
export function ventana(turnos: readonly Turno[], dia: string): { desde: number; hasta: number } {
  const tramos = turnos.map((t) => tramo(t, dia));
  const desde = Math.floor(Math.min(...tramos.map((t) => t.desde)) / 60) * 60;
  const hasta = Math.ceil(Math.max(...tramos.map((t) => t.hasta)) / 60) * 60;
  return { desde, hasta };
}

export interface Ubicado {
  turno: Turno;
  desde: number;
  hasta: number;
  /** Posición (desde 0) entre los que se superponen, y cuántos carriles usa ese grupo. */
  carril: number;
  carriles: number;
}

/** Ubica los turnos de una columna: los que se pisan (p. ej. un cancelado y su reemplazo) van lado a lado. */
export function ubicar(turnos: readonly Turno[], dia: string): Ubicado[] {
  const ordenados = turnos
    .map((turno) => ({ turno, ...tramo(turno, dia) }))
    .sort((a, b) => a.desde - b.desde || a.hasta - b.hasta);

  const resultado: Ubicado[] = [];
  let grupo: Ubicado[] = [];
  let finDeCarril: number[] = [];
  const cerrar = () => {
    for (const u of grupo) resultado.push({ ...u, carriles: finDeCarril.length });
    grupo = [];
    finDeCarril = [];
  };

  for (const t of ordenados) {
    if (finDeCarril.length > 0 && t.desde >= Math.max(...finDeCarril)) cerrar();
    const libre = finDeCarril.findIndex((fin) => fin <= t.desde);
    const carril = libre === -1 ? finDeCarril.length : libre;
    finDeCarril[carril] = t.hasta;
    grupo.push({ ...t, carril, carriles: 1 });
  }
  cerrar();
  return resultado;
}

export interface Columna {
  id: string;
  nombre: string;
  turnos: Turno[];
}

/** Una columna por profesional esperado, más las de quienes tengan turnos sin estar en esa lista (p. ej. inactivos). */
export function columnas(turnos: readonly Turno[], esperados: readonly { id: string; name: string }[]): Columna[] {
  const porId = new Map<string, Columna>(esperados.map((p) => [p.id, { id: p.id, nombre: p.name, turnos: [] }]));
  for (const t of turnos) {
    const columna = porId.get(t.professional_id) ?? { id: t.professional_id, nombre: t.professional_name, turnos: [] };
    columna.turnos.push(t);
    porId.set(t.professional_id, columna);
  }
  return [...porId.values()].sort((a, b) => a.nombre.localeCompare(b.nombre, "es"));
}

/** El turno que se abre solo: el que está en curso, si no el próximo, si no el primero que no esté cancelado. */
export function turnoPorDefecto(turnos: readonly Turno[], ahora: number = Date.now()): string | null {
  const ordenados = [...turnos].sort((a, b) => Date.parse(a.start_at) - Date.parse(b.start_at));
  const vigentes = ordenados.filter((t) => t.status !== "cancelled");
  const elegido =
    vigentes.find((t) => t.status !== "completed" && Date.parse(t.end_at) > ahora) ?? vigentes[0] ?? ordenados[0];
  return elegido?.id ?? null;
}
