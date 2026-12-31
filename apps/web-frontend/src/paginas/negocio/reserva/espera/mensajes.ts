import { ErrorApi } from "../../../../api/cliente";
import { conEspera } from "../../../../compartido/mensajesDeError";

/** Qué pasa con la pantalla cuando `POST /lista-espera` falla. */
export type FalloAlAnotar =
  /** No se sabe si quedó anotado (red o servidor): repetir es seguro, el mismo pedido no se duplica. */
  | { tipo: "incierto"; mensaje: string }
  /** La sesión venció: hay que pedir un código nuevo. */
  | { tipo: "sesion"; mensaje: string }
  /** Faltan datos de la ficha o alguno es inválido: se muestra el formulario. */
  | { tipo: "datos"; mensaje: string; campo: "nombre" | "telefono" | "aceptaPolitica" | null }
  /** El día no sirve. */
  | { tipo: "dia"; mensaje: string }
  /** La política cambió desde que se abrió la página: hay que recargarla. */
  | { tipo: "politica"; mensaje: string }
  /** Rechazado con motivo (topes, algo que ya no existe): se informa. */
  | { tipo: "informar"; mensaje: string };

/** Sin respuesta utilizable o un 5xx: el pedido pudo haber llegado al servidor. */
const pudoHaberseHecho = (e: unknown) => !(e instanceof ErrorApi) || e.estado >= 500;

export function falloAlAnotar(e: unknown): FalloAlAnotar {
  if (!(e instanceof ErrorApi) || pudoHaberseHecho(e)) {
    return { tipo: "incierto", mensaje: "No pudimos confirmar si quedaste en la lista. Reintentá: no se va a anotar dos veces." };
  }
  switch (e.codigo) {
    case "sesion_invalida":
      return { tipo: "sesion", mensaje: "Tu sesión venció. Pedí un código nuevo para anotarte." };
    case "datos_requeridos":
      return { tipo: "datos", mensaje: "Para anotarte necesitamos tu nombre y tu teléfono.", campo: null };
    case "consentimiento_requerido":
      return { tipo: "datos", mensaje: "Para anotarte tenés que aceptar la política de privacidad.", campo: "aceptaPolitica" };
    case "nombre_invalido":
      return { tipo: "datos", mensaje: "El nombre no es válido. Revisalo.", campo: "nombre" };
    case "telefono_invalido":
      return { tipo: "datos", mensaje: "El teléfono no es válido. Revisalo.", campo: "telefono" };
    // Estos mensajes del servidor ya dicen lo que hace falta (el de la fecha, cuántos días adelante se puede).
    case "fecha_invalida":
    case "fecha_fuera_de_rango":
      return { tipo: "dia", mensaje: e.message };
    case "tope_de_pedidos_activos":
      return { tipo: "informar", mensaje: e.message };
    case "demasiados_pedidos":
      return { tipo: "informar", mensaje: conEspera("Hiciste demasiados pedidos.", e) };
    case "politica_desactualizada":
      return { tipo: "politica", mensaje: "La política de privacidad cambió mientras te anotabas. Recargá la página para leerla y volvé a intentar." };
    case "no_disponible":
    case "no_encontrado":
      return { tipo: "informar", mensaje: "Ese servicio o profesional ya no está disponible. Actualizá la página para ver los datos al día." };
    case "origen_no_permitido":
      return { tipo: "informar", mensaje: "No pudimos enviar el pedido desde esta dirección. Abrí la página de nuevo." };
  }
  return { tipo: "informar", mensaje: "No pudimos anotarte. Probá de nuevo en unos instantes." };
}

/** Por qué no se confirmó la baja de un pedido (la sesión vencida la resuelve quien llama). */
export function mensajeAlDarDeBaja(e: unknown): string {
  if (!(e instanceof ErrorApi) || pudoHaberseHecho(e)) return "No pudimos confirmar si se dio de baja. Revisá la lista y probá de nuevo.";
  if (e.codigo === "no_encontrado") return "Ese pedido ya no estaba activo.";
  if (e.estado === 429) return conEspera("Hiciste demasiados pedidos.", e);
  return "No pudimos dar de baja el pedido. Probá de nuevo en unos instantes.";
}
