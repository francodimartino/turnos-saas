/**
 * Cliente HTTP hacia web-backend: la única puerta de la web al servidor.
 *
 * La sesión (cuando la haya) viaja en una cookie `HttpOnly` por negocio que el backend pone y lee; acá solo se pide
 * `credentials: "include"`. El JavaScript nunca ve ni guarda un token, y no se manda `Authorization`.
 */

import { urlApi } from "./entorno";
import { registrarFechaDelServidor } from "./relojDelServidor";

/** Tiempo máximo de un pedido antes de darlo por perdido. */
export const TIEMPO_MAXIMO_MS = 15_000;

/** Un horario libre cercano que el servidor ofrece junto con `horario_ocupado`. */
export interface Alternativa {
  inicio: string;
  fin: string;
  profesionalId: string;
  profesional: string;
}

export interface HorarioOcupado {
  alternativas: readonly Alternativa[];
  /** El profesional pedido no tiene ningún horario libre y las alternativas son de otros. */
  deOtros: boolean;
}

/** Un error que el backend declaró: `{detail: {codigo, mensaje, ...}}` con el estado HTTP que lo acompañó. */
export class ErrorApi extends Error {
  readonly estado: number;
  readonly codigo: string;
  /** Nombres de los campos inválidos (`parametros_invalidos`). Vacío si no aplica. */
  readonly campos: readonly string[];
  /** Horas del plazo del negocio (`fuera_de_plazo`). */
  readonly horasPlazo: number | null;
  /** El contacto del local (`fuera_de_plazo` desde el enlace de un turno). */
  readonly contacto: string | null;
  /** Cuál de los topes se alcanzó (`demasiados_cambios`: `turno` o `cliente`). */
  readonly motivo: string | null;
  /** Dirección vigente del negocio (`slug_redirigido`). */
  readonly slugVigente: string | null;
  /** Segundos que indicó `Retry-After` (429 y 503). `null` si no vino o no es un número. */
  readonly reintentarEnSeg: number | null;

  /** Lo que acompaña a `horario_ocupado`. `null` si no vino. */
  readonly ocupado: HorarioOcupado | null;

  constructor(
    estado: number,
    codigo: string,
    mensaje: string,
    extra: { campos?: readonly string[]; horasPlazo?: number | null; contacto?: string | null; motivo?: string | null; slugVigente?: string | null; reintentarEnSeg?: number | null; ocupado?: HorarioOcupado | null } = {},
  ) {
    super(mensaje);
    this.name = "ErrorApi";
    this.estado = estado;
    this.codigo = codigo;
    this.campos = extra.campos ?? [];
    this.horasPlazo = extra.horasPlazo ?? null;
    this.contacto = extra.contacto ?? null;
    this.motivo = extra.motivo ?? null;
    this.slugVigente = extra.slugVigente ?? null;
    this.reintentarEnSeg = extra.reintentarEnSeg ?? null;
    this.ocupado = extra.ocupado ?? null;
  }
}

/** Por qué no hubo una respuesta utilizable: sin conexión, sin respuesta a tiempo o un cuerpo que no es JSON. */
export type CausaDeRed = "sin_conexion" | "tiempo_agotado" | "respuesta_invalida";

/** Falla de la comunicación, no del negocio: la red cayó, el servidor no contestó a tiempo o contestó algo que no es JSON. */
export class ErrorRed extends Error {
  readonly causa: CausaDeRed;

  constructor(causa: CausaDeRed) {
    super(MENSAJES_DE_RED[causa]);
    this.name = "ErrorRed";
    this.causa = causa;
  }
}

const MENSAJES_DE_RED: Record<CausaDeRed, string> = {
  sin_conexion: "No se pudo conectar con el servidor",
  tiempo_agotado: "El servidor tardó demasiado en responder",
  respuesta_invalida: "El servidor respondió algo que no se entiende",
};

type Metodo = "GET" | "POST" | "PATCH" | "DELETE";

interface Opciones {
  metodo?: Metodo;
  /** Cuerpo JSON. */
  cuerpo?: unknown;
  /** Parámetros de la query (los `undefined` se omiten). */
  consulta?: Readonly<Record<string, string | undefined>>;
  /** Cabeceras extra (por ejemplo `Idempotency-Key`). No se usan para credenciales: la sesión es una cookie. */
  cabeceras?: Readonly<Record<string, string>>;
  /** Cancela el pedido (por ejemplo cuando la pantalla ya no necesita la respuesta). La cancelación no es un error de red. */
  senal?: AbortSignal;
  tiempoMaximoMs?: number;
}

/** Lee el cuerpo como JSON; si no lo es (o se corta), lanza `ErrorRed`. */
type LectorJson = <U>() => Promise<U>;

