/**
 * Cliente HTTP hacia admin-backend: la única puerta del frontend al servidor.
 *
 * La sesión viaja en cookies HttpOnly que el backend pone y lee; acá solo se pide `credentials: "include"`.
 * El JavaScript nunca ve ni guarda un token.
 */
import { avisarCambioDeSesion, escucharAvisos, hayAvisoSinVer, reiniciarAvisos } from "./avisoDeSesion";


export class ErrorApi extends Error {
  readonly estado: number;
  readonly codigo: string;
  /** Segundos que indicó el header `Retry-After` (429). `null` si no vino o no es un número. */
  readonly reintentarEnSeg: number | null;

  constructor(
    estado: number,
    codigo: string,
    mensaje: string,
    reintentarEnSeg: number | null = null,
  ) {
    super(mensaje);
    this.name = "ErrorApi";
    this.estado = estado;
    this.codigo = codigo;
    this.reintentarEnSeg = reintentarEnSeg;
  }
}

export const URL_API: string = (import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "");

interface Opciones {
  metodo?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  cuerpo?: unknown;
}

function esObjeto(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null;
}

async function errorDeRespuesta(r: Response): Promise<ErrorApi> {
  const esValidacion = r.status === 422;
  let codigo = esValidacion ? "datos_invalidos" : "error_desconocido";
  let mensaje = esValidacion ? "Revisá los datos ingresados" : "No se pudo completar la operación";
  try {
    const cuerpo: unknown = await r.json();
    const detalle = esObjeto(cuerpo) ? cuerpo["detail"] : undefined;
    if (esObjeto(detalle) && !Array.isArray(detalle)) {
      if (typeof detalle["codigo"] === "string") codigo = detalle["codigo"];
      if (typeof detalle["mensaje"] === "string") mensaje = detalle["mensaje"];
    }
  } catch {
    // Cuerpo vacío o no JSON: se queda con el mensaje genérico.
  }
  const cabecera = r.headers.get("Retry-After");
  const espera = Number(cabecera);
  const reintentarEnSeg = cabecera !== null && Number.isFinite(espera) && espera > 0 ? espera : null;
  return new ErrorApi(r.status, codigo, mensaje, reintentarEnSeg);
}

/** Rutas de `/auth/` que sí renuevan ante un 401: el resto (login, MFA, invitación, logout, refrescar) no. */
const RUTAS_AUTH_CON_REFRESH = new Set(["/auth/sesion"]);

function dispararRefresh(ruta: string): boolean {
  return !ruta.startsWith("/auth/") || RUTAS_AUTH_CON_REFRESH.has(ruta);
}

let refreshEnCurso: Promise<boolean> | null = null;
/** Tras un refresh fallido no se vuelve a intentar hasta que alguna petición salga bien (evita ráfagas contra el rate limit). */
let sesionPerdida = false;
let alPerderSesion: ((porAviso: boolean) => void) | null = null;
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
let alCambiarDePersona: ((porAviso: boolean) => void) | null = null;
/** La última persona conocida de la pestaña: sobrevive a un ingreso, hasta saber quién es quien ingresó. */
let ultima: string | null = null;
let alIngresarOtra: (() => void) | null = null;

export const ultimaPersona = (): string | null => ultima;

export function olvidarUltimaPersona(): void {
  ultima = null;
}

/** La app registra acá qué limpiar cuando ingresa otra persona encima de una sesión sin haber salido. */
export function registrarAlIngresarOtra(callback: () => void): () => void {
  alIngresarOtra = callback;
  return () => {
    if (alIngresarOtra === callback) alIngresarOtra = null;
  };
}
/** Las cookies se renovaron y todavía no se confirmó de quién son: hasta confirmarlo no sale ningún pedido. */
let sinComprobar = false;
/** La comprobación pendiente la pidió el aviso de otra pestaña. */
let porAviso = false;
/**
 * Cuántos avisos llegaron, se sepa o no de quién es la pestaña: una respuesta pedida antes del último puede ser de la
 * persona anterior.
 */
