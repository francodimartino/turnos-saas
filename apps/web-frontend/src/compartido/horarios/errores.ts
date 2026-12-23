import { ErrorApi, ErrorRed } from "../../api/cliente";

const GENERICO = "No pudimos cargar los horarios. Probá de nuevo en unos instantes.";

/** Qué se le dice a la persona por cada código con el que el backend rechaza un pedido de horarios. */
const POR_CODIGO: Readonly<Record<string, string>> = {
  no_disponible: "Esta página dejó de estar disponible.",
  no_encontrado: "Ese servicio o profesional ya no está disponible. Actualizá la página para ver los datos al día.",
  fecha_fuera_de_rango: "Esas fechas ya no se pueden consultar. Reintentá para ver los días al día.",
  negocio_inexistente: "Esta página dejó de estar disponible.",
  anticipacion_maxima_no_disponible: "No pudimos consultar los horarios en este momento.",
  fecha_invalida: GENERICO,
  rango_invalido: GENERICO,
  rango_demasiado_grande: GENERICO,
  parametros_invalidos: GENERICO,
  base_no_disponible: "El servicio está con problemas en este momento.",
  servicio_ocupado: "Hay mucha gente consultando a la vez.",
  error_interno: "Algo salió mal de nuestro lado.",
};

/** Texto para la persona ante un error al pedir horarios . */
export function mensajeDeErrorDeHorarios(e: unknown): string {
  if (e instanceof ErrorRed) {
    if (e.causa === "sin_conexion") return "No hay conexión con el servidor. Revisá tu internet e intentá de nuevo.";
    if (e.causa === "tiempo_agotado") return "El servidor tardó demasiado en responder. Intentá de nuevo.";
    return GENERICO;
  }
  if (e instanceof ErrorApi) {
    const base = POR_CODIGO[e.codigo] ?? GENERICO;
    if (e.estado === 503 && e.reintentarEnSeg !== null) {
      return `${base} Probá de nuevo en ${e.reintentarEnSeg} ${e.reintentarEnSeg === 1 ? "segundo" : "segundos"}.`;
    }
    if (e.estado === 503) return `${base} Probá de nuevo en unos segundos.`;
    return base;
  }
  return GENERICO;
}
