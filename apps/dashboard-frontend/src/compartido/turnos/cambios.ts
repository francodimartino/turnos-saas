import type { ResultadoTurno } from "../../api/turnos";

/** Qué se le cuenta a la persona tras una acción: un error que deja la lista desactualizada o lo que se hizo. */
export interface Novedad {
  error?: string;
  /** Lo que quedó hecho (por ejemplo "Cambio de horario aprobado."); se muestra junto con el estado del aviso al cliente. */
  hecho?: string;
  /** El turno del que habla: su texto no se muestra dentro del detalle de otro. */
  turnoId?: string;
}

/** Se llama tras una acción sobre un turno (o sin argumentos si solo hay que refrescar las listas). */
export type AlCambiar = (resultado?: ResultadoTurno, novedad?: Novedad) => void;
