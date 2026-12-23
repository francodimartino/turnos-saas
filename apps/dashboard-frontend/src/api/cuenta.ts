import { solicitar } from "./cliente";

import type { Esquemas } from "./tipos";

export type RespuestaCambioContrasena = Esquemas["CambiarContrasenaOut"];

/** Cambia la contraseña de quien tiene la sesión. El owner además necesita un código TOTP reciente (403). */
export function cambiarContrasena(contrasenaActual: string, contrasenaNueva: string): Promise<RespuestaCambioContrasena> {
  return solicitar("/cuenta/contrasena", {
    metodo: "POST",
    cuerpo: { contrasena_actual: contrasenaActual, contrasena_nueva: contrasenaNueva },
  });
}

export type RespuestaSolicitudEmail = Esquemas["SolicitarCambioEmailOut"];
export type RespuestaConfirmacionEmail = Esquemas["ConfirmarCambioEmailOut"];

/**
 * Pide cambiar el email de la cuenta: el backend manda un enlace de confirmación al email nuevo y el actual
 * no cambia hasta confirmarlo. El owner además necesita un código TOTP reciente (403).
 */
export function solicitarCambioEmail(emailNuevo: string, contrasenaActual: string): Promise<RespuestaSolicitudEmail> {
  return solicitar("/cuenta/email", {
    metodo: "POST",
    cuerpo: { email_nuevo: emailNuevo, contrasena_actual: contrasenaActual },
  });
}

/** Confirma el cambio con el token del enlace recibido en el email nuevo. Exige la sesión de la misma persona. */
export function confirmarCambioEmail(token: string): Promise<RespuestaConfirmacionEmail> {
  return solicitar("/cuenta/email/confirmar", { metodo: "POST", cuerpo: { token } });
}
