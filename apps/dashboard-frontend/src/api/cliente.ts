/**
 * Cliente HTTP hacia dashboard-backend: la única puerta del frontend al servidor.
 *
 * La sesión viaja en cookies HttpOnly que el backend pone y lee; acá solo se pide `credentials: "include"`.
 * El JavaScript nunca ve ni guarda un token.
 *
 * El negocio con el que se opera viaja aparte, en `X-Negocio-Id` (`negocioActivo.ts`).
 */
import { negocioActivo } from "./negocioActivo";


export class ErrorApi extends Error {
  readonly estado: number;
  readonly codigo: string;
  /** Campos extra del `detail` del backend (por ejemplo `cliente_id` de un 409 `cliente_duplicado`). */
  readonly detalle: Readonly<Record<string, unknown>>;
  /** Segundos que indicó el header `Retry-After` (429). `null` si no vino o no es un número. */
  readonly reintentarEnSeg: number | null;

  constructor(
    estado: number,
    codigo: string,
    mensaje: string,
    detalle: Record<string, unknown> = {},
    reintentarEnSeg: number | null = null,
  ) {
    super(mensaje);
    this.name = "ErrorApi";
    this.estado = estado;
    this.codigo = codigo;
    this.detalle = detalle;
    this.reintentarEnSeg = reintentarEnSeg;
  }
}

export const URL_API: string = (import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "");

interface Opciones {
  metodo?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  cuerpo?: unknown;
  /** Cuerpo binario (por ejemplo una imagen): viaja tal cual y su tipo es el `Content-Type`. Excluye a `cuerpo`. */
  binario?: Blob;
  /** Cabeceras extra (por ejemplo `Idempotency-Key`). No se usan para credenciales: la sesión es una cookie. */
  cabeceras?: Readonly<Record<string, string>>;
}

function esObjeto(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null;
}

async function errorDeRespuesta(r: Response): Promise<ErrorApi> {
  const esValidacion = r.status === 422;
  let codigo = esValidacion ? "datos_invalidos" : "error_desconocido";
  let mensaje = esValidacion ? "Revisá los datos ingresados" : "No se pudo completar la operación";
  let detalleExtra: Record<string, unknown> = {};
  try {
    const cuerpo: unknown = await r.json();
    const detalle = esObjeto(cuerpo) ? cuerpo["detail"] : undefined;
    if (esObjeto(detalle) && !Array.isArray(detalle)) {
      if (typeof detalle["codigo"] === "string") codigo = detalle["codigo"];
      if (typeof detalle["mensaje"] === "string") mensaje = detalle["mensaje"];
      detalleExtra = { ...detalle };
    }
  } catch {
    // Cuerpo vacío o no JSON: se queda con el mensaje genérico.
  }
  const cabecera = r.headers.get("Retry-After");
  const espera = Number(cabecera);
  const reintentarEnSeg = cabecera !== null && Number.isFinite(espera) && espera > 0 ? espera : null;
  return new ErrorApi(r.status, codigo, mensaje, detalleExtra, reintentarEnSeg);
}

/** Rutas de `/auth/` que sí renuevan ante un 401: el resto (login, MFA, invitación, logout, refrescar) no. */
const RUTAS_AUTH_CON_REFRESH = new Set(["/auth/sesion", "/auth/negocios"]);
const PREFIJOS_AUTH_CON_REFRESH = ["/auth/negocios/", "/auth/invitaciones/"];

function dispararRefresh(ruta: string): boolean {
  if (!ruta.startsWith("/auth/") || RUTAS_AUTH_CON_REFRESH.has(ruta)) return true;
  return PREFIJOS_AUTH_CON_REFRESH.some((prefijo) => ruta.startsWith(prefijo));
}

/** El negocio de la pestaña ya no sirve para operar: o no se eligió ninguno, o la cuenta perdió el acceso a él. */
export interface NegocioPerdido {
  codigo: "negocio_no_elegido" | "negocio_no_disponible";
  /** El que se mandó en el pedido rechazado. */
  negocio: string | null;
}

let alPerderNegocio: ((perdido: NegocioPerdido) => void) | null = null;

/** La app registra acá qué hacer cuando un pedido de datos rechaza el negocio. Devuelve cómo desregistrarse. */
export function registrarAlPerderNegocio(callback: (perdido: NegocioPerdido) => void): () => void {
  alPerderNegocio = callback;
  return () => {
    if (alPerderNegocio === callback) alPerderNegocio = null;
  };
}

/** Las rutas `/auth/` no avisan (cada quien maneja su error), ni tampoco la respuesta tardía de un negocio anterior. */
function avisarSiSeRechazoElNegocio(ruta: string, negocio: string | null, error: ErrorApi): void {
  if (ruta.startsWith("/auth/") || negocio !== negocioActivo()) return;
  if (error.codigo === "negocio_no_elegido" || error.codigo === "negocio_no_disponible")
    alPerderNegocio?.({ codigo: error.codigo, negocio });
}

