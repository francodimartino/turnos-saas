import type { Bloqueo, ReglaDisponibilidad } from "../../api/catalogo";
import { diaDeSemana, minutosDelDia } from "../../compartido/turnos/fechas";

/** Un tramo del día, en minutos desde las 00:00. */
export type Tramo = readonly [desde: number, hasta: number];

export interface Horarios {
  reglas: readonly ReglaDisponibilidad[];
  bloqueos: readonly Bloqueo[];
}

const aMinutos = (hora: string) => Number(hora.slice(0, 2)) * 60 + Number(hora.slice(3, 5));

/** Lo que dice el horario semanal de esas personas para ese día, sin descontar bloqueos. */
export function atencion(h: Horarios, dia: string, profesionales: readonly string[]): Tramo[] {
  return h.reglas
    .filter((r) => r.day_of_week === diaDeSemana(dia) && profesionales.includes(r.professional_id))
    .map((r) => [aMinutos(r.start_time), aMinutos(r.end_time)] as const);
}

function restar(tramos: readonly Tramo[], [desde, hasta]: Tramo): Tramo[] {
  return tramos.flatMap(([a, b]) => {
    if (hasta <= a || desde >= b) return [[a, b] as const];
    const partes: Tramo[] = [];
    if (desde > a) partes.push([a, desde]);
    if (hasta < b) partes.push([hasta, b]);
    return partes;
  });
}

/** Lo que de verdad se puede atender: horario semanal menos los bloqueos (propios o de todo el local). */
export function disponible(h: Horarios, dia: string, profesional: string): Tramo[] {
  return h.bloqueos
    .filter((b) => b.professional_id === null || b.professional_id === profesional)
    .reduce(
      (tramos, b) => restar(tramos, [minutosDelDia(dia, b.start_at), minutosDelDia(dia, b.end_at)]),
      atencion(h, dia, [profesional]),
    );
}

const duracion = (tramos: readonly Tramo[]) => tramos.reduce((total, [a, b]) => total + (b - a), 0);

/** Cerrado: nadie puede atender ese día. Sin ningún horario cargado no se puede saber, y no se dice. */
export function estaCerrado(h: Horarios, dia: string, profesionales: readonly string[]): boolean {
  return h.reglas.length > 0 && profesionales.every((p) => disponible(h, dia, p).length === 0);
}

/** Horas reservadas sobre disponibles (0 a 1); `null` si no hay horas disponibles con las que comparar. */
export function ocupacion(h: Horarios, dia: string, profesionales: readonly string[], minutosReservados: number): number | null {
  const libres = profesionales.reduce((total, p) => total + duracion(disponible(h, dia, p)), 0);
  return libres > 0 ? Math.min(1, minutosReservados / libres) : null;
}
