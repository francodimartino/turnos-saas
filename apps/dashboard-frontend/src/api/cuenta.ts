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
