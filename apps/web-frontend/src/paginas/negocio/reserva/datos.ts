import { normalizarTelefono } from "./telefono";

/** Lo que la persona escribe en el formulario; nunca se guarda fuera de la memoria de la pantalla. */
export interface DatosDelFormulario {
  nombre: string;
  telefono: string;
  email: string;
  aceptaPolitica: boolean;
}

export const DATOS_VACIOS: DatosDelFormulario = { nombre: "", telefono: "", email: "", aceptaPolitica: false };

const MAXIMO_NOMBRE = 100;
const MAXIMO_EMAIL = 254;
/** Mismo criterio que el servidor: algo@dominio.ext, sin espacios, en ASCII. */
const FORMA_EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export type CampoDelFormulario = "nombre" | "telefono" | "email" | "aceptaPolitica";
export type ErroresDelFormulario = Partial<Record<CampoDelFormulario, string>>;

/** Recorta y pasa a minúsculas; `null` si no tiene forma de email (largo, forma, no ASCII, caracteres de control). */
export function normalizarEmail(valor: string): string | null {
  const email = valor.trim().toLowerCase();
  if (email.length < 3 || email.length > MAXIMO_EMAIL || /[^\x20-\x7e]/.test(email) || !FORMA_EMAIL.test(email)) return null;
  return email;
}

/** Recorta; `null` si queda vacío o tiene caracteres de control. */
export function normalizarNombre(valor: string): string | null {
  const nombre = valor.trim();
  // eslint-disable-next-line no-control-regex
  if (nombre === "" || /[\x00-\x1f\x7f]/.test(nombre)) return null;
  return nombre;
}

/** Deja solo dígitos y corta en 6: así el código pegado con espacios o guiones ("123 456") también sirve. */
export function soloDigitosDelCodigo(valor: string): string {
  return valor.replace(/\D/g, "").slice(0, 6);
}

export interface Requisitos {
  /** Pedir el email (sin sesión: es adonde se manda el código). */
  email: boolean;
}

/** Los errores de cada campo, en español; vacío si todo está bien. */
export function validarDatos(datos: DatosDelFormulario, { email }: Requisitos): ErroresDelFormulario {
  const errores: ErroresDelFormulario = {};
  if (datos.nombre.trim() === "") errores.nombre = "Escribí tu nombre.";
  else if (normalizarNombre(datos.nombre) === null) errores.nombre = "El nombre tiene caracteres que no podemos guardar.";
  else if (datos.nombre.trim().length > MAXIMO_NOMBRE) errores.nombre = `El nombre puede tener hasta ${MAXIMO_NOMBRE} letras.`;

  if (datos.telefono.trim() === "") errores.telefono = "Escribí tu teléfono.";
  else if (normalizarTelefono(datos.telefono) === null) {
    errores.telefono = "El teléfono no es válido. Escribilo con el código de área, por ejemplo 11 5550 0101.";
  }

  if (email) {
    if (datos.email.trim() === "") errores.email = "Escribí tu email.";
    else if (normalizarEmail(datos.email) === null) errores.email = "El email no es válido. Revisá que tenga la forma nombre@ejemplo.com.";
  }

  if (!datos.aceptaPolitica) errores.aceptaPolitica = "Para reservar tenés que aceptar la política de privacidad.";
  return errores;
}
