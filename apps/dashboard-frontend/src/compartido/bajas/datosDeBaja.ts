import { leerTurnosFuturos } from "../../api/bajas";
import { estadoCalendar } from "../../api/calendar";
import { fallaElRetiro } from "./textos";

export interface AntesDeLaBaja {
  /** Turnos futuros; `null` para quien no puede ver turnos. */
  total: number | null;
  /** Si tiene Google Calendar conectado (sin respuesta, no se dice nada de él). */
  conCalendario: boolean;
}

export async function leerAntesDeLaBaja(profesionalId: string, puedeResolver: boolean): Promise<AntesDeLaBaja> {
  const [pagina, calendario] = await Promise.all([
    puedeResolver ? leerTurnosFuturos(profesionalId, { limite: 1 }) : null,
    estadoCalendar(profesionalId).catch(() => null),
  ]);
  return { total: pagina?.total ?? null, conCalendario: calendario?.conectado ?? false };
}

export interface BajaHecha {
  nombre: string;
  profesionalId: string;
  /** Cuántos turnos siguen a su nombre; `null` para quien no puede ver turnos. */
  restantes: number | null;
  fallaCalendario: boolean;
}

/** Cómo quedó tras la baja. Nada de esto la deshace: si no se puede leer, vale lo que se sabía antes. */
export async function leerComoQuedo(nombre: string, profesionalId: string, antes: AntesDeLaBaja): Promise<BajaHecha> {
  const [pagina, calendario] = await Promise.all([
    antes.total === null ? null : leerTurnosFuturos(profesionalId, { limite: 1 }).catch(() => null),
    estadoCalendar(profesionalId).catch(() => null),
  ]);
  return {
    nombre,
    profesionalId,
    restantes: pagina?.total ?? antes.total,
    fallaCalendario: antes.conCalendario && fallaElRetiro(calendario?.retiro),
  };
}
