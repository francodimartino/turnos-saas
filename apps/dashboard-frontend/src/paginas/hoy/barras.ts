import type { Hueco, TramoDeOnda } from "../../api/tiposDeHoy";
import { horaDe } from "../../compartido/turnos/fechas";

/** Alto de la barra en píxeles: proporcional al equipo, con un mínimo para que se vea la media hora vacía. */
export function altoDeBarra({ ocupados, activos }: TramoDeOnda): number {
  return activos > 0 ? Math.max(14, (ocupados / activos) * 102) : 14;
}

/** "9", "9:30" */
const corta = (iso: string) => horaDe(iso).replace(/^0/, "").replace(/:00$/, "");

const hora = (iso: string) => Number(horaDe(iso).slice(0, 2));
const enPunto = (iso: string) => horaDe(iso).endsWith(":00");

/** Debajo de cada barra, la hora cuando ahí empieza una de cada dos; `final` es la del cierre, si también toca. */
export function horasDeOnda(onda: readonly TramoDeOnda[]): { barras: string[]; final: string } {
  const primera = onda.find((t) => enPunto(t.start_at));
  const toca = (iso: string) => primera !== undefined && enPunto(iso) && (hora(iso) - hora(primera.start_at)) % 2 === 0;
  const cierre = onda.at(-1)?.end_at;
  return {
    barras: onda.map((t) => (toca(t.start_at) ? corta(t.start_at) : "")),
    final: cierre !== undefined && toca(cierre) ? corta(cierre) : "",
  };
}

/** El texto alternativo: los tramos seguidos de igual ocupación y el hueco destacado. */
export function resumenDeOnda(onda: readonly TramoDeOnda[], hueco: Hueco | null): string {
  const tramos: { nivel: string; desde: string; hasta: string }[] = [];
  for (const t of onda) {
    const nivel = t.nivel ?? "sin atención";
    const anterior = tramos.at(-1);
    if (anterior?.nivel === nivel) anterior.hasta = t.end_at;
    else tramos.push({ nivel, desde: t.start_at, hasta: t.end_at });
  }
  const partes = tramos.map((t) => `${t.nivel} de ${corta(t.desde)} a ${corta(t.hasta)}`);
  const libre = hueco && onda.some((t) => t.hueco) ? ` Hueco libre de ${horaDe(hueco.start_at)} a ${horaDe(hueco.end_at)} con ${hueco.professional_name}.` : "";
  return `Ocupación del día: ${partes.join(", ")}.${libre}`;
}
