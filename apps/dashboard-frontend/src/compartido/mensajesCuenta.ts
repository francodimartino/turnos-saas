import { ErrorApi } from "../api/cliente";
import { mensajeDeError } from "./WidgetTurnstile";

const MENSAJES: Record<string, string> = {
  contrasena_actual_incorrecta: "La contraseña actual no es correcta.",
  contrasena_debil: "La contraseña nueva no cumple la política: usá al menos 12 caracteres, con minúsculas, mayúsculas, números y símbolos.",
  contrasena_igual_a_la_actual: "La contraseña nueva tiene que ser distinta de la actual.",
  sesiones_no_cerradas:
    "Tu contraseña se cambió, pero no pudimos cerrar tus otras sesiones. Volvé a intentar cerrar sesión en tus otros dispositivos o cambiá la contraseña otra vez.",
  auth_no_disponible: "El servicio de ingreso no está disponible en este momento. Probá de nuevo en unos minutos.",
  sin_conexion: "No pudimos conectarnos con el servidor. Revisá tu conexión y probá de nuevo.",
};

/** Mensaje en español para un error de una acción sobre la propia cuenta (contraseña, email). */
export function mensajeDeCuenta(e: unknown, porDefecto: string): string {
  if (e instanceof ErrorApi) {
    const propio = MENSAJES[e.codigo];
    if (propio !== undefined) return propio;
    if (e.estado === 503) return MENSAJES["auth_no_disponible"] ?? porDefecto;
    if (e.estado === 403) return "No tenés permiso para hacer este cambio.";
  }
  return mensajeDeError(e, porDefecto);
}
