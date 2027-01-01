/* La baja de quien atiende: sus turnos futuros y pasarlos a otra persona. */
import { solicitar } from "./cliente";
import { crearConClave } from "./idempotencia";
import type { Esquemas } from "./tipos";

export type TurnoFuturo = Esquemas["TurnoFuturoOut"];
export type PaginaDeTurnosFuturos = Esquemas["TurnosFuturosOut"];
export type ResultadoDePasar = Esquemas["PasarOut"];
export type Asignacion = Esquemas["PasarTurnos"]["asignaciones"][number];

/** Cuántos turnos admite la API por pedido, al leer y al pasar. */
export const TANDA = 20;

const ruta = (profesionalId: string) => `/profesionales/${encodeURIComponent(profesionalId)}/turnos-futuros`;

export function leerTurnosFuturos(profesionalId: string, { limite = TANDA, desde = 0, turnoId }: { limite?: number; desde?: number; turnoId?: string } = {}) {
  const q = new URLSearchParams({ limite: String(limite), desde: String(desde) });
  if (turnoId !== undefined) q.set("turno_id", turnoId);
  return solicitar<PaginaDeTurnosFuturos>(`${ruta(profesionalId)}?${q.toString()}`);
}

/** Todos los turnos futuros de la persona, en tandas. */
export async function leerTodosLosTurnosFuturos(profesionalId: string): Promise<TurnoFuturo[]> {
  const porId = new Map<string, TurnoFuturo>();
  for (let desde = 0; ; ) {
    const pagina = await leerTurnosFuturos(profesionalId, { desde });
    for (const t of pagina.turnos) porId.set(t.id, t);
    desde += pagina.turnos.length;
    if (pagina.turnos.length === 0 || desde >= pagina.total) return [...porId.values()];
  }
}

/** Una tanda (hasta `TANDA`). La clave de idempotencia sale del contenido: cada tanda lleva la suya. */
export const pasarTurnos = (profesionalId: string, asignaciones: Asignacion[]) =>
  crearConClave<ResultadoDePasar>(`${ruta(profesionalId)}/pasar`, { asignaciones });