let avisos = 0;
/** Cuántos había al empezar el último ingreso o salida de esta pestaña. */
let avisosAlIngresar = 0;

export function recordarPersona(userId: string): void {
  // Otra persona sin que mediara un 401 (la sesión se volvió a pedir por otro motivo): es otra sesión.
  const otra = persona !== null && persona !== userId;
  if (otra) cambiarDeSesion();
  const encima = !otra && ultima !== null && ultima !== userId;
  ultima = userId;
  if (encima) alIngresarOtra?.();
  persona = userId;
  if (otra) alCambiarDePersona?.(false);
}

/** La app registra acá qué hacer cuando la sesión renovada es de otra persona (ingresó en otra pestaña). */
export function registrarAlCambiarDePersona(callback: (porAviso: boolean) => void): () => void {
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
  mirarMarca();
  avisosAlIngresar = avisos;
  cambiosEnCurso += 1;
  try {
    await terminarRefresco();
    return await pedido();
  } finally {
    cambiosEnCurso -= 1;
  }
}

/** `POST /auth/refrescar`. Lanza si no hubo respuesta. */
function pedirRefresco(): Promise<Response> {
  return fetch(`${URL_API}/auth/refrescar`, { method: "POST", credentials: "include" });
}

function darPorPerdida(): void {
  sesionPerdida = true;
  sesiones += 1;
  const aviso = porAviso;
  persona = null;
  sinComprobar = false;
  porAviso = false;
  alPerderSesion?.(aviso);
}

/**
 * Las cookies son del navegador: tras renovar, la sesión puede ser de quien ingresó en otra pestaña. `false` si es de
 * otra persona: la pestaña pasa a la sesión nueva y nada se reenvía.
 *
 * Falla en cerrado: si no se puede averiguar (429, error del servidor, sin conexión, respuesta ilegible) lanza, la
 * comprobación queda pendiente y se repite antes de enviar cualquier otro pedido.
 */
async function comprobarPersona(sesion: number, puedeRenovar = true): Promise<boolean> {
  if (!sinComprobar) return true;
  const alPreguntar = avisos;
  const r = await enviar("/auth/sesion", "GET", undefined);
  if (sesion !== sesiones) return false;
  // Rechazada y con otro aviso en el medio: el rechazo puede ser de antes (por ejemplo, el segundo factor ya completado).
  if (!r.ok && alPreguntar !== avisos) return comprobarPersona(sesion, puedeRenovar);
  if (r.ok) {
    const actual: unknown = await r.json().catch(() => null);
    if (sesion !== sesiones) return false;
    if (!esObjeto(actual) || typeof actual["user_id"] !== "string")
      throw new ErrorApi(0, "sin_conexion", "No se pudo conectar con el servidor");
    if (actual["user_id"] === persona) {
      // Con otro aviso en el medio, la respuesta puede ser de antes.
      if (alPreguntar !== avisos) return comprobarPersona(sesion, puedeRenovar);
      sinComprobar = false;
      porAviso = false;
      return true;
    }
  } else if (r.status === 401 && puedeRenovar) {
    // El acceso pudo vencer mientras la comprobación esperaba: se renueva una vez y se vuelve a preguntar.
    const refresco = await pedirRefresco().catch(() => null);
    if (sesion !== sesiones) return false;
    if (refresco === null) throw new ErrorApi(0, "sin_conexion", "No se pudo conectar con el servidor");
    if (refresco.ok) return comprobarPersona(sesion, false);
    if (refresco.status === 429 || refresco.status >= 500) throw await errorDeRespuesta(refresco);
    darPorPerdida();
    return false;
  } else if (r.status !== 401 && r.status !== 403) throw await errorDeRespuesta(r);
  else if (porAviso && r.status === 403) {
    // En la otra pestaña falta el segundo factor y todavía no se sabe de quién es (puede ser la misma persona): no
    // sale nada salvo ingresar o salir. Dejar allá esa pantalla sin completarlo no cierra la sesión ni avisa: sigue así
    // hasta que alguien lo complete, ingrese o salga, la sesión venza o esta pestaña se recargue.
    const error = await errorDeRespuesta(r);
    if (sesion !== sesiones) return false;
    if (error.codigo === "mfa_requerida") throw error;
  }
  const aviso = porAviso;
  cambiarDeSesion();
  alCambiarDePersona?.(aviso);
  return false;
}

