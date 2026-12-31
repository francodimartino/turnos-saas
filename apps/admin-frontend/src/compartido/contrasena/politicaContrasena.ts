/** Mínimo de caracteres de la política de contraseñas (la misma que aplica el servidor). */
export const LARGO_MINIMO = 12;
/** Máximo de caracteres (se cuentan caracteres, no bytes: una frase con ñ o tildes vale igual). */
export const LARGO_MAXIMO = 128;

export const TEXTO_POLITICA =
  "Usá al menos 12 caracteres. Una frase larga es mejor que una clave rara: no hace falta mezclar mayúsculas, " +
  "números ni símbolos, pero no se aceptan contraseñas comunes ni el nombre del producto.";

/** Primer incumplimiento de la política, o `null` si la contraseña la cumple (el servidor revisa además la lista de comunes). */
export function incumplimientoDePolitica(contrasena: string): string | null {
  const largo = [...contrasena].length;
  if (largo < LARGO_MINIMO) return `La contraseña nueva necesita al menos ${LARGO_MINIMO} caracteres.`;
  if (largo > LARGO_MAXIMO) return `La contraseña nueva no puede tener más de ${LARGO_MAXIMO} caracteres.`;
  return null;
}
