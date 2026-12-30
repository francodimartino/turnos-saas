/** Letras del avatar: la primera de las dos primeras palabras. Sin nombre queda un signo de pregunta. */
export function iniciales(nombre: string | null | undefined): string {
  const letras = (nombre ?? "")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((palabra) => Array.from(palabra)[0] ?? "")
    .join("");
  return letras === "" ? "?" : letras.toLocaleUpperCase("es-AR");
}
