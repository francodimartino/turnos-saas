/** Email y código de 6 dígitos del acceso por código, con las mismas reglas que el servidor. */

const MAXIMO_EMAIL = 254;
/** Mismo criterio que el servidor: algo@dominio.ext, sin espacios, en ASCII. */
const FORMA_EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

/** Recorta y pasa a minúsculas; `null` si no tiene forma de email (largo, forma, no ASCII, caracteres de control). */
export function normalizarEmail(valor: string): string | null {
  const email = valor.trim().toLowerCase();
  if (email.length < 3 || email.length > MAXIMO_EMAIL || /[^\x20-\x7e]/.test(email) || !FORMA_EMAIL.test(email)) return null;
  return email;
}

/** Deja solo dígitos y corta en 6: así el código pegado con espacios o guiones ("123 456") también sirve. */
export function soloDigitosDelCodigo(valor: string): string {
  return valor.replace(/\D/g, "").slice(0, 6);
}

/** El campo donde se escribe el código que llega por email. */
export const ID_CAMPO_CODIGO = "reserva-codigo";