/** Con las cookies recién renovadas: si se sabía de quién era la pestaña, hay que confirmarlo. */
function confirmarTrasRenovar(sesion: number): Promise<boolean> {
  sinComprobar = persona !== null;
  return comprobarPersona(sesion);
}

/** Los pedidos que abren, cierran o renuevan la sesión, y los que no la usan: no esperan la comprobación. */
function usaLaSesion(ruta: string): boolean {
  return dispararRefresh(ruta) || ruta.startsWith("/auth/mfa/");
}

/** Espera al refresco en curso y a la comprobación pendiente; si no se puede comprobar, lanza y el pedido no sale. */
async function antesDeEnviar(sesion: number): Promise<void> {
  while (refreshEnCurso) await terminarRefresco();
  if (sesion === sesiones && sinComprobar && cambiosEnCurso === 0) await renovarSesion();
  if (sesion !== sesiones || sinComprobar) throw new ErrorApi(401, "sesion_cambiada", "La sesión cambió. Probá de nuevo.");
}

/** Lo anterior ya no es de quien esté en la pantalla: ni se renueva por él ni vale el refresco que haya en curso. */
export function cambiarDeSesion(): void {
  sesiones += 1;
  persona = null;
  sinComprobar = false;
  porAviso = false;
  refreshEnCurso = null;
}

let alDudar: (() => void) | null = null;

/**
 * La app registra acá qué descartar cuando llega un aviso y la pestaña todavía no leyó de quién es la sesión: no hay
 * con qué comparar.
 */
export function registrarAlDudar(callback: () => void): () => void {
  alDudar = callback;
  return () => {
    if (alDudar === callback) alDudar = null;
  };
}

/** Un paso del segundo factor de un ingreso propio que otra pestaña dejó atrás. */
function segundoFactorSuperado(ruta: string): boolean {
  return persona === null && ruta.startsWith("/auth/mfa/") && avisos !== avisosAlIngresar;
}

/** Otra pestaña ingresó o salió: hasta saber de quién es ahora la sesión, no sale ni se entrega nada de esta. */
function anotarAviso(): void {
  avisos += 1;
  // Sin persona conocida no hay contra qué comparar: queda contado para quien la esté leyendo (`leyendoIdentidad`).
  if (persona === null) {
    alDudar?.();
    return;
  }
  sinComprobar = true;
  porAviso = true;
}

/** Procesa el aviso que haya dejado la marca y todavía no haya llegado. */
function mirarMarca(): void {
  if (hayAvisoSinVer()) anotarAviso();
}

/**
 * Lee de quién es la sesión para fijarlo en la pestaña. Si llegó un aviso mientras se leía, la respuesta se descarta y
 * se vuelve a preguntar.
 */
export async function leyendoIdentidad<T>(pedido: () => Promise<T>): Promise<T> {
  for (;;) {
    mirarMarca();
    const antes = avisos;
    const sesion = sesiones;
    // Con la sesión de esta pestaña cambiada, quien llamó ya descarta lo que vuelva.
    const vieja = () => {
      mirarMarca();
      return avisos !== antes && sesion === sesiones;
    };
    try {
      const respuesta = await pedido();
      if (!vieja()) return respuesta;
    } catch (e) {
      if (!vieja()) throw e;
    }
  }
}

