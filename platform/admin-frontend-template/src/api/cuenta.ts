import { solicitar } from "./cliente";
import type { Esquemas } from "./tipos";

/** Cambia la contraseña de quien tiene la sesión. Pide un código TOTP reciente (403 `reautenticacion_requerida`). */
export function cambiarContrasena(contrasenaActual: string, contrasenaNueva: string): Promise<Esquemas["CambiarContrasenaOut"]> {
  return solicitar("/cuenta/contrasena", {
    metodo: "POST",
    cuerpo: { contrasena_actual: contrasenaActual, contrasena_nueva: contrasenaNueva },
  });
}
