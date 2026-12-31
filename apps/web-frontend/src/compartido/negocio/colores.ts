/**
 * Los colores del negocio: se validan como `#RRGGBB` antes de usarse y de ellos se derivan los tonos que cumplen
 * contraste AA (WCAG 2.1) en cada uso. Un valor inválido cae al color por defecto; nunca se inserta crudo en un estilo.
 */

import { contraste, esColorHex, FONDO, MARCA_POR_DEFECTO, oscurecerHastaContraste, textoSobre } from "../ui/tema";

/** Sin color propio, el violeta de la marca. El color secundario del negocio no se usa en la web. */
export const PRINCIPAL_POR_DEFECTO = MARCA_POR_DEFECTO;

const MINIMO_TEXTO_AA = 4.5;

export { contraste, esColorHex, textoSobre };

export interface TemaDelNegocio {
  principal: string;
  /** El principal llevado a un tono con contraste AA sobre el papel de la página (`FONDO`). */
  acento: string;
}

export function temaDelNegocio(principal: string | null): TemaDelNegocio {
  const p = esColorHex(principal) ? principal.toUpperCase() : PRINCIPAL_POR_DEFECTO;
  return { principal: p, acento: oscurecerHastaContraste(p, FONDO, MINIMO_TEXTO_AA) };
}

/**
 * Las páginas sobre el papel (mis turnos, mis datos) usan los colores de la marca; el del negocio queda solo en el
 * talón. Variables CSS listas para `style`.
 */
export function variablesDelTema(tema: TemaDelNegocio): Record<string, string> {
  return { "--negocio-acento": tema.acento };
}
