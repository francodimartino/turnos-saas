import { ErrorApi } from "../api/cliente";
import { mensajeDeError } from "./WidgetTurnstile";

const MENSAJES: Record<string, string> = {
  contrasena_actual_incorrecta: "La contraseña actual no es correcta.",
  contrasena_debil: "La contraseña nueva no sirve: usá al menos 12 caracteres, mejor una frase larga, y evitá las contraseñas comunes, las repetidas, las secuencias como 123456789012 y las que contienen tu email, el nombre de tu negocio o el del producto.",
  contrasena_igual_a_la_actual: "La contraseña nueva tiene que ser distinta de la actual.",
  sesiones_no_cerradas:
    "Tu contraseña se cambió, pero no pudimos cerrar tus otras sesiones. Volvé a intentar cerrar sesión en tus otros dispositivos o cambiá la contraseña otra vez.",
  email_invalido: "El email no tiene un formato válido.",
  email_igual_al_actual: "Ese ya es el email de tu cuenta.",
  email_no_disponible: "No podemos enviar emails por ahora. Probá de nuevo más tarde.",
  email_no_enviado: "No pudimos enviar el email de confirmación. Probá de nuevo en un rato.",
  solicitud_email_invalida: "El enlace para cambiar el email no es válido. Pedí el cambio de nuevo desde Mi cuenta.",
  solicitud_email_vencida: "El enlace para cambiar el email venció. Pedí el cambio de nuevo desde Mi cuenta.",
  solicitud_email_usada: "Ese enlace ya se usó. Si no ves el cambio, pedilo de nuevo desde Mi cuenta.",
  email_en_uso: "Ese email ya pertenece a otra cuenta. Pedí el cambio con otro email.",
  cambio_email_fallido: "No pudimos cambiar el email. Probá de nuevo en un rato.",
  cambio_email_no_disponible: "No podemos cambiar el email por ahora. Avisá a soporte.",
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
