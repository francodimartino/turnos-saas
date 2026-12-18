/** Un horario libre. `profesionales` son los que lo tienen libre (varios cuando se pidió "cualquiera"). */
export interface Horario {
  /** Inicio tal como lo devolvió el backend (ISO 8601 con zona). */
  inicio: string;
  fin: string;
  profesionales: readonly string[];
}

export type EstadoDeHorarios =
  | { tipo: "cargando" }
  | { tipo: "error"; mensaje: string; /** El error original, para quien deba distinguir un caso (por ejemplo la sesión vencida). */ causa: unknown }
  | {
      tipo: "listo";
      horarios: readonly Horario[];
      /** Primer día consultado (`AAAA-MM-DD`, calendario del negocio). */
      hoy: string;
      /** Cantidad de días consultados desde `hoy`. */
      dias: number;
      /** Aviso cuando faltó consultar a alguien: los horarios mostrados pueden estar incompletos. */
      aviso: string | null;
    };
