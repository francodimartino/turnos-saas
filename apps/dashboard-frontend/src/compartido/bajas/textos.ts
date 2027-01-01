export const turnos = (n: number) => `${n} ${n === 1 ? "turno" : "turnos"}`;

/** "12 turnos futuros" / "1 turno futuro". */
export const turnosFuturos = (n: number) => `${turnos(n)} ${n === 1 ? "futuro" : "futuros"}`;

export const FALLO_CALENDARIO = "No pudimos limpiar su Google Calendar. Algunos turnos pueden haber quedado ahí.";

/** El retiro terminó sin poder limpiar todo (`vencido`, `sin_revocar`). Pendiente o completo no se avisa. */
export const fallaElRetiro = (retiro: { estado: string } | null | undefined): boolean =>
  retiro != null && retiro.estado !== "pendiente" && retiro.estado !== "completo";
