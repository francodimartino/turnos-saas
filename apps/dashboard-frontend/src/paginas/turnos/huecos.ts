import type { AgendaDelDia } from "../../api/agenda";
import { minutosDelDia } from "../../compartido/turnos/fechas";

/** Un espacio más corto que esto y sin nadie esperándolo no se dibuja: no entra un turno y taparía la grilla. */
const MINIMO_EN_GRILLA = 30;

export interface HuecoDeAgenda {
  /** Identifica el espacio mientras no cambie: profesional, comienzo y fin. */
  clave: string;
  professional_id: string;
  professional_name: string;
  start_at: string;
  end_at: string;
  ofrecible: boolean;
  personas_en_espera: number;
  desde: number;
  hasta: number;
}

/** Los espacios libres del día que todavía no terminaron, por orden de comienzo. */
export function huecosDelDia(dia: string, agenda: AgendaDelDia, ahora: number): HuecoDeAgenda[] {
  return agenda.profesionales
    .flatMap((p) =>
      p.libres.map((l) => ({
        ...l,
        clave: `hueco|${p.professional_id}|${l.start_at}|${l.end_at}`,
        professional_id: p.professional_id,
        professional_name: p.professional_name,
        desde: minutosDelDia(dia, l.start_at),
        hasta: minutosDelDia(dia, l.end_at),
      })),
    )
    .filter(
      (h) => Date.parse(h.end_at) > ahora && (h.hasta - h.desde >= MINIMO_EN_GRILLA || h.personas_en_espera > 0),
    )
    .sort((a, b) => a.desde - b.desde);
}
