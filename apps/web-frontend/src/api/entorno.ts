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
