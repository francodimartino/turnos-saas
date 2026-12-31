/** Salida del SPA hacia otra URL (la pantalla de consentimiento de Google). Solo https: cualquier otra lanza un error y no navega. */
export function irAUrlExterna(url: string): void {
  if (!esUrlHttps(url)) throw new Error("Solo se navega hacia una URL https");
  window.location.assign(url);
}

/**
 * Abre el chat de WhatsApp de una persona en otra pestaña, con el texto como quedó en la pantalla (sin API: lo manda
 * quien lo abre). El destino es siempre `wa.me`: del dato solo salen los dígitos del teléfono y el texto, codificado.
 */
export function abrirWhatsapp(telefono: string, texto: string): void {
  const digitos = telefono.replace(/\D/g, "");
  if (digitos === "") throw new Error("Falta el teléfono");
  // Un sustituto suelto (un emoji cortado al medio) haría fallar la codificación.
  const limpio = texto.replace(/\p{Surrogate}/gu, "\uFFFD");
  window.open(`https://wa.me/${digitos}?text=${encodeURIComponent(limpio)}`, "_blank", "noopener,noreferrer");
}

/** Solo se sigue una URL https: ningún otro esquema (ni script ni datos), aunque la mande el servidor. */
export function esUrlHttps(url: string): boolean {
  try {
    return new URL(url).protocol === "https:";
  } catch {
    return false;
  }
}
