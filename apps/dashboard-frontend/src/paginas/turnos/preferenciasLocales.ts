/*
 * Preferencias de presentación que se recuerdan en este dispositivo y valen para cualquier negocio: nunca la sesión,
 * datos de personas ni del negocio (ver README).
 */

export type VistaAgenda = "dia" | "semana";

const CLAVE_VISTA = "agendemos.agenda.vista";

export function leerVistaAgenda(): VistaAgenda {
  try {
    return window.localStorage.getItem(CLAVE_VISTA) === "semana" ? "semana" : "dia";
  } catch {
    return "dia"; // almacenamiento bloqueado: se arranca por día
  }
}

export function guardarVistaAgenda(vista: VistaAgenda): void {
  try {
    window.localStorage.setItem(CLAVE_VISTA, vista);
  } catch {
    // Sin almacenamiento la elección dura lo que dura la página.
  }
}
