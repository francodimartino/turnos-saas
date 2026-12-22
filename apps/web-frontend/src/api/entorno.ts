/** Máquinas locales: el único destino al que se admite `http` (desarrollo contra un backend en esta computadora). */
const HOSTS_LOCALES = new Set(["localhost", "127.0.0.1", "[::1]"]);

/**
 * Valida el valor de `VITE_API_URL` y lo devuelve como origen sin barra final. Es el origen del web-backend: `https`,
 * sin credenciales, ruta, query ni fragmento (`http` solo hacia una máquina local). Lanza un `Error` con el motivo.
 */
export function validarUrlApi(valor: string | undefined): string {
  const texto = (valor ?? "").trim();
  if (texto === "") {
    throw new Error("Falta VITE_API_URL: el origen del backend de la web (por ejemplo https://reservas-api.agendemos.ar).");
  }
  let url: URL;
  try {
    url = new URL(texto);
  } catch {
    throw new Error("VITE_API_URL no es una URL válida.");
  }
  const esLocal = HOSTS_LOCALES.has(url.hostname);
  if (url.protocol !== "https:" && !(url.protocol === "http:" && esLocal)) {
    throw new Error("VITE_API_URL tiene que ser https (http solo hacia localhost).");
  }
  if (url.username !== "" || url.password !== "") {
    throw new Error("VITE_API_URL no puede llevar usuario ni contraseña.");
  }
  if (url.pathname.replace(/\/+$/, "") !== "" || url.search !== "" || url.hash !== "") {
    throw new Error("VITE_API_URL tiene que ser solo el origen: sin ruta, query ni fragmento.");
  }
  return url.origin;
}

/** Origen del backend de la web, validado. Falla fuerte si la variable falta o es inválida. */
export function urlApi(): string {
  return validarUrlApi(import.meta.env.VITE_API_URL);
}

/**
 * Site key de prueba de Cloudflare Turnstile (pública, la publica Cloudflare): el desafío siempre pasa. Sirve para que el
 * CI y la verificación local puedan compilar sin una clave real; el build de Vercel la rechaza.
 */
export const CLAVE_TURNSTILE_DE_PRUEBA = "1x00000000000000000000AA";

/** Las site keys de prueba de Cloudflare: `1x` (siempre pasa), `2x` (siempre falla) y `3x` (desafío interactivo forzado). */
const CLAVE_DE_PRUEBA = /^[123]x0{20}[A-Z]{2}$/;

/**
 * Valida el valor de `VITE_TURNSTILE_SITE_KEY` del build de producción y lo devuelve sin espacios en los bordes. Lanza un
 * `Error` con el motivo si falta (vacío o solo espacios), si tiene espacios o saltos de línea en el medio, o, con
 * `rechazarDePrueba`, si es una clave de prueba de Cloudflare.
 */
export function validarClaveTurnstile(valor: string | undefined, rechazarDePrueba: boolean): string {
  const clave = (valor ?? "").trim();
  if (clave === "") {
    throw new Error(
      "Falta VITE_TURNSTILE_SITE_KEY: la site key pública de Cloudflare Turnstile. Sin ella la web no podría pedir códigos " +
        "por email. Cargala en el entorno de producción de Vercel (en el CI y en local se puede usar la clave de prueba " +
        `${CLAVE_TURNSTILE_DE_PRUEBA}).`,
    );
  }
  if (/\s/.test(clave)) {
    throw new Error("VITE_TURNSTILE_SITE_KEY no puede tener espacios ni saltos de línea.");
  }
  if (rechazarDePrueba && CLAVE_DE_PRUEBA.test(clave)) {
    throw new Error("VITE_TURNSTILE_SITE_KEY es una clave de prueba de Cloudflare: en producción tiene que ser la real.");
  }
  return clave;
}