function esObjeto(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function segundosDeEspera(cabecera: string | null): number | null {
  const espera = Number(cabecera);
  return cabecera !== null && Number.isFinite(espera) && espera > 0 ? espera : null;
}

function horarioOcupado(detalle: Record<string, unknown>): HorarioOcupado | null {
  const lista = detalle["alternativas"];
  if (!Array.isArray(lista)) return null;
  const alternativas = lista.flatMap((a) =>
    esObjeto(a) && typeof a["inicio"] === "string" && typeof a["fin"] === "string" && typeof a["profesional_id"] === "string" && typeof a["profesional"] === "string"
      ? [{ inicio: a["inicio"], fin: a["fin"], profesionalId: a["profesional_id"], profesional: a["profesional"] }]
      : [],
  );
  return { alternativas, deOtros: detalle["de_otros_profesionales"] === true };
}

/** Convierte una respuesta que no es 2xx en `ErrorApi`; el cuerpo lo entrega `leerJson`. */
async function errorDeRespuesta(r: Response, leerJson: LectorJson): Promise<ErrorApi> {
  const cuerpo = await leerJson<unknown>();
  const detalle = esObjeto(cuerpo) ? cuerpo["detail"] : undefined;
  const reintentarEnSeg = segundosDeEspera(r.headers.get("Retry-After"));
  if (!esObjeto(detalle)) {
    return new ErrorApi(r.status, "error_desconocido", "No se pudo completar la operación", { reintentarEnSeg });
  }
  const codigo = typeof detalle["codigo"] === "string" ? detalle["codigo"] : "error_desconocido";
  const mensaje = typeof detalle["mensaje"] === "string" ? detalle["mensaje"] : "No se pudo completar la operación";
  const campos = Array.isArray(detalle["campos"]) ? detalle["campos"].filter((c): c is string => typeof c === "string") : [];
  const horasPlazo = typeof detalle["horas_plazo"] === "number" ? detalle["horas_plazo"] : null;
  const contacto = typeof detalle["contacto"] === "string" ? detalle["contacto"] : null;
  const motivo = typeof detalle["motivo"] === "string" ? detalle["motivo"] : null;
  const slugVigente = typeof detalle["slug_vigente"] === "string" ? detalle["slug_vigente"] : null;
  return new ErrorApi(r.status, codigo, mensaje, { campos, horasPlazo, contacto, motivo, slugVigente, reintentarEnSeg, ocupado: horarioOcupado(detalle) });
}

function direccion(ruta: string, consulta: Opciones["consulta"]): string {
  const params = new URLSearchParams();
  for (const [nombre, valor] of Object.entries(consulta ?? {})) {
    if (valor !== undefined) params.set(nombre, valor);
  }
  const query = params.toString();
  return `${urlApi()}${ruta}${query === "" ? "" : `?${query}`}`;
}

/**
 * Hace el pedido, valida que sea 2xx y entrega la respuesta a `leer` (todo dentro del tiempo máximo).
 *
 * `fetch` sigue solo el 301 de un slug anterior (es un GET entre orígenes que el backend responde con CORS): quien
 * llama recibe la respuesta del negocio vigente.
 */
async function ejecutar<T>(
  ruta: string,
  { metodo = "GET", cuerpo, cabeceras, consulta, senal, tiempoMaximoMs = TIEMPO_MAXIMO_MS }: Opciones,
  leer: (leerJson: LectorJson) => Promise<T>,
): Promise<T> {
  const control = new AbortController();
  let vencio = false;
  const temporizador = setTimeout(() => {
    vencio = true;
    control.abort();
  }, tiempoMaximoMs);
  const cancelar = () => control.abort(senal?.reason);
  if (senal?.aborted) cancelar();
  senal?.addEventListener("abort", cancelar, { once: true });
  /** La cancelación de quien llama se propaga tal cual; cualquier otro corte es una falla de la red. */
  const falla = (e: unknown, causa: CausaDeRed): unknown => (senal?.aborted ? e : new ErrorRed(vencio ? "tiempo_agotado" : causa));
  try {
    let respuesta: Response;
    try {
      respuesta = await fetch(direccion(ruta, consulta), {
        method: metodo,
        credentials: "include",
        headers: cuerpo === undefined && cabeceras === undefined ? undefined : { ...(cuerpo === undefined ? {} : { "Content-Type": "application/json" }), ...cabeceras },
        body: cuerpo === undefined ? undefined : JSON.stringify(cuerpo),
        signal: control.signal,
      });
    } catch (e) {
      throw falla(e, "sin_conexion");
    }
    registrarFechaDelServidor(respuesta.headers.get("Date"));
    const leerJson: LectorJson = async () => {
      try {
        return await respuesta.json();
      } catch (e) {
        throw falla(e, "respuesta_invalida");
      }
    };
    if (!respuesta.ok) throw await errorDeRespuesta(respuesta, leerJson);
    return await leer(leerJson);
  } finally {
    clearTimeout(temporizador);
    senal?.removeEventListener("abort", cancelar);
  }
}

/** Pide una ruta que responde con cuerpo JSON. `T` es el modelo de la respuesta del contrato generado (`./tipos`); el cuerpo no se valida en ejecución. */
export async function solicitar<T>(ruta: string, opciones: Opciones = {}): Promise<T> {
  return ejecutar(ruta, opciones, (leerJson) => leerJson<T>());
}

/** Pide una ruta que responde 204 sin cuerpo (borrado de los datos propios, cierre de sesión). */
export async function solicitarSinContenido(ruta: string, opciones: Opciones = {}): Promise<void> {
  await ejecutar(ruta, opciones, async () => undefined);
}
