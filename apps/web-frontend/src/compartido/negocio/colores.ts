/**
 * Los colores del negocio: se validan como `#RRGGBB` antes de usarse y de ellos se derivan los tonos que cumplen
 * contraste AA (WCAG 2.1) en cada uso. Un valor inválido cae al color por defecto; nunca se inserta crudo en un estilo.
 */

import { contraste, esColorHex, FONDO, MARCA_POR_DEFECTO, oscurecerHastaContraste, temaDeMarca, textoSobre, variablesDeMarca } from "../ui/tema";

/** Sin color propio, el violeta de la marca. El color secundario del negocio no se usa en la web. */
export const PRINCIPAL_POR_DEFECTO = MARCA_POR_DEFECTO;

const MINIMO_TEXTO_AA = 4.5;

export { contraste, esColorHex, textoSobre };

export interface TemaDelNegocio {
  principal: string;
  /** Texto sobre un fondo `principal` (botones, horario elegido, cabecera). */
  textoPrincipal: string;
  /** El principal llevado a un tono con contraste AA sobre el papel de la página (`FONDO`): bordes y foco. */
  acento: string;
}

export function temaDelNegocio(principal: string | null): TemaDelNegocio {
  const p = esColorHex(principal) ? principal.toUpperCase() : PRINCIPAL_POR_DEFECTO;
  return {
    principal: p,
    textoPrincipal: textoSobre(p),
    acento: oscurecerHastaContraste(p, FONDO, MINIMO_TEXTO_AA),
  };
}

/** Variables CSS del tema, listas para `style` (React las asigna una a una, sin armar texto de estilos). */
export function variablesDelTema(tema: TemaDelNegocio): Record<string, string> {
  return {
    "--principal": tema.principal,
    "--texto-principal": tema.textoPrincipal,
    "--acento": tema.acento,
    // Las variables del sistema de diseño (botones, tintes, foco) toman el color principal del negocio.
    ...variablesDeMarca(temaDeMarca(tema.principal)),
  };
}
