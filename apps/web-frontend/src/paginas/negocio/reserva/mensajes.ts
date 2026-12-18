import { ErrorApi, ErrorRed } from "../../../api/cliente";

/** Texto del tiempo de espera de un `Retry-After`: "30 segundos", "2 minutos". */
export function textoEspera(segundos: number): string {
  if (segundos < 60) return `${segundos} ${segundos === 1 ? "segundo" : "segundos"}`;
  const minutos = Math.ceil(segundos / 60);
  return `${minutos} ${minutos === 1 ? "minuto" : "minutos"}`;
}

const SIN_CONEXION = "No hay conexión con el servidor. Revisá tu internet e intentá de nuevo.";
const TIEMPO_AGOTADO = "El servidor tardó demasiado en responder. Intentá de nuevo.";
const GENERICO = "Algo salió mal. Probá de nuevo en unos instantes.";

function deRed(e: unknown): string | null {
  if (!(e instanceof ErrorRed)) return null;
  if (e.causa === "sin_conexion") return SIN_CONEXION;
  if (e.causa === "tiempo_agotado") return TIEMPO_AGOTADO;
  return GENERICO;
}

/** Espera pedida por el servidor, si la hay: " Probá de nuevo en 30 segundos." */
function conEspera(base: string, e: ErrorApi): string {
  return e.reintentarEnSeg === null ? `${base} Probá de nuevo en unos instantes.` : `${base} Probá de nuevo en ${textoEspera(e.reintentarEnSeg)}.`;
}

export interface FalloAlPedirCodigo {
  mensaje: string;
  /** El problema es el email escrito (se marca el campo). */
  campoEmail: boolean;
}

/** `POST /codigos`: 400 turnstile_invalido, 422 email_invalido o parametros_invalidos, 429 demasiados_pedidos, 503 y red. */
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

/** Qué pasa con la pantalla cuando `POST /reservas` falla. */
export type FalloAlReservar =
  /** El horario ya no está libre: hay que elegir otro. */
  | { tipo: "ocupado"; mensaje: string }
  /** El horario ya no se puede reservar (venció, falta muy poco o quedó fuera de rango): hay que elegir otro. */
  | { tipo: "vencido"; mensaje: string }
  /** La sesión venció: hay que pedir un código nuevo. */
  | { tipo: "sesion"; mensaje: string }
  /** Faltan datos de la ficha o alguno es inválido: se muestra el formulario. */
  | { tipo: "datos"; mensaje: string; campo: "nombre" | "telefono" | "aceptaPolitica" | null }
  /** La política cambió desde que se abrió la página: hay que recargarla. */
  | { tipo: "politica"; mensaje: string }
  /** Sin salida por ahora (tope de turnos, demasiadas reservas): se informa. */
  | { tipo: "informar"; mensaje: string }
  /** Falla transitoria: se puede reintentar el mismo pedido. */
  | { tipo: "reintentar"; mensaje: string };

export function falloAlReservar(e: unknown): FalloAlReservar {
  const red = deRed(e);
  if (red !== null) return { tipo: "reintentar", mensaje: red };
  if (e instanceof ErrorApi) {
    switch (e.codigo) {
      case "horario_ocupado":
        return { tipo: "ocupado", mensaje: "Ese horario se acaba de ocupar. Elegí otro." };
      case "anticipacion_insuficiente":
      case "fecha_fuera_de_rango":
      case "inicio_invalido":
      case "horario_pasado":
        return { tipo: "vencido", mensaje: "Ese horario ya no se puede reservar. Elegí otro." };
      case "sesion_invalida":
        return { tipo: "sesion", mensaje: "Tu sesión venció. Pedí un código nuevo para confirmar la reserva." };
      case "datos_requeridos":
        return { tipo: "datos", mensaje: "Para reservar necesitamos tu nombre y tu teléfono.", campo: null };
      case "consentimiento_requerido":
        return { tipo: "datos", mensaje: "Para reservar tenés que aceptar la política de privacidad.", campo: "aceptaPolitica" };
      case "nombre_invalido":
        return { tipo: "datos", mensaje: "El nombre no es válido. Revisalo.", campo: "nombre" };
      case "telefono_invalido":
        return { tipo: "datos", mensaje: "El teléfono no es válido. Revisalo.", campo: "telefono" };
      case "politica_desactualizada":
        return { tipo: "politica", mensaje: "La política de privacidad cambió mientras reservabas. Recargá la página para leerla y volvé a intentar." };
      case "tope_de_turnos_activos":
        return { tipo: "informar", mensaje: "Ya tenés el máximo de turnos activos en este negocio. Cancelá uno para reservar otro." };
      case "demasiadas_reservas":
        return { tipo: "informar", mensaje: conEspera("Hiciste demasiadas reservas en poco tiempo.", e) };
      case "no_disponible":
      case "no_encontrado":
        return { tipo: "informar", mensaje: "Ese servicio o profesional ya no está disponible. Actualizá la página para ver los datos al día." };
    }
    if (e.estado === 503) return { tipo: "reintentar", mensaje: conEspera("El servicio no está disponible en este momento.", e) };
    if (e.codigo === "origen_no_permitido") {
      return { tipo: "informar", mensaje: "No pudimos enviar el pedido desde esta dirección. Abrí la página de nuevo." };
    }
  }
  return { tipo: "reintentar", mensaje: "No pudimos confirmar tu reserva. Probá de nuevo en unos instantes." };
}
