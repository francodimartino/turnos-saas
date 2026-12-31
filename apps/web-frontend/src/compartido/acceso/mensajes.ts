import { ErrorApi } from "../../api/cliente";
import { conEspera, deRed, GENERICO, textoEspera } from "../mensajesDeError";

export interface FalloAlPedirCodigo {
  mensaje: string;
  /** El problema es el email escrito (se marca el campo). */
  campoEmail: boolean;
}

/** `POST /codigos`: 400 turnstile_invalido, 422 email_invalido o parametros_invalidos, 429 demasiados_pedidos y demasiados_intentos, 503 y red. */
export function falloAlPedirCodigo(e: unknown): FalloAlPedirCodigo {
  const red = deRed(e);
  if (red !== null) return { mensaje: red, campoEmail: false };
  if (e instanceof ErrorApi) {
    switch (e.codigo) {
      case "turnstile_invalido":
        return { mensaje: "No pudimos verificar que sos una persona. Probá de nuevo.", campoEmail: false };
      case "turnstile_no_disponible":
        return { mensaje: conEspera("La verificación anti-bots no está disponible en este momento.", e), campoEmail: false };
      case "envio_no_disponible":
        return { mensaje: conEspera("No pudimos enviar el código por email en este momento.", e), campoEmail: false };
      case "demasiados_intentos":
        return { mensaje: conEspera("Hay demasiados pedidos a la vez.", e), campoEmail: false };
      case "demasiados_pedidos":
        return { mensaje: conEspera("Pediste demasiados códigos.", e), campoEmail: false };
      case "email_invalido":
        return { mensaje: "El email no es válido. Revisalo.", campoEmail: true };
      case "no_disponible":
        return { mensaje: "Este negocio dejó de estar disponible.", campoEmail: false };
      case "origen_no_permitido":
        return { mensaje: "No pudimos enviar el pedido desde esta dirección. Abrí la página de nuevo.", campoEmail: false };
    }
    if (e.estado === 503) return { mensaje: conEspera("El servicio no está disponible en este momento.", e), campoEmail: false };
  }
  return { mensaje: GENERICO, campoEmail: false };
}

export const CODIGO_NO_VALIDO = "El código no es válido o venció. Revisalo o pedí uno nuevo";

export interface FalloAlIngresarCodigo {
  mensaje: string;
}

/**
 * `POST /sesion`. Ante cualquier rechazo del código (401) el mensaje es el mismo: no se dice cuántos intentos quedan ni por
 * qué falló, porque el servidor tampoco lo informa. El 429 `demasiados_intentos` tiene su propio mensaje con la espera.
 */
export function falloAlIngresarCodigo(e: unknown): FalloAlIngresarCodigo {
  const red = deRed(e);
  if (red !== null) return { mensaje: red };
  if (e instanceof ErrorApi) {
    if (e.estado === 401) return { mensaje: `${CODIGO_NO_VALIDO}.` };
    if (e.codigo === "demasiados_intentos") {
      const espera = e.reintentarEnSeg === null ? "en un rato" : `en ${textoEspera(e.reintentarEnSeg)}`;
      return { mensaje: `Hubo demasiados intentos con códigos incorrectos desde esta conexión. Probá de nuevo ${espera} o pedí un código nuevo.` };
    }
    if (e.codigo === "no_disponible") return { mensaje: "Este negocio dejó de estar disponible." };
    if (e.codigo === "origen_no_permitido") return { mensaje: "No pudimos enviar el pedido desde esta dirección. Abrí la página de nuevo." };
    if (e.estado === 503) return { mensaje: conEspera("El servicio no está disponible en este momento.", e) };
    if (e.codigo === "parametros_invalidos") return { mensaje: "El código tiene que ser de 6 números." };
  }
  return { mensaje: GENERICO };
}
