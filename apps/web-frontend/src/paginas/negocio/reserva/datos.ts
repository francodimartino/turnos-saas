import { normalizarEmail } from "../../../compartido/acceso/codigo";
import { normalizarTelefono } from "../../../compartido/telefono";

/** Lo que la persona escribe en el formulario; nunca se guarda fuera de la memoria de la pantalla. */
export interface DatosDelFormulario {
  nombre: string;
  telefono: string;
  email: string;
  aceptaPolitica: boolean;
}

export const DATOS_VACIOS: DatosDelFormulario = { nombre: "", telefono: "", email: "", aceptaPolitica: false };

const MAXIMO_NOMBRE = 100;

export type CampoDelFormulario = "nombre" | "telefono" | "email" | "aceptaPolitica";
export type ErroresDelFormulario = Partial<Record<CampoDelFormulario, string>>;

/** Recorta; `null` si queda vacío o tiene caracteres de control. */
export function normalizarNombre(valor: string): string | null {
  const nombre = valor.trim();
  // eslint-disable-next-line no-control-regex
  if (nombre === "" || /[\x00-\x1f\x7f]/.test(nombre)) return null;
  return nombre;
}

export interface Requisitos {
  /** Pedir el email (sin sesión: es adonde se manda el código). */
  email: boolean;
}

/** Los errores de cada campo, en español; vacío si todo está bien. */
export function validarDatos(datos: DatosDelFormulario, { email }: Requisitos): ErroresDelFormulario {
  const errores: ErroresDelFormulario = {};
  if (datos.nombre.trim() === "") errores.nombre = "Decinos tu nombre.";
  else if (normalizarNombre(datos.nombre) === null) errores.nombre = "El nombre tiene caracteres que no podemos guardar.";
  else if (datos.nombre.trim().length > MAXIMO_NOMBRE) errores.nombre = `El nombre puede tener hasta ${MAXIMO_NOMBRE} letras.`;

  if (normalizarTelefono(datos.telefono) === null) errores.telefono = "Revisá el número de WhatsApp.";
  if (email && normalizarEmail(datos.email) === null) errores.email = "Revisá el email.";
  if (!datos.aceptaPolitica) errores.aceptaPolitica = "Para seguir, aceptá la política de privacidad.";
  return errores;
}
