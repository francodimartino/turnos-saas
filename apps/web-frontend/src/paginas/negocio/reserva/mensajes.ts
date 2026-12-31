import { ErrorApi, ErrorRed } from "../../../api/cliente";
import type { FalloAlPedirCodigo } from "../../../compartido/acceso/mensajes";
import { conEspera, deRed, GENERICO } from "../../../compartido/mensajesDeError";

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
  /** El intento anterior ya no sirve (el turno terminó o la clave no corresponde): se reserva de nuevo con una clave nueva. */
  | { tipo: "nueva_clave"; mensaje: string }
  /** El servidor no contestó a tiempo: la reserva pudo haberse hecho. Reintentar es seguro (misma clave) y Mis turnos lo confirma. */
  | { tipo: "incierto"; mensaje: string }
  /** Falla transitoria: se puede reintentar el mismo pedido. */
  | { tipo: "reintentar"; mensaje: string };

export function falloAlReservar(e: unknown): FalloAlReservar {
  if (e instanceof ErrorRed && e.causa === "tiempo_agotado") {
    return {
      tipo: "incierto",
      mensaje: "No pudimos confirmar tu reserva: puede haberse hecho. Reintentá, que no se va a duplicar el turno, o revisá en Mis turnos.",
    };
  }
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
      case "demasiados_intentos":
        return { tipo: "reintentar", mensaje: conEspera("Hay demasiados pedidos a la vez.", e) };
      case "reserva_ya_no_vigente":
        return { tipo: "nueva_clave", mensaje: "Ese turno ya no está vigente: se canceló, venció o ya pasó. Podés reservar de nuevo." };
      case "clave_reutilizada":
      case "clave_idempotencia_invalida":
        return { tipo: "nueva_clave", mensaje: "No pudimos retomar el intento anterior. Reservá de nuevo." };
      case "reintentar_reserva":
      case "reserva_no_completada":
        return { tipo: "reintentar", mensaje: "No pudimos terminar de confirmar tu reserva. Reintentá: no se va a duplicar el turno." };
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

/**
 * Aviso por email del resultado de una reserva. `emailEnmascarado` es el que manda el servidor (nunca el completo): se
 * muestra tal cual. Sin email (ausente, vacío o solo espacios) no hay aviso, para no prometer un envío a nadie.
 */
export function avisoDeEmail(estado: string, emailEnmascarado: string | null): string | null {
  const email = emailEnmascarado?.trim() ?? "";
  if (email === "") return null;
  return estado === "pending" ? `Te avisaremos por email a ${email} cuando el negocio confirme.` : `Te enviamos la confirmación a ${email}.`;
}

/** La verificación anti-robots falló o venció. */
export const FALLA_DE_VERIFICACION = "No pudimos verificar que sos una persona. Probá de nuevo.";
export const FALTA_LA_VERIFICACION = "Falta la verificación. Completá el recuadro.";

/** El texto de un pedido de código que no salió: el del servidor si dice algo propio (un tope, la verificación). */
export function textoDelPedido(fallo: FalloAlPedirCodigo): string {
  return fallo.mensaje === GENERICO || fallo.mensaje === "" ? "No pudimos mandar el código. Probá de nuevo." : fallo.mensaje;
}