let refreshEnCurso: Promise<boolean> | null = null;
/** Tras un refresh fallido no se vuelve a intentar hasta que alguna petición salga bien (evita ráfagas contra el rate limit). */
let sesionPerdida = false;
let alPerderSesion: (() => void) | null = null;
let sesiones = 0;

/**
 * Sube al salir, al perder la sesión y al ingresar. Cambia en el momento, antes de que React se entere: quien tiene
 * algo pendiente compara el valor de antes y después, y si cambió no lo repite ni usa su respuesta.
 */
export function contarSesiones(): number {
  return sesiones;
}

/** Ingresos y salidas en curso: mientras haya alguno no se sabe de quién son las cookies. */
let cambiosEnCurso = 0;
/** La persona de la sesión de esta pestaña, según la última vez que se le preguntó al servidor. */
let persona: string | null = null;
let alCambiarDePersona: (() => void) | null = null;

export function recordarPersona(userId: string): void {
  persona = userId;
}

/** La app registra acá qué hacer cuando la sesión renovada es de otra persona (ingresó en otra pestaña). */
export function registrarAlCambiarDePersona(callback: () => void): () => void {
  alCambiarDePersona = callback;
  return () => {
    if (alCambiarDePersona === callback) alCambiarDePersona = null;
  };
}

/**
 * Un ingreso o una salida: espera al refresco en curso y, hasta que termina, ningún 401 lanza otro (sus cookies
 * podrían volver a poner las de quien salió o pisar las de quien entra).
 */
export async function cambiandoDeSesion<T>(pedido: () => Promise<T>): Promise<T> {
  cambiosEnCurso += 1;
  try {
    await terminarRefresco();
    return await pedido();
  } finally {
    cambiosEnCurso -= 1;
  }
}

export function cambiandoseDeSesion(): boolean {
  return cambiosEnCurso > 0;
}

/**
 * Las cookies son del navegador: tras renovar, la sesión puede ser de quien ingresó en otra pestaña. `false` si no es
 * de la misma persona (o no se puede confirmar que lo sea): la pestaña pasa a la sesión nueva y nada se reenvía.
 */
async function sigueLaMismaPersona(sesion: number): Promise<boolean> {
  if (persona === null) return true;
  const r = await enviar("/auth/sesion", "GET", undefined, null);
  if (sesion !== sesiones) return false;
  if (r.ok) {
    const actual: unknown = await r.json();
    if (esObjeto(actual) && actual["user_id"] === persona) return true;
  } else if (r.status !== 401 && r.status !== 403) throw await errorDeRespuesta(r);
  cambiarDeSesion();
  alCambiarDePersona?.();
  return false;
}

/** Lo anterior ya no es de quien esté en la pantalla: ni se renueva por él ni vale el refresco que haya en curso. */
export function cambiarDeSesion(): void {
  sesiones += 1;
  persona = null;
  refreshEnCurso = null;
}

/**
 * Espera a que termine el refresco en curso, haya salido como haya salido. Antes de ingresar o de salir: si
 * contestara después, sus cookies pisarían las nuevas.
 */
export async function terminarRefresco(): Promise<void> {
  await refreshEnCurso?.catch(() => undefined);
}

/** La app registra acá qué hacer cuando el refresh falla (llevar al login). Devuelve cómo desregistrarse. */
export function registrarAlPerderSesion(callback: () => void): () => void {
  alPerderSesion = callback;
  return () => {
    if (alPerderSesion === callback) alPerderSesion = null;
  };
}

/**
 * Un único `POST /auth/refrescar` compartido por todas las peticiones que reciben 401 a la vez.
 *
 * Un 429 (el tope de refrescos) no dice nada de la sesión: no se la da por perdida, y todas las peticiones que
 * esperaban fallan con ese `ErrorApi`, con su `reintentarEnSeg`. La próxima vuelve a intentar el refresco.
 */
function renovarSesion(): Promise<boolean> {
  if (refreshEnCurso) return refreshEnCurso;
  const sesion = sesiones;
  const promesa: Promise<boolean> = (async () => {
    const negocio = negocioActivo();
    let r: Response | null = null;
    try {
      r = await fetch(`${URL_API}/auth/refrescar`, {
        method: "POST",
        credentials: "include",
        headers: negocio === null ? {} : { "X-Negocio-Id": negocio },
      });
    } catch {
      // Sin conexión: se trata como refresh fallido, sin reintentar.
    }
    // La sesión cambió mientras se renovaba: el resultado no dice nada de la de ahora.
    if (sesion !== sesiones) return false;
    if (r?.ok) return sigueLaMismaPersona(sesion);
    if (r?.status === 429) throw await errorDeRespuesta(r);
    sesionPerdida = true;
    sesiones += 1;
    persona = null;
    alPerderSesion?.();
    return false;
  })().finally(() => {
    if (refreshEnCurso === promesa) refreshEnCurso = null;
  });
  refreshEnCurso = promesa;
  return promesa;
}

