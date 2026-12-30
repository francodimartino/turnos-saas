/**
 * Los colores del negocio: se validan como `#RRGGBB` antes de usarse y de ellos se derivan los tonos que cumplen
 * contraste AA (WCAG 2.1) en cada uso. Un valor inválido cae al color por defecto; nunca se inserta crudo en un estilo.
 */

import { AMARILLO, contraste, esColorHex, FONDO, MARCA_POR_DEFECTO, oscurecerHastaContraste, temaDeMarca, textoSobre, variablesDeMarca } from "../ui/tema";

/** Sin color propio, el violeta de la marca; sin secundario, el amarillo. */
export const PRINCIPAL_POR_DEFECTO = MARCA_POR_DEFECTO;
export const SECUNDARIO_POR_DEFECTO = AMARILLO;

const MINIMO_TEXTO_AA = 4.5;

export { contraste, esColorHex, textoSobre };

export interface TemaDelNegocio {
  principal: string;
  secundario: string;
  /** Texto sobre un fondo `principal` (botones, horario elegido, cabecera). */
  textoPrincipal: string;
  /** Texto sobre un fondo `secundario`. */
  textoSecundario: string;
  /** El principal llevado a un tono con contraste AA sobre el papel de la página (`FONDO`): bordes y foco. */
  acento: string;
}

export function temaDelNegocio(principal: string | null, secundario: string | null): TemaDelNegocio {
  const p = esColorHex(principal) ? principal.toUpperCase() : PRINCIPAL_POR_DEFECTO;
  const s = esColorHex(secundario) ? secundario.toUpperCase() : SECUNDARIO_POR_DEFECTO;
  return {
    principal: p,
    secundario: s,
    textoPrincipal: textoSobre(p),
    textoSecundario: textoSobre(s),
    acento: oscurecerHastaContraste(p, FONDO, MINIMO_TEXTO_AA),
  };
}

/** Variables CSS del tema, listas para `style` (React las asigna una a una, sin armar texto de estilos). */
export function variablesDelTema(tema: TemaDelNegocio): Record<string, string> {
  return {
    "--principal": tema.principal,
    "--secundario": tema.secundario,
    "--texto-principal": tema.textoPrincipal,
    "--texto-secundario": tema.textoSecundario,
    "--acento": tema.acento,
    // Las variables del sistema de diseño (botones, tintes, foco) toman el color principal del negocio.
    ...variablesDeMarca(temaDeMarca(tema.principal)),
  };
}
