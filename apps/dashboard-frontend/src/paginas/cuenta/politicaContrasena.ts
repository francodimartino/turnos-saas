/** Mínimo de caracteres de la política de contraseñas (la misma que aplica el servidor). */
export const LARGO_MINIMO = 12;
/** El algoritmo de hash del servidor solo lee los primeros 72 bytes: más que eso no se acepta. */
export const BYTES_MAXIMOS = 72;

export const TEXTO_POLITICA =
  "Usá al menos 12 caracteres, con minúsculas, mayúsculas, números y símbolos (por ejemplo ! ? # -). " +
  "No puede pasar de 72 bytes.";

/** Primer incumplimiento de la política, o `null` si la contraseña la cumple. */
export function incumplimientoDePolitica(contrasena: string): string | null {
  if ([...contrasena].length < LARGO_MINIMO) return `La contraseña nueva necesita al menos ${LARGO_MINIMO} caracteres.`;
  if (new TextEncoder().encode(contrasena).length > BYTES_MAXIMOS) {
    return `La contraseña nueva no puede ocupar más de ${BYTES_MAXIMOS} bytes (los caracteres con tilde o emoji ocupan más de uno).`;
  }
  if (!/\p{Ll}/u.test(contrasena)) return "La contraseña nueva necesita al menos una minúscula.";
  if (!/\p{Lu}/u.test(contrasena)) return "La contraseña nueva necesita al menos una mayúscula.";
  if (!/\p{Nd}/u.test(contrasena)) return "La contraseña nueva necesita al menos un número.";
  if (!/[^\p{L}\p{Nd}]/u.test(contrasena)) return "La contraseña nueva necesita al menos un símbolo (por ejemplo ! ? # -).";
  return null;
}
