import { ErrorApi, ErrorRed } from "../../api/cliente";
import { conEspera, deRed, GENERICO } from "../../compartido/mensajesDeError";

export const SESION_VENCIDA = "Tu sesión venció. Ingresá de nuevo con tu email.";
export const CODIGO_VENCIDO = "Pasaron más de 10 minutos desde que confirmaste tu código. Confirmalo de nuevo para borrar tus datos.";
const SIGUEN = "Tus datos siguen como estaban.";

/** Qué hace la pantalla cuando el servidor rechaza ver o borrar los datos por la sesión o por el código. */
export function esSesionInvalida(e: unknown): boolean {
  return e instanceof ErrorApi && (e.estado === 401 || e.codigo === "sesion_invalida");
}

export function pideCodigoReciente(e: unknown): boolean {
  return e instanceof ErrorApi && e.codigo === "requiere_codigo_reciente";
}

/** Por qué no se pudieron traer los datos (sin sesión o sin código reciente no son errores: son pasos). */
export function mensajeAlVer(e: unknown): string {
  const red = deRed(e);
  if (red !== null) return red;
  if (e instanceof ErrorApi && e.estado === 503) return conEspera("El servicio no está disponible en este momento.", e);
  return "No pudimos cargar tus datos. Probá de nuevo en unos instantes.";
}

/** El servidor no contestó a tiempo: el borrado pudo haberse hecho, así que no se sabe cómo quedaron los datos. */
export function borradoIncierto(e: unknown): boolean {
  return e instanceof ErrorRed && e.causa === "tiempo_agotado";
}

/** Por qué no se pudo borrar: se aclara que no se tocó nada salvo ante un tiempo agotado, que no permite afirmarlo. */
export function mensajeAlBorrar(e: unknown): string {
  if (borradoIncierto(e)) {
    return "No pudimos confirmar si se borraron tus datos: puede que ya se hayan borrado. Verificalo en Mis datos antes de volver a intentar.";
  }
  const red = deRed(e);
  if (red !== null) return `${red} ${SIGUEN}`;
  if (e instanceof ErrorApi) {
    if (e.codigo === "borrado_no_disponible") return conEspera(`No pudimos borrar tus datos ahora. ${SIGUEN}`, e);
    if (e.codigo === "no_encontrado") return "No encontramos tus datos. Puede que ya se hayan borrado.";
    if (e.codigo === "no_disponible") return `Este negocio dejó de estar disponible. ${SIGUEN}`;
    if (e.estado === 503) return conEspera(`El servicio no está disponible en este momento. ${SIGUEN}`, e);
  }
  return `${GENERICO} ${SIGUEN}`;
}

const NOMBRES_DE_CANAL: Readonly<Record<string, string>> = { whatsapp: "WhatsApp", telegram: "Telegram", email: "Email" };

export function nombreDeCanal(canal: string): string {
  return NOMBRES_DE_CANAL[canal] ?? canal;
}