/**
 * El refresco pedido a propósito (tras aceptar una invitación): ocupa el lugar del compartido, así los 401 lo esperan
 * y también `terminarRefresco`, antes de ingresar o salir.
 */
export async function renovandoEnComun<T>(pedido: () => Promise<T>): Promise<T> {
  while (refreshEnCurso) await terminarRefresco();
  if (cambiosEnCurso > 0) throw new ErrorApi(401, "sesion_cambiada", "La sesión cambió. Probá de nuevo.");
  const sesion = sesiones;
  const respuesta = pedido();
  const promesa: Promise<boolean> = respuesta.then(
    () => (sesion === sesiones ? sigueLaMismaPersona(sesion) : false),
    (e: unknown) => {
      if (e instanceof ErrorApi && e.estado === 429) throw e;
      return false;
    },
  );
  refreshEnCurso = promesa;
  const soltar = () => {
    if (refreshEnCurso === promesa) refreshEnCurso = null;
  };
  void promesa.then(soltar, soltar);
  const valor = await respuesta;
  await promesa;
  return valor;
}

async function enviar(
  ruta: string,
  metodo: string,
  cuerpo: unknown,
  negocio: string | null,
  binario?: Blob,
  cabeceras: Readonly<Record<string, string>> = {},
): Promise<Response> {
  try {
    if (binario !== undefined) {
      return await fetch(`${URL_API}${ruta}`, {
        method: metodo,
        credentials: "include",
        headers: {
          ...cabeceras,
          ...(negocio === null ? {} : { "X-Negocio-Id": negocio }),
          "Content-Type": binario.type,
        },
        body: binario,
      });
    }
    return await fetch(`${URL_API}${ruta}`, {
      method: metodo,
      credentials: "include",
      headers: {
        ...cabeceras,
        ...(negocio === null ? {} : { "X-Negocio-Id": negocio }),
        ...(cuerpo === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: cuerpo === undefined ? undefined : JSON.stringify(cuerpo),
    });
  } catch {
    throw new ErrorApi(0, "sin_conexion", "No se pudo conectar con el servidor");
  }
}

/** Hace la petición (con el refresh ante un 401) y devuelve la respuesta ya validada como `ok`. */
async function ejecutar(
  ruta: string,
  metodo: string,
  cuerpo: unknown,
  binario?: Blob,
  cabeceras?: Readonly<Record<string, string>>,
): Promise<Response> {
  // El negocio se toma una sola vez: el reintento no puede caer en otro si la pestaña cambió mientras tanto.
  const negocio = negocioActivo();
  const sesion = sesiones;
  let respuesta = await enviar(ruta, metodo, cuerpo, negocio, binario, cabeceras);
  // El 401 llega antes de ejecutar nada, así que reintentar una vez cualquier método es seguro.
  if (respuesta.status === 401 && dispararRefresh(ruta) && !sesionPerdida && sesion === sesiones && cambiosEnCurso === 0) {
    if ((await renovarSesion()) && sesion === sesiones)
      respuesta = await enviar(ruta, metodo, cuerpo, negocio, binario, cabeceras);
  }
  if (sesion !== sesiones && dispararRefresh(ruta)) {
    // Salió con una sesión que ya no está: no avisa nada a la app y su respuesta no llega a quien la pidió. El 401
    // propio se deja como vino (es el que descubre que la sesión venció).
    if (respuesta.status === 401) throw await errorDeRespuesta(respuesta);
    throw new ErrorApi(401, "sesion_cambiada", "La sesión cambió. Probá de nuevo.");
  }
  if (respuesta.ok) sesionPerdida = false;
  else {
    const error = await errorDeRespuesta(respuesta);
    avisarSiSeRechazoElNegocio(ruta, negocio, error);
    throw error;
  }
  return respuesta;
}

/**
 * Pide una ruta que responde con cuerpo JSON. `T` es el modelo de respuesta del contrato generado
 * (`./tipos`): el cuerpo no se valida en ejecución, así que `T` lo fija el contrato y no un tipo escrito a mano.
 */
export async function solicitar<T>(
  ruta: string,
  { metodo = "GET", cuerpo, binario, cabeceras }: Opciones = {},
): Promise<T> {
  const respuesta = await ejecutar(ruta, metodo, cuerpo, binario, cabeceras);
  return await respuesta.json();
}

/** Pide una ruta que responde 204 sin cuerpo (borrados, logout). */
export async function solicitarSinContenido(ruta: string, { metodo = "GET", cuerpo }: Opciones = {}): Promise<void> {
  await ejecutar(ruta, metodo, cuerpo);
}

/** Solo para tests: deja el módulo como recién cargado. */
export function reiniciarEstadoDeRefresh(): void {
  refreshEnCurso = null;
  sesionPerdida = false;
  alPerderSesion = null;
  cambiosEnCurso = 0;
  persona = null;
  alCambiarDePersona = null;
  alPerderNegocio = null;
}
