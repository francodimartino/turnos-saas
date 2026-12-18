/**
 * Los colores del negocio: se validan como `#RRGGBB` antes de usarse y de ellos se derivan los tonos que cumplen
 * contraste AA (WCAG 2.1) en cada uso. Un valor inválido cae al color por defecto; nunca se inserta crudo en un estilo.
 */

export const PRINCIPAL_POR_DEFECTO = "#0B4F8A";
export const SECUNDARIO_POR_DEFECTO = "#B45309";

/** Fondo de la página sobre el que se apoyan bordes, foco y texto de acento (el más oscuro de las superficies). */
const FONDO_DE_PAGINA = "#F5F7FA";
const MINIMO_TEXTO_AA = 4.5;

export function esColorHex(valor: unknown): valor is string {
  return typeof valor === "string" && /^#[0-9a-fA-F]{6}$/.test(valor);
}

type Rgb = readonly [number, number, number];

function aRgb(hex: string): Rgb {
  return [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)) as unknown as Rgb;
}

function aHex([r, g, b]: Rgb): string {
  return `#${[r, g, b].map((c) => Math.round(c).toString(16).padStart(2, "0")).join("")}`.toUpperCase();
}

function luminancia(hex: string): number {
  const [r, g, b] = aRgb(hex).map((c) => {
    const v = c / 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  }) as unknown as Rgb;
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** Relación de contraste WCAG entre dos colores (de 1 a 21). */
export function contraste(a: string, b: string): number {
  const [claro, oscuro] = [luminancia(a), luminancia(b)].sort((x, y) => y - x) as [number, number];
  return (claro + 0.05) / (oscuro + 0.05);
}

/** Blanco o negro, el que más contraste da sobre `fondo` (siempre al menos 4,5:1). */
export function textoSobre(fondo: string): "#FFFFFF" | "#000000" {
  return contraste("#FFFFFF", fondo) >= contraste("#000000", fondo) ? "#FFFFFF" : "#000000";
}

/** Oscurece `color` hacia el negro hasta que contraste al menos `minimo` con `fondo`. */
function oscurecerHastaContraste(color: string, fondo: string, minimo: number): string {
  const [r, g, b] = aRgb(color);
  for (let paso = 0; paso <= 20; paso++) {
    const f = 1 - paso / 20;
    const candidato = aHex([r * f, g * f, b * f]);
    if (contraste(candidato, fondo) >= minimo) return candidato;
  }
  return "#000000";
}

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
  };
}
