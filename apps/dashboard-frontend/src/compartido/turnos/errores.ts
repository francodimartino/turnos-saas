import { ErrorApi } from "../../api/cliente";
import { erroresDeApi } from "../errores";

export const MENSAJE_HORARIO_OCUPADO =
  "Ese horario está ocupado: el profesional ya tiene otro turno que se superpone. Elegí otro horario.";

export const MENSAJE_NO_GUARDADO = "No se guardó. Probá de nuevo.";
export const MENSAJE_HORARIO_PEDIDO_OCUPADO = "Ese horario ya no está libre.";

/** Se cortó la red o falló el servidor: no hay un conflicto que explicar, solo que no se guardó. */
export const noSeGuardo = (e: unknown): boolean => e instanceof ErrorApi && (e.codigo === "sin_conexion" || e.estado >= 500);

/**
 * No se sabe si el servidor llegó a aplicar la acción: corte de red, 5xx, respuesta ilegible o un pedido con la misma
 * clave todavía en curso. Un 4xx, en cambio, es un rechazo seguro.
 */
export const esIncierto = (e: unknown): boolean =>
  !(e instanceof ErrorApi) || e.estado === 0 || e.estado >= 500 || e.codigo === "pedido_en_curso";

/** Texto único para mostrar un error de una acción sobre turnos o packs. */
export function textoError(e: unknown): string {
  if (noSeGuardo(e)) return MENSAJE_NO_GUARDADO;
  if (e instanceof ErrorApi && e.codigo === "horario_ocupado") return MENSAJE_HORARIO_OCUPADO;
  if (e instanceof ErrorApi && e.codigo === "cambio_no_pendiente") return MENSAJE_CAMBIO_NO_PENDIENTE;
  if (e instanceof ErrorApi && e.codigo === "cambio_vencido") return MENSAJE_CAMBIO_VENCIDO;
  if (e instanceof ErrorApi && e.codigo === "turno_vencido") return MENSAJE_PEDIDO_VENCIDO;
  if (e instanceof ErrorApi && e.codigo === "operacion_concurrente") return MENSAJE_OPERACION_CONCURRENTE;
  const { general, campos } = erroresDeApi(e);
  return general ?? (Object.values(campos).join(" ") || "No se pudo completar la operación");
}

/** Textos para el estado del aviso al cliente que devuelve el servidor; los estados que no necesitan nada (`programado`: se envía al instante; `no_aplica`) no figuran. Son los valores de `aviso` del backend. */
const AVISO_AL_CLIENTE: Record<string, string> = {
  pendiente_de_envio: "El aviso al cliente quedó en cola, sin envío inmediato.",
  error: "El cambio se guardó, pero no se pudo avisar al cliente en este momento.",
  sin_integracion: "El cambio se guardó, pero no hay una integración configurada para avisarle al cliente.",
  cliente_anonimizado: "El cambio se guardó. El cliente fue anonimizado, así que no se le avisó.",
  sin_canal: "El cambio se guardó. El cliente no tiene un canal verificado, así que no se le avisó.",
};

/** Estados del aviso que no necesitan un texto: se envía al instante o no corresponde avisar. */
const AVISOS_SIN_TEXTO = ["programado", "no_aplica"];

/** Todos los valores de `aviso` que puede devolver el backend; un test los compara con el código del servidor. */
export const ESTADOS_DE_AVISO: readonly string[] = [...Object.keys(AVISO_AL_CLIENTE), ...AVISOS_SIN_TEXTO];

/** Aviso (no error) cuando el cambio se guardó pero Calendar no se pudo sincronizar o el cliente no recibió el aviso al instante. */
export function avisoDeResultado(r: { calendario?: { estado: string }; aviso?: string } | undefined): string | null {
  const textos = [
    r?.calendario?.estado === "error"
      ? "El cambio se guardó, pero no se pudo actualizar Google Calendar. Revisá la conexión del calendario."
      : null,
    r?.aviso === undefined ? null : (AVISO_AL_CLIENTE[r.aviso] ?? null),
  ].filter((t) => t !== null);
  return textos.length > 0 ? textos.join(" ") : null;
}

/** Mensajes de los conflictos de un cambio de horario pendiente (cada uno con su código del servidor). */
export const MENSAJE_CAMBIO_NO_PENDIENTE =
  "Ese turno ya no tiene un cambio de horario pendiente: alguien lo resolvió antes. Se actualizó la lista.";
export const MENSAJE_CAMBIO_VENCIDO =
  "El cambio de horario venció o el turno ya empezó: no se puede aprobar. Podés rechazarlo para conservar el horario original.";
export const MENSAJE_PEDIDO_VENCIDO = "Este pedido ya venció. El horario quedó libre.";
export const MENSAJE_OPERACION_CONCURRENTE = "Otro cambio sobre este turno está en curso. Esperá unos segundos y volvé a intentar.";
