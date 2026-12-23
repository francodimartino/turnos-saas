/** Largo máximo de una dirección de email (RFC 5321). */
export const LARGO_MAXIMO_EMAIL = 254;

const FORMA_EMAIL = /^[^\s@]+@[^\s@.]+(\.[^\s@.]+)+$/;

/** Primer problema del email escrito, o null si tiene forma válida (el servidor la vuelve a validar). */
export function incumplimientoDeEmail(email: string): string | null {
  const limpio = email.trim();
  if (limpio === "") return "Escribí el email nuevo.";
  if (limpio.length > LARGO_MAXIMO_EMAIL) return `El email no puede tener más de ${LARGO_MAXIMO_EMAIL} caracteres.`;
  if (!FORMA_EMAIL.test(limpio)) return "El email no tiene un formato válido.";
  return null;
}
