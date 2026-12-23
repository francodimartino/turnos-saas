import { ErrorApi } from "../../api/cliente";

export const LARGO_MAXIMO_MOTIVO = 200;
export const LARGO_MAXIMO_EMAIL = 320;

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
  if (limpio === "") return "Indicá el motivo de la cancelación.";
  if (limpio.length > LARGO_MAXIMO_MOTIVO) return `El motivo no puede superar los ${LARGO_MAXIMO_MOTIVO} caracteres.`;
  if (tieneControl(limpio)) return "El motivo no puede tener caracteres de control.";
  return null;
}

export type EtapaError = "vista_previa" | "confirmacion";

/** Mensaje según el código del backend: nunca se muestra el texto que mande el servidor. */
export function mensajeDeCancelacion(e: unknown, etapa: EtapaError): string {
  const generico =
    etapa === "vista_previa"
      ? "No se pudo buscar los turnos. Probá de nuevo."
      : "No se pudo cancelar los turnos. Revisá la lista de turnos y probá de nuevo.";
  if (!(e instanceof ErrorApi)) return generico;
  switch (e.codigo) {
    case "email_invalido":
      return "El email no es válido.";
    case "motivo_requerido":
      return "Indicá el motivo de la cancelación.";
    case "motivo_invalido":
      return "El motivo no puede tener caracteres de control.";
    case "confirmacion_requerida":
      return "Falta confirmar la cantidad de turnos. Volvé a buscar los turnos del email.";
    case "cantidad_distinta":
      return "La cantidad de turnos cambió desde que la viste. No se canceló nada: revisá la cantidad nueva y confirmá de nuevo.";
    default:
      if (e.estado === 403) return "No tenés permiso para cancelar turnos.";
      if (e.estado === 429) return "Demasiados intentos. Esperá un momento y probá de nuevo.";
      return generico;
  }
}
