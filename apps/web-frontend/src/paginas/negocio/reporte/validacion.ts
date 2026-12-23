import type { MotivoDeDenuncia } from "../../../api/reportes";

/** Los mismos topes que el servidor: el texto se cuenta ya sin espacios en los bordes, en caracteres (no en unidades de UTF-16). */
export const MAX_LARGO_TEXTO = 500;
export const MIN_LARGO_TEXTO_OTRO = 10;

export const MOTIVOS: readonly { valor: MotivoDeDenuncia; etiqueta: string }[] = [
  { valor: "suplantacion", etiqueta: "Se hace pasar por otro negocio o persona" },
  { valor: "contenido_inapropiado", etiqueta: "Contenido inapropiado" },
  { valor: "fraude", etiqueta: "Fraude o estafa" },
  { valor: "spam", etiqueta: "Spam" },
  { valor: "otro", etiqueta: "Otro motivo" },
];

export interface ErroresDelFormulario {
  motivo?: string;
  texto?: string;
}

/** Texto como lo normaliza el servidor: saltos de línea unificados y sin espacios en los bordes. */
export function normalizarTexto(texto: string): string {
  return texto.replace(/\r\n/g, "\n").trim();
}

export function largoEnCaracteres(texto: string): number {
  return Array.from(texto).length;
}

function esDeControl(caracter: string): boolean {
  const c = caracter.codePointAt(0) ?? 0;
  return (c < 32 && c !== 10) || c === 127 || (c >= 0x80 && c < 0xa0);
}

/** Validación local previa al envío (no gasta el token de verificación). `null` en `errores` si todo está bien. */
export function validar(motivo: MotivoDeDenuncia | null, textoCrudo: string): { errores: ErroresDelFormulario | null; texto: string } {
  const texto = normalizarTexto(textoCrudo);
  const errores: ErroresDelFormulario = {};
  if (motivo === null) errores.motivo = "Elegí un motivo.";
  const largo = largoEnCaracteres(texto);
  if (largo > MAX_LARGO_TEXTO) {
    errores.texto = `El detalle es demasiado largo: tiene ${largo} caracteres y el máximo es ${MAX_LARGO_TEXTO}.`;
  } else if (Array.from(texto).some((c) => c === "<" || c === ">" || esDeControl(c))) {
    errores.texto = "El detalle no puede incluir los signos < ni > ni caracteres especiales de control.";
  } else if (motivo === "otro" && largo < MIN_LARGO_TEXTO_OTRO) {
    errores.texto = `Con "Otro motivo" contanos qué pasa: escribí al menos ${MIN_LARGO_TEXTO_OTRO} caracteres.`;
  }
  return { errores: errores.motivo || errores.texto ? errores : null, texto };
}
