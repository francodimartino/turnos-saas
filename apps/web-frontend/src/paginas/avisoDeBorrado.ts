/**
 * Lo que `/<slug>/mis-datos` le deja a la página del negocio al borrar los datos: solo que se borraron (en el estado de la
 * navegación, no en la dirección ni en el almacenamiento) y nada de la persona.
 */
export const AVISO_DE_BORRADO = { datosBorrados: true } as const;

export function vieneDeBorrarLosDatos(estado: unknown): boolean {
  return typeof estado === "object" && estado !== null && "datosBorrados" in estado && estado.datosBorrados === true;
}
