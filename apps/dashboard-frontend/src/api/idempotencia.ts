/**
 * Altas con clave de idempotencia (`Idempotency-Key`): un doble clic o un reintento tras un corte no crea dos veces lo
 * mismo.
 *
 * Mientras el pedido (misma ruta, mismo cuerpo) no cambia, un reintento lleva la misma clave y el servidor devuelve el
 * alta ya hecha en vez de repetirla. Si el alta termina bien, o el servidor la rechaza por el contenido, la clave se
 * descarta: el próximo pedido igual es otro alta, con otra clave. Si no se sabe qué pasó (sin conexión, error del
 * servidor, pedido todavía en curso), o si el pedido se frenó antes de mirarlo (sesión, permiso o tope de pedidos), la clave
 * se conserva para que el reintento sea seguro. Vive solo en memoria.
 */
import { contarSesiones, ErrorApi, solicitar } from "./cliente";

/** Un UUID v4. Sin `randomUUID` (páginas fuera de un contexto seguro) se arma con `getRandomValues`. */
export function claveNueva(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = ((b[6] ?? 0) & 0x0f) | 0x40;
  b[8] = ((b[8] ?? 0) & 0x3f) | 0x80;
  const h = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

/** Tope de pedidos con clave pendiente: pasado esto se olvidan los más viejos (un intento perdido es solo una clave nueva). */
const MAXIMO_PENDIENTES = 50;
const pendientes = new Map<string, string>();

/** La clave del pedido: la misma mientras siga pendiente, una nueva si no. */
function claveDe(huella: string): string {
  const existente = pendientes.get(huella);
  if (existente !== undefined) return existente;
  const nueva = claveNueva();
  pendientes.set(huella, nueva);
  if (pendientes.size > MAXIMO_PENDIENTES) {
    const masVieja = pendientes.keys().next();
    if (masVieja.done !== true) pendientes.delete(masVieja.value);
  }
  return nueva;
}

/** Respuestas que frenan el pedido antes de mirarlo (sesión, permiso, tope): no dicen qué pasó con un intento anterior. */
const SIN_MIRAR_EL_PEDIDO = new Set([401, 403, 429]);

/** ¿El fallo deja dudas de si el servidor hizo el alta? Entonces el reintento tiene que llevar la misma clave. */
function esIncierto(e: unknown): boolean {
  if (!(e instanceof ErrorApi) || e.estado === 0 || e.estado >= 500) return true;
  return SIN_MIRAR_EL_PEDIDO.has(e.estado) || e.codigo === "pedido_en_curso";
}

/** `POST` de un alta con `Idempotency-Key`. */
export async function crearConClave<T>(ruta: string, cuerpo: unknown): Promise<T> {
  // La sesión es parte del pedido: nadie hereda la clave de otro, ni la respuesta tardía de otro le borra la suya.
  const huella = `${contarSesiones()}\n${ruta}\n${JSON.stringify(cuerpo)}`;
  const clave = claveDe(huella);
  try {
    const resultado = await solicitar<T>(ruta, { metodo: "POST", cuerpo, cabeceras: { "Idempotency-Key": clave } });
    pendientes.delete(huella);
    return resultado;
  } catch (e) {
    if (!esIncierto(e)) pendientes.delete(huella);
    throw e;
  }
}

/** Solo para tests: deja el módulo como recién cargado. */
export function reiniciarClavesPendientes(): void {
  pendientes.clear();
}