/** Pregunta enseguida, sin esperar a que la pantalla pida algo. Si no se puede saber, se repite antes del próximo pedido. */
function comprobarPorAviso(): void {
  if (porAviso && sinComprobar && cambiosEnCurso === 0) void renovarSesion().catch(() => undefined);
}

/** La app la llama al montar la sesión. Devuelve cómo dejar de escuchar. */
export function escucharOtrasPestanas(): () => void {
  return escucharAvisos(
    () => {
      anotarAviso();
      comprobarPorAviso();
    },
    () => {
      mirarMarca();
      comprobarPorAviso();
    },
  );
}

/** Un pedido que cambia las cookies: se avisa al resto salvo que el servidor lo haya rechazado. */
export async function avisandoAlResto<T>(pedido: () => Promise<T>): Promise<T> {
  try {
    const respuesta = await pedido();
    avisarCambioDeSesion();
    return respuesta;
  } catch (e) {
    if (!(e instanceof ErrorApi && e.estado >= 400 && e.estado < 500)) avisarCambioDeSesion();
    throw e;
  }
}

/**
 * Espera a que termine el refresco en curso, haya salido como haya salido. Antes de ingresar o de salir: si
 * contestara después, sus cookies pisarían las nuevas.
 */
export async function terminarRefresco(): Promise<void> {
  await refreshEnCurso?.catch(() => undefined);
}

/** La app registra acá qué hacer cuando el refresh falla (llevar al login). Devuelve cómo desregistrarse. */
export function registrarAlPerderSesion(callback: (porAviso: boolean) => void): () => void {
  alPerderSesion = callback;
  return () => {
    if (alPerderSesion === callback) alPerderSesion = null;
  };
}

/** Un único `POST /auth/refrescar` compartido por todas las peticiones que reciben 401 a la vez. */
function renovarSesion(): Promise<boolean> {
  if (refreshEnCurso) return refreshEnCurso;
  const sesion = sesiones;
  const promesa: Promise<boolean> = (async () => {
    // Ya se había renovado y faltaba saber de quién es: no se renueva de nuevo.
    if (sinComprobar) return comprobarPersona(sesion);
    let r: Response | null = null;
    try {
      r = await pedirRefresco();
    } catch {
      // Sin conexión: se trata como refresh fallido, sin reintentar.
    }
    // La sesión cambió mientras se renovaba: el resultado no dice nada de la de ahora.
    if (sesion !== sesiones) return false;
    if (r?.ok) return confirmarTrasRenovar(sesion);
    // Un tope de pedidos no dice nada de la sesión: no se la da por perdida.
    if (r?.status === 429) throw await errorDeRespuesta(r);
    darPorPerdida();
    return false;
  })().finally(() => {
    if (refreshEnCurso === promesa) refreshEnCurso = null;
  });
  refreshEnCurso = promesa;
  return promesa;
}

async function enviar(ruta: string, metodo: string, cuerpo: unknown): Promise<Response> {
  try {
    return await fetch(`${URL_API}${ruta}`, {
      method: metodo,
      credentials: "include",
      headers: cuerpo === undefined ? undefined : { "Content-Type": "application/json" },
      body: cuerpo === undefined ? undefined : JSON.stringify(cuerpo),
    });
  } catch {
    throw new ErrorApi(0, "sin_conexion", "No se pudo conectar con el servidor");
  }
}

