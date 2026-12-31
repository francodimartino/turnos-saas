import { ErrorApi, ErrorRed } from "../../api/cliente";
import { conEspera, deRed, GENERICO, textoEspera } from "../../compartido/mensajesDeError";
import { resultadoIncierto } from "../../compartido/turnos";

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
  if (e instanceof ErrorRed && e.causa === "sin_conexion") return "Sin conexión. Revisá internet y probá de nuevo.";
  const red = deRed(e);
  if (red !== null) return red;
  if (e instanceof ErrorApi && e.estado === 503) return conEspera("El servicio no está disponible en este momento.", e);
  return "No pudimos cargar tus datos. Probá de nuevo en unos instantes.";
}

export const CODIGO_VENCIDO_AL_GUARDAR = "Pasaron más de 10 minutos desde que confirmaste tu código. Confirmalo de nuevo para guardar tus cambios.";

/** Un rechazo explicado al guardar o al pedir el código del email nuevo: nada se cambió. */
export function falloAlGuardar(e: unknown): string {
  const red = deRed(e);
  if (red !== null) return red;
  if (e instanceof ErrorApi) {
    switch (e.codigo) {
      case "nombre_invalido":
        return "Revisá tu nombre.";
      case "telefono_invalido":
        return "Revisá el número de WhatsApp.";
      case "email_invalido":
        return "Revisá el email.";
      case "email_sin_cambios":
        return "Ese ya es tu email.";
      case "turnstile_invalido":
        return "No pudimos verificar que sos una persona. Probá de nuevo.";
      case "demasiados_pedidos":
        return conEspera("Pediste demasiados códigos.", e);
      case "demasiados_intentos": {
        const espera = e.reintentarEnSeg === null ? "en un rato" : `en ${textoEspera(e.reintentarEnSeg)}`;
        return `Probaste muchas veces. Probá de nuevo ${espera}.`;
      }
      case "envio_no_disponible":
        return conEspera("No pudimos mandar el código.", e);
      case "no_disponible":
        return "Este negocio dejó de estar disponible.";
    }
  }
  return "No se guardó. Probá de nuevo.";
}

/**
 * El borrado pudo haberse hecho aunque no llegara la respuesta. Solo `borrado_no_disponible` asegura que no se tocó
 * nada.
 */
export function borradoIncierto(e: unknown): boolean {
  return resultadoIncierto(e) && !(e instanceof ErrorApi && e.codigo === "borrado_no_disponible");
}

/** Por qué no se pudo borrar: solo se afirma que todo sigue igual cuando el servidor lo asegura. */
export function mensajeAlBorrar(e: unknown): string {
  if (borradoIncierto(e)) {
    return "No pudimos confirmar si se borraron tus datos: puede que ya se hayan borrado. Verificalo en Mis datos antes de volver a intentar.";
  }
  if (e instanceof ErrorApi) {
    if (e.codigo === "borrado_no_disponible") return conEspera(`No pudimos borrar tus datos ahora. ${SIGUEN}`, e);
    if (e.codigo === "no_encontrado") return "No encontramos tus datos. Puede que ya se hayan borrado.";
    if (e.codigo === "no_disponible") return `Este negocio dejó de estar disponible. ${SIGUEN}`;
  }
  return `${GENERICO} ${SIGUEN}`;
}

const NOMBRES_DE_CANAL: Readonly<Record<string, string>> = { whatsapp: "WhatsApp", telegram: "Telegram", email: "Email" };

export function nombreDeCanal(canal: string): string {
  return NOMBRES_DE_CANAL[canal] ?? canal;
}
