import type { Turno } from "../../api/turnos";
import { cambioVencido, minutosDelDia } from "../../compartido/turnos/fechas";
import type { Tramo } from "./horarios";
import { pideCambio } from "../../compartido/turnos/personas";

export const PX_POR_HORA = 70;
const PX_POR_HORA_MAXIMO = 192;
/** Lo que se toca mide al menos 44 px; el bloque pierde 4 px de separación. */
const ALTO_MINIMO = 48;

/** Un bloque de la grilla: el turno, o el horario al que pide pasar. */
export interface Bloque {
  turno: Turno;
  tipo: "turno" | "pedido";
  desde: number;
  hasta: number;
}

/** Los bloques de un día: los turnos que empiezan ese día y los horarios pedidos (vigentes) que caen en él. */
export function bloquesDelDia(dia: string, turnos: readonly Turno[], cambios: readonly Turno[], ahora: number): Bloque[] {
  const enElDia = (inicio: number) => inicio >= 0 && inicio < 24 * 60;
  const propios: Bloque[] = turnos.map((turno) => ({
    turno,
    tipo: "turno",
    desde: minutosDelDia(dia, turno.start_at),
    hasta: minutosDelDia(dia, turno.end_at),
  }));
  // Un turno de la agenda manda sobre su copia de la lista de cambios (es el mismo).
  const porId = new Map([...cambios, ...turnos].map((t) => [t.id, t]));
  const pedidos: Bloque[] = [...porId.values()]
    .filter((t) => pideCambio(t) && !cambioVencido(t, ahora))
    .map((turno) => ({
      turno,
      tipo: "pedido" as const,
      desde: minutosDelDia(dia, turno.starts_at_propuesto ?? ""),
      hasta: minutosDelDia(dia, turno.ends_at_propuesto ?? ""),
    }));
  return [...propios, ...pedidos].filter((b) => enElDia(b.desde)).sort((a, b) => a.desde - b.desde);
}

/** La escala crece si hay turnos tan cortos que a 70 px por hora no se podrían tocar. */
export function pxPorHora(bloques: readonly Tramos[]): number {
  const menor = Math.min(...bloques.map((b) => b.hasta - b.desde), 60);
  return Math.min(PX_POR_HORA_MAXIMO, Math.max(PX_POR_HORA, Math.ceil((ALTO_MINIMO * 60) / Math.max(menor, 1))));
}

/** De qué hora a qué hora va la grilla: el horario de atención, estirado para que entre todo lo reservado. */
export function limites(atencion: readonly Tramo[], bloques: readonly Tramos[]): Tramo {
  const inicios = atencion.map(([a]) => a);
  const finales = atencion.map(([, b]) => b);
  const desde = Math.min(...(inicios.length ? inicios : [9 * 60]), ...bloques.map((b) => b.desde));
  const hasta = Math.max(...(finales.length ? finales : [18 * 60]), ...bloques.map((b) => Math.min(b.hasta, 24 * 60)));
  return [Math.floor(desde / 60) * 60, Math.ceil(hasta / 60) * 60];
}

/** Lo que ocupa algo en la grilla, en minutos del día: un turno o un hueco. */
export interface Tramos {
  desde: number;
  hasta: number;
}

export type Ubicado<T extends Tramos> = T & { carril: number; carriles: number };

/** Los bloques que se pisan (en pantalla) van lado a lado. */
export function repartir<T extends Tramos>(bloques: readonly T[], pxHora: number): Ubicado<T>[] {
  const minimo = (ALTO_MINIMO * 60) / pxHora;
  const fin = (b: Tramos) => Math.max(b.hasta, b.desde + minimo);
  const salida: Ubicado<T>[] = [];
  let grupo: Ubicado<T>[] = [];
  let finDelGrupo = -Infinity;
  let ocupados: number[] = [];
  const cerrarGrupo = () => {
    for (const b of grupo) b.carriles = ocupados.length;
    salida.push(...grupo);
    grupo = [];
    ocupados = [];
  };
  for (const b of [...bloques].sort((a, c) => a.desde - c.desde)) {
    if (b.desde >= finDelGrupo) cerrarGrupo();
    let carril = ocupados.findIndex((libreDesde) => libreDesde <= b.desde);
    if (carril < 0) carril = ocupados.length;
    ocupados[carril] = fin(b);
    finDelGrupo = Math.max(finDelGrupo, fin(b));
    grupo.push({ ...b, carril, carriles: 1 });
  }
  cerrarGrupo();
  return salida;
}

/** Un turno por venir (agendado o por aprobar) de quien ya no atiende. */
export function quedoSinAtencion(turno: Turno, noAtienden: ReadonlySet<string>, ahora: number): boolean {
  return (turno.status === "confirmed" || turno.status === "pending") && noAtienden.has(turno.professional_id) && Date.parse(turno.start_at) > ahora;
}
