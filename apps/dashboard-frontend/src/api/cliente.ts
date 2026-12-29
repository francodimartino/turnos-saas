/**
 * Cliente HTTP hacia dashboard-backend: la única puerta del frontend al servidor.
 *
 * La sesión viaja en cookies HttpOnly que el backend pone y lee; acá solo se pide `credentials: "include"`.
 * El JavaScript nunca ve ni guarda un token.
 */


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
const RUTAS_AUTH_CON_REFRESH = new Set(["/auth/sesion"]);

function dispararRefresh(ruta: string): boolean {
  return !ruta.startsWith("/auth/") || RUTAS_AUTH_CON_REFRESH.has(ruta);
}

let refreshEnCurso: Promise<boolean> | null = null;
/** Tras un refresh fallido no se vuelve a intentar hasta que alguna petición salga bien (evita ráfagas contra el rate limit). */
let sesionPerdida = false;
let alPerderSesion: (() => void) | null = null;
let perdidasDeSesion = 0;

/**
 * Cuántas veces falló un refresh. Cambia en el momento, antes de que React se entere: quien tiene una acción
 * pendiente compara el valor de antes y después para no repetirla sin sesión.
 */
export function contarPerdidasDeSesion(): number {
  return perdidasDeSesion;
}

/** La app registra acá qué hacer cuando el refresh falla (llevar al login). Devuelve cómo desregistrarse. */
export function registrarAlPerderSesion(callback: () => void): () => void {
  alPerderSesion = callback;
  return () => {
    if (alPerderSesion === callback) alPerderSesion = null;
  };
}

/** Un único `POST /auth/refrescar` compartido por todas las peticiones que reciben 401 a la vez. */
function renovarSesion(): Promise<boolean> {
  if (refreshEnCurso) return refreshEnCurso;
  refreshEnCurso = (async () => {
    try {
      const r = await fetch(`${URL_API}/auth/refrescar`, { method: "POST", credentials: "include" });
      if (r.ok) return true;
    } catch {
      // Sin conexión: se trata como refresh fallido, sin reintentar.
    }
    sesionPerdida = true;
    perdidasDeSesion += 1;
    alPerderSesion?.();
    return false;
  })().finally(() => {
    refreshEnCurso = null;
  });
  return refreshEnCurso;
}

async function enviar(
  ruta: string,
  metodo: string,
  cuerpo: unknown,
  binario?: Blob,
  cabeceras: Readonly<Record<string, string>> = {},
): Promise<Response> {
  try {
    if (binario !== undefined) {
      return await fetch(`${URL_API}${ruta}`, {
        method: metodo,
        credentials: "include",
        headers: { ...cabeceras, "Content-Type": binario.type },
        body: binario,
      });
    }
    return await fetch(`${URL_API}${ruta}`, {
      method: metodo,
      credentials: "include",
      headers: cuerpo === undefined ? cabeceras : { ...cabeceras, "Content-Type": "application/json" },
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
  let respuesta = await enviar(ruta, metodo, cuerpo, binario, cabeceras);
  // El 401 llega antes de ejecutar nada, así que reintentar una vez cualquier método es seguro.
  if (respuesta.status === 401 && dispararRefresh(ruta) && !sesionPerdida) {
    if (await renovarSesion()) respuesta = await enviar(ruta, metodo, cuerpo, binario, cabeceras);
  }
  if (respuesta.ok) sesionPerdida = false;
  else throw await errorDeRespuesta(respuesta);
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
}
