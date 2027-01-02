/**
 * Aviso entre las pestañas de este panel: alguien ingresó o salió. Las cookies de la sesión son del navegador, así que
 * lo que una pestaña muestra puede haber dejado de ser de quien tiene la sesión.
 *
 * Es solo una señal para volver a preguntarle al servidor: no lleva email, token ni ningún dato de la cuenta. Viaja por
 * `BroadcastChannel` y, además, deja en `localStorage` una marca al azar: sirve de respaldo (evento `storage`) y le
 * permite a una pestaña que estuvo dormida saber si se perdió algo sin hacer ningún pedido. Sin ninguno de los dos,
 * cada pestaña se entera recién cuando el servidor le rechaza un pedido.
 */
const CANAL = "cambio-de-sesion";
const CLAVE = "marca-de-sesion";

function leer(): string | null {
  try {
    return window.localStorage.getItem(CLAVE);
  } catch {
    return null;
  }
}

/** La última marca que esta pestaña ya tuvo en cuenta. */
let vista = leer();
let canal: BroadcastChannel | null = null;

function abrirCanal(): BroadcastChannel | null {
  try {
    canal ??= new BroadcastChannel(CANAL);
  } catch {
    // Navegador sin `BroadcastChannel`: queda la marca.
  }
  return canal;
}

export function avisarCambioDeSesion(): void {
  // Un aviso ajeno todavía sin ver no se tapa con el propio.
  const anterior = leer();
  const sinVer = anterior !== null && anterior !== vista;
  const marca = Math.random().toString(36).slice(2);
  try {
    window.localStorage.setItem(CLAVE, marca);
    if (!sinVer) vista = marca;
  } catch {
    // Sin almacenamiento queda el canal.
  }
  abrirCanal()?.postMessage(marca);
}

/** ¿Otra pestaña avisó y no llegó a procesarse? Solo lee la marca. */
export function hayAvisoSinVer(): boolean {
  const marca = leer();
  // Sin marca (nunca hubo, o se borraron los datos del sitio) no hay aviso que procesar.
  if (marca === null || marca === vista) return false;
  vista = marca;
  return true;
}

/** Solo para tests: sin la marca que dejó un ingreso o una salida. */
export function reiniciarAvisos(): void {
  vista = null;
  try {
    window.localStorage.removeItem(CLAVE);
  } catch {
    // Nada que borrar.
  }
}

/**
 * `alAvisar` corre cuando llega un aviso y `alVolver` cuando la pestaña vuelve a estar a la vista. Devuelve cómo dejar
 * de escuchar.
 */
export function escucharAvisos(alAvisar: () => void, alVolver: () => void): () => void {
  const alMensaje = (e: MessageEvent) => {
    // El mismo aviso llega por el canal y por el almacenamiento: cuenta una vez.
    if (e.data === vista) return;
    vista = String(e.data);
    alAvisar();
  };
  const alAlmacenar = (e: StorageEvent) => {
    if (e.key === CLAVE && hayAvisoSinVer()) alAvisar();
  };
  const alMostrar = () => {
    if (document.visibilityState === "visible") alVolver();
  };
  const abierto = abrirCanal();
  abierto?.addEventListener("message", alMensaje);
  window.addEventListener("storage", alAlmacenar);
  window.addEventListener("pageshow", alMostrar);
  document.addEventListener("visibilitychange", alMostrar);
  return () => {
    abierto?.removeEventListener("message", alMensaje);
    window.removeEventListener("storage", alAlmacenar);
    window.removeEventListener("pageshow", alMostrar);
    document.removeEventListener("visibilitychange", alMostrar);
  };
}
