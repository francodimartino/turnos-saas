/** Un horario libre. `profesionales` son los que lo tienen libre (varios cuando se pidió "cualquiera"). */
export interface Horario {
  /** Inicio tal como lo devolvió el backend (ISO 8601 con zona). */
  inicio: string;
  fin: string;
  profesionales: readonly string[];
}

/** Estado de "ver más fechas": los siguientes días se piden de a una ventana, hasta el límite de anticipación. */
export interface MasFechas {
  /** Hay fechas más adelante que todavía no se pidieron. */
  hayMas: boolean;
  /** Se está pidiendo la ventana siguiente. */
  cargando: boolean;
  /** Mensaje si el último pedido falló (lo ya cargado se conserva). */
  error: string | null;
  /** Último día que se puede reservar, cuando ya se llegó a él (`AAAA-MM-DD`); `null` si todavía no. */
  ultimaFecha: string | null;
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
      /** Ausente cuando la fuente no tiene un límite que recorrer (los horarios para mover un turno). */
      masFechas?: MasFechas;
    };
