/**
 * Los colores del negocio: se validan como `#RRGGBB` antes de usarse y de ellos se derivan los tonos que cumplen
 * contraste AA (WCAG 2.1) en cada uso. Un valor inválido cae al color por defecto; nunca se inserta crudo en un estilo.
 */

import { contraste, esColorHex, oscurecerHastaContraste, temaDeMarca, textoSobre, variablesDeMarca } from "../ui/tema";

export const PRINCIPAL_POR_DEFECTO = "#0B4F8A";
export const SECUNDARIO_POR_DEFECTO = "#B45309";

/** Fondo de la página sobre el que se apoyan bordes, foco y texto de acento (el más oscuro de las superficies). */
const FONDO_DE_PAGINA = "#F5F7FA";
const MINIMO_TEXTO_AA = 4.5;

export { contraste, esColorHex, textoSobre };

export interface TemaDelNegocio {
  principal: string;
  secundario: string;
  /** Texto sobre un fondo `principal` (botones, horario elegido, cabecera). */
  textoPrincipal: string;
  /** Texto sobre un fondo `secundario`. */
  textoSecundario: string;
  /** El principal llevado a un tono con contraste AA sobre el fondo de la página: bordes, foco, enlaces. */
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
    acento: oscurecerHastaContraste(p, FONDO_DE_PAGINA, MINIMO_TEXTO_AA),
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
