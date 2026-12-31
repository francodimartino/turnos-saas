import { ErrorApi, ErrorRed } from "../../api/cliente";
import { conEspera, deRed } from "../../compartido/mensajesDeError";
import { textoDemasiadosCambios } from "../../compartido/turnos";

export type AccionDeTurno = "cancelar" | "mover";

/** Qué pasa con la pantalla cuando una acción sobre un turno propio falla. */
export type FalloDeTurno =
  /** La sesión venció: hay que pedir un código nuevo (y se sigue con lo que se estaba haciendo). */
  | { tipo: "sesion"; mensaje: string }
  /** Fuera del plazo del negocio o al tope de cambios: hay que contactarlo, sin reintentar. */
  | { tipo: "fuera_de_plazo"; mensaje: string }
  /** El turno cambió (ya no existe, no se puede modificar, ya tiene un cambio pendiente): se actualiza la lista. */
  | { tipo: "actualizar"; mensaje: string }
  /** El horario elegido no sirve: se elige otro. */
  | { tipo: "elegir_otro"; mensaje: string }
  /** Falla transitoria: se puede reintentar. */
  | { tipo: "reintentar"; mensaje: string };

function horas(n: number): string {
  return `${n} ${n === 1 ? "hora" : "horas"}`;
}

/** Texto de "fuera de plazo", con las horas del plazo del negocio si el servidor las informó. */
export function textoFueraDePlazo(accion: AccionDeTurno, horasPlazo: number | null): string {
  const verbo = accion === "cancelar" ? "cancelar" : "mover";
  const base = "Fuera de plazo: contactá al negocio.";
  return horasPlazo === null ? base : `${base} Solo se puede ${verbo} un turno hasta ${horas(horasPlazo)} antes.`;
}

/** Cómo se presenta un error de cancelar, mover o pedir los horarios para mover (los tres comparten códigos). */
export const NO_SE_GUARDO = "No se guardó. Probá de nuevo.";
const NO_COMPLETADO = "No pudimos completar la operación. Probá de nuevo en unos instantes.";

/** `generico`: qué decir ante un rechazo no previsto (al guardar un horario, {@link NO_SE_GUARDO}). */
export function falloDeTurno(e: unknown, accion: AccionDeTurno, generico: string = NO_COMPLETADO): FalloDeTurno {
  const red = deRed(e);
  if (red !== null) return { tipo: "reintentar", mensaje: red };
  if (e instanceof ErrorApi) {
    switch (e.codigo) {
      case "sesion_invalida":
        return { tipo: "sesion", mensaje: "Tu sesión venció. Pedí un código nuevo para seguir." };
      case "fuera_de_plazo":
        return { tipo: "fuera_de_plazo", mensaje: textoFueraDePlazo(accion, e.horasPlazo) };
      case "demasiados_cambios":
        // Tope de movimientos del turno o de la persona: no se arregla reintentando ni con otro horario.
        return { tipo: "fuera_de_plazo", mensaje: textoDemasiadosCambios(e.motivo) };
      case "turno_no_modificable":
        return { tipo: "actualizar", mensaje: "Este turno ya no se puede modificar: ya estaba cancelado o terminó." };
      case "cambio_ya_pendiente":
        return { tipo: "actualizar", mensaje: "Este turno ya tiene un cambio de horario esperando la respuesta del negocio." };
      case "no_encontrado":
        return { tipo: "actualizar", mensaje: "No encontramos ese turno. Puede que ya no exista." };
      case "horario_ocupado":
        return { tipo: "elegir_otro", mensaje: "Ese horario se acaba de ocupar. Elegí otro." };
      case "horario_pasado":
        return { tipo: "elegir_otro", mensaje: "Ese horario ya pasó. Elegí otro." };
      case "horario_sin_cambios":
        return { tipo: "elegir_otro", mensaje: "Elegiste el mismo horario que ya tenés. Elegí otro para moverlo." };
      case "anticipacion_insuficiente":
      case "fecha_fuera_de_rango":
      case "inicio_invalido":
        return { tipo: "elegir_otro", mensaje: "Ese horario ya no se puede reservar. Elegí otro." };
      case "no_disponible":
        return { tipo: "actualizar", mensaje: "Este negocio dejó de estar disponible." };
    }
    if (e.estado === 503) return { tipo: "reintentar", mensaje: conEspera("El servicio no está disponible en este momento.", e) };
  }
  return { tipo: "reintentar", mensaje: generico };
}

/** Por qué no se pudieron traer los turnos (el 401 no es un error: es "sin sesión"). */
export function mensajeAlListar(e: unknown): string {
  const red = deRed(e);
  if (e instanceof ErrorRed && e.causa === "sin_conexion") return "Sin conexión. Revisá internet y probá de nuevo.";
  if (red !== null) return red;
  if (e instanceof ErrorApi && e.estado === 503) return conEspera("El servicio no está disponible en este momento.", e);
  return "No pudimos cargar tus turnos. Tus turnos siguen guardados.";
}