/** Hace la petición (con el refresh ante un 401) y devuelve la respuesta ya validada como `ok`. */
async function ejecutar(ruta: string, metodo: string, cuerpo: unknown): Promise<Response> {
  const sesion = sesiones;
  mirarMarca();
  // El segundo factor de un ingreso propio, sin persona leída todavía: si desde entonces otra pestaña ingresó o salió,
  // las cookies pueden ser de otra cuenta. No sale nada y se vuelve al ingreso.
  if (segundoFactorSuperado(ruta)) {
    // Como ante un aviso: una invitación anotada sin sesión puede ser de quien está ingresando en la otra pestaña.
    porAviso = true;
    darPorPerdida();
    throw new ErrorApi(401, "sesion_cambiada", "La sesión cambió. Probá de nuevo.");
  }
  if (persona !== null && (refreshEnCurso || sinComprobar) && usaLaSesion(ruta)) await antesDeEnviar(sesion);
  let respuesta = await enviar(ruta, metodo, cuerpo);
  // El 401 llega antes de ejecutar nada, así que reintentar una vez cualquier método es seguro.
  if (respuesta.status === 401 && dispararRefresh(ruta) && !sesionPerdida && sesion === sesiones && cambiosEnCurso === 0) {
    if ((await renovarSesion()) && sesion === sesiones) {
      // Sin saber de quién es la pestaña no se puede asegurar que las cookies sigan siendo suyas: lo que escribe no sale.
      if (persona === null && metodo !== "GET") throw new ErrorApi(401, "sesion_cambiada", "La sesión cambió. Probá de nuevo.");
      respuesta = await enviar(ruta, metodo, cuerpo);
    }
  }
  // Llegó con un aviso sin comprobar: no se entrega hasta saber de quién es la sesión. Si no se puede saber, lo leído se
  // descarta; lo que se guardó ya está hecho y se informa.
  if (respuesta.status !== 401 && sesion === sesiones && usaLaSesion(ruta)) {
    mirarMarca();
    if (porAviso && sinComprobar) {
      try {
        await antesDeEnviar(sesion);
      } catch (e) {
        if (metodo === "GET" && sesion === sesiones) throw e;
      }
    }
  }
  // La clave del alta pedida antes de un aviso no llega a la pantalla.
  if (ruta === "/auth/mfa/enrolar") {
    mirarMarca();
    if (segundoFactorSuperado(ruta)) throw new ErrorApi(401, "sesion_cambiada", "La sesión cambió. Probá de nuevo.");
  }
  if (sesion !== sesiones && dispararRefresh(ruta)) {
    // Salió con una sesión que ya no está: no avisa nada a la app y su respuesta no llega a quien la pidió. El 401
    // propio se deja como vino (es el que descubre que la sesión venció).
    if (respuesta.status === 401) throw await errorDeRespuesta(respuesta);
    throw new ErrorApi(401, "sesion_cambiada", "La sesión cambió. Probá de nuevo.");
  }
  if (respuesta.ok) sesionPerdida = false;
  else throw await errorDeRespuesta(respuesta);
  return respuesta;
}

/**
 * Pide una ruta que responde con cuerpo JSON. `T` es el modelo de respuesta del contrato generado
 * (`./tipos`): el cuerpo no se valida en ejecución, así que `T` lo fija el contrato y no un tipo escrito a mano.
 */
export async function solicitar<T>(ruta: string, { metodo = "GET", cuerpo }: Opciones = {}): Promise<T> {
  const respuesta = await ejecutar(ruta, metodo, cuerpo);
  return await respuesta.json();
}

/** Pide una ruta que responde 204 sin cuerpo (transiciones de tenant, logout). */
export async function solicitarSinContenido(ruta: string, { metodo = "GET", cuerpo }: Opciones = {}): Promise<void> {
  await ejecutar(ruta, metodo, cuerpo);
}

/** Solo para tests: deja el módulo como recién cargado. */
export function reiniciarEstadoDeRefresh(): void {
  reiniciarAvisos();
  refreshEnCurso = null;
  sesionPerdida = false;
  alPerderSesion = null;
  cambiosEnCurso = 0;
  persona = null;
  sinComprobar = false;
  porAviso = false;
  avisos = 0;
  avisosAlIngresar = 0;
  alCambiarDePersona = null;
  alDudar = null;
  ultima = null;
  alIngresarOtra = null;
}
