/** Salida del SPA hacia otra URL (la pantalla de consentimiento de Google). Solo https: cualquier otra lanza un error y no navega. */
export function irAUrlExterna(url: string): void {
  if (!esUrlHttps(url)) throw new Error("Solo se navega hacia una URL https");
  window.location.assign(url);
}

/** Solo se sigue una URL https: ningún otro esquema (ni script ni datos), aunque la mande el servidor. */
export function esUrlHttps(url: string): boolean {
  try {
    return new URL(url).protocol === "https:";
  } catch {
    return false;
  }
}
