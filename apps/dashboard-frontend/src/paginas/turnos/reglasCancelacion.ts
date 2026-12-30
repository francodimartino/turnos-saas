import { ErrorApi } from "../../api/cliente";

export const LARGO_MAXIMO_MOTIVO = 200;
export const LARGO_MAXIMO_EMAIL = 320;

const MENSAJE_SIN_MOTIVO = "Escribí el motivo.";
export const MENSAJE_SIN_PERMISO = "Esta parte la maneja quien administra el negocio.";
/** Tras un 409: este pedido no canceló nada (uno anterior del que no hubo respuesta pudo haberlo hecho). */
export const MENSAJE_CANTIDAD_CAMBIO =
  "La cantidad de turnos cambió. Este pedido no canceló nada: revisá la cantidad nueva y confirmá de nuevo.";
export const MENSAJE_CANTIDAD_CAMBIO_A_CERO = "La cantidad de turnos cambió. Este pedido no canceló nada.";
export const MENSAJE_CANTIDAD_SIN_RECONTAR =
  "La cantidad de turnos cambió y no pudimos volver a contarlos. Este pedido no canceló nada: volvé a buscar el email.";

const tieneControl = (texto: string) => [...texto].some((c) => c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127);

/** Validación previa al envío; el servidor vuelve a validar. */
export function validarEmail(email: string): string | null {
  const limpio = email.trim();
  if (limpio === "") return "Ingresá el email del cliente.";
  if (limpio.length > LARGO_MAXIMO_EMAIL || !/^[^\s@]+@[^\s@]+$/.test(limpio)) return "El email no es válido.";
  return null;
}

export function validarMotivo(motivo: string): string | null {
  const limpio = motivo.trim();
  if (limpio === "") return MENSAJE_SIN_MOTIVO;
  if (limpio.length > LARGO_MAXIMO_MOTIVO) return `El motivo no puede superar los ${LARGO_MAXIMO_MOTIVO} caracteres.`;
  if (tieneControl(limpio)) return "El motivo no puede tener caracteres de control.";
  return null;
}

export type EtapaError = "vista_previa" | "confirmacion";

/** Se cortó la red o falló el servidor: el pedido no tuvo una respuesta que explique qué pasó. */
export const seCortoOFallo = (e: unknown): boolean =>
  !(e instanceof ErrorApi) || e.codigo === "sin_conexion" || e.estado >= 500;

/** El campo al que se refiere un rechazo del servidor, si se refiere a alguno. */
export function errorDeCampo(e: unknown): "email" | "motivo" | null {
  if (!(e instanceof ErrorApi)) return null;
  if (e.codigo === "email_invalido") return "email";
  return e.codigo === "motivo_requerido" || e.codigo === "motivo_invalido" ? "motivo" : null;
}

/**
 * Mensaje según el código del backend: nunca se muestra el texto que mande el servidor. Si al confirmar se corta la
 * red o falla el servidor no se sabe si la cancelación llegó a aplicarse, y el mensaje no lo afirma.
 */
export function mensajeDeCancelacion(e: unknown, etapa: EtapaError): string {
  if (seCortoOFallo(e)) {
    const sinConexion = e instanceof ErrorApi && e.codigo === "sin_conexion";
    if (etapa === "confirmacion")
      return `${sinConexion ? "Sin conexión." : "Algo se trabó."} No sabemos si los turnos se cancelaron. Revisá la agenda antes de probar de nuevo.`;
    return sinConexion
      ? "Sin conexión. Revisá internet y probá de nuevo."
      : "Algo se trabó. No pudimos cargar los turnos. Tus turnos siguen guardados.";
  }
  const { codigo, estado } = e as ErrorApi;
  switch (codigo) {
    case "email_invalido":
      return "El email no es válido.";
    case "motivo_requerido":
      return MENSAJE_SIN_MOTIVO;
    case "motivo_invalido":
      return "El motivo no puede tener caracteres de control.";
    case "confirmacion_requerida":
      return "Falta confirmar la cantidad de turnos. Volvé a buscar los turnos del email.";
    default:
      if (estado === 403) return MENSAJE_SIN_PERMISO;
      if (estado === 429) return "Demasiados intentos. Esperá un momento y probá de nuevo.";
      return etapa === "vista_previa"
        ? "No se pudo buscar los turnos. Probá de nuevo."
        : "No se pudo cancelar los turnos. Revisá la lista de turnos y probá de nuevo.";
  }
}
