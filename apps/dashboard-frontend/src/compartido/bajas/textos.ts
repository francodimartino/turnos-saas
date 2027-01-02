export const turnos = (n: number) => `${n} ${n === 1 ? "turno" : "turnos"}`;

/** "12 turnos futuros" / "1 turno futuro". */
export const turnosFuturos = (n: number) => `${turnos(n)} ${n === 1 ? "futuro" : "futuros"}`;

/** Lo que lee siempre quien da de baja sin poder ver turnos: fijo, no depende de cuántos haya. */
export const LOS_RESUELVE_LA_AGENDA = "Si tenía turnos, los resuelve quien maneja la agenda.";

export const FALLO_CALENDARIO = "No pudimos limpiar su Google Calendar. Algunos turnos pueden haber quedado ahí.";

/** El retiro terminó sin poder limpiar todo (`vencido`, `sin_revocar`). Pendiente o completo no se avisa. */
export const fallaElRetiro = (retiro: { estado: string } | null | undefined): boolean =>
  retiro != null && retiro.estado !== "pendiente" && retiro.estado !== "completo";
