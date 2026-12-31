/** Resultados posibles de la vuelta de Google (`google_calendar=<resultado>`), con su mensaje para el negocio. */
export interface AvisoCalendar {
  tipo: "exito" | "error";
  texto: string;
}

const NO_SE_CONECTO: AvisoCalendar = { tipo: "error", texto: "No se conectó. Probá de nuevo." };

const AVISOS: Record<string, AvisoCalendar> = {
  ok: { tipo: "exito", texto: "Listo, quedó conectado." },
  state_invalido: NO_SE_CONECTO,
  cancelado: NO_SE_CONECTO,
  google_rechazo: NO_SE_CONECTO,
  google_no_disponible: NO_SE_CONECTO,
  // En estos tres, probar de nuevo no lo resuelve: se dice por qué.
  sin_permiso: { tipo: "error", texto: "No tenés permiso para conectar el calendario de ese profesional." },
  profesional_invalido: { tipo: "error", texto: "Ese profesional no existe o está inactivo." },
  calendar_no_configurado: {
    tipo: "error",
    texto: "La conexión con Google Calendar todavía no está disponible. Avisá a soporte.",
  },
};

export function esResultadoConocido(resultado: string): boolean {
  return Object.hasOwn(AVISOS, resultado);
}

export function avisoDeResultado(resultado: string): AvisoCalendar {
  return Object.hasOwn(AVISOS, resultado) ? (AVISOS[resultado] ?? NO_SE_CONECTO) : NO_SE_CONECTO;
}
