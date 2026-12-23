import { MOTIVO_MAXIMO } from "../../api/panel";

/** Cantidad de caracteres como los cuenta el backend (puntos de código, no unidades UTF-16). */
export function largoDelMotivo(texto: string): number {
  return Array.from(texto.trim()).length;
}

/** Devuelve el motivo limpio, o el mensaje de error si está vacío o supera el máximo. */
export function validarMotivo(texto: string): { motivo: string; error: null } | { motivo: null; error: string } {
  const limpio = texto.trim();
  if (limpio === "") return { motivo: null, error: "Escribí el motivo para ver los datos." };
  if (largoDelMotivo(limpio) > MOTIVO_MAXIMO) {
    return { motivo: null, error: `El motivo puede tener hasta ${MOTIVO_MAXIMO} caracteres.` };
  }
  return { motivo: limpio, error: null };
}
