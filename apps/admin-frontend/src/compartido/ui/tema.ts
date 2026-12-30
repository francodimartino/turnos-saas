/**
 * Del color del negocio a la paleta de la interfaz, con contraste AA (WCAG 2.1) en cada uso: ocupa el lugar del
 * violeta de la marca y el resto de la paleta de `tokens.css` se conserva. Un valor que no sea `#RRGGBB` cae al
 * violeta; nunca se inserta crudo en un estilo.
 */

/** Los colores de `tokens.css` que hacen falta para calcular contrastes (un test verifica que coincidan). */
export const MARCA_POR_DEFECTO = "#3A1FC4";
export const FONDO = "#F3EEE3";
export const TINTA = "#1B1235";
export const AMARILLO = "#FFD84D";
export const VIOLETA_SUAVE = "#B7ABF2";
const BLANCO = "#FFFFFF";
const NEGRO = "#000000";
const MINIMO_TEXTO_AA = 4.5;
const MINIMO_BORDE_AA = 3;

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
  return contraste(BLANCO, fondo) >= contraste(NEGRO, fondo) ? BLANCO : NEGRO;
}

/** Oscurece `color` hacia el negro hasta que contraste al menos `minimo` con `fondo`. */
export function oscurecerHastaContraste(color: string, fondo: string, minimo: number): string {
  const [r, g, b] = aRgb(color);
  for (let paso = 0; paso <= 40; paso++) {
    const f = 1 - paso / 40;
    const candidato = aHex([r * f, g * f, b * f]);
    if (contraste(candidato, fondo) >= minimo) return candidato;
  }
  return NEGRO;
}

/** `proporcion` de `color` sobre `base`. */
function mezclar(base: string, color: string, proporcion: number): string {
  const [a, b] = [aRgb(base), aRgb(color)];
  return aHex(a.map((c, i) => c + (b[i]! - c) * proporcion) as unknown as Rgb);
}

export interface TemaDeMarca {
  /** El color tal cual: superficies grandes, barras, puntos. */
  marca: string;
  sobreMarca: string;
  /** Contorno de foco sobre una superficie de la marca: amarillo, o el color del texto si no se distingue (3:1). */
  focoSobreMarca: string;
  /** La marca aclarada sobre el papel: decoración, nunca detrás de texto chico. */
  suave: string;
  /** Relleno del botón principal de la página del negocio. */
  boton: string;
  sobreBoton: string;
  /** Borde del botón principal: el relleno, salvo que sea tan claro que no se distinga del papel. */
  bordeBoton: string;
  /** La marca llevada a 4,5:1 sobre el papel y el tinte: enlaces, texto de color y selección. */
  acento: string;
  /** 8 % y 18 % de la marca sobre el papel. */
  tinte: string;
  tinteFuerte: string;
}

export function temaDeMarca(color: string | null | undefined): TemaDeMarca {
  const marca = esColorHex(color) ? color.toUpperCase() : MARCA_POR_DEFECTO;
  const sobreMarca =
    contraste(BLANCO, marca) >= MINIMO_TEXTO_AA ? BLANCO : contraste(TINTA, marca) >= MINIMO_TEXTO_AA ? TINTA : textoSobre(marca);
  const tinte = mezclar(FONDO, marca, 0.08);
  const acento = oscurecerHastaContraste(marca, tinte, MINIMO_TEXTO_AA);
  return {
    marca,
    sobreMarca,
    focoSobreMarca: contraste(AMARILLO, marca) >= MINIMO_BORDE_AA ? AMARILLO : sobreMarca,
    suave: marca === MARCA_POR_DEFECTO ? VIOLETA_SUAVE : mezclar(FONDO, marca, 0.35),
    boton: marca,
    sobreBoton: sobreMarca,
    bordeBoton: contraste(marca, FONDO) >= MINIMO_BORDE_AA ? marca : acento,
    acento,
    tinte,
    tinteFuerte: mezclar(FONDO, marca, 0.18),
  };
}

/** Variables CSS de la marca, listas para `style` (React las asigna una a una, sin armar texto de estilos). */
export function variablesDeMarca(tema: TemaDeMarca): Record<string, string> {
  return {
    "--violeta": tema.marca,
    "--violeta-suave": tema.suave,
    "--sobre-violeta": tema.sobreMarca,
    "--foco-sobre-violeta": tema.focoSobreMarca,
    // Los nombres por función se resuelven en `:root`, así que también hay que pisarlos.
    "--ui-marca": tema.marca,
    "--ui-sobre-marca": tema.sobreMarca,
    "--ui-boton": tema.boton,
    "--ui-sobre-boton": tema.sobreBoton,
    "--ui-borde-boton": tema.bordeBoton,
    "--ui-acento": tema.acento,
    "--ui-tinte": tema.tinte,
    "--ui-tinte-fuerte": tema.tinteFuerte,
  };
}
