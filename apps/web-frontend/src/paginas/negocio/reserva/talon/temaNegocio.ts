import { AMARILLO, contraste, esColorHex, FONDO, MARCA_POR_DEFECTO, temaDeMarca, textoSobre, TINTA, variablesDeMarca } from "../../../../compartido/ui/tema";

// Sobre la tinta, el texto que corresponde es el blanco.
const BLANCO = textoSobre(TINTA);
const MINIMO_TEXTO_AA = 4.5;
const MINIMO_BORDE_AA = 3;

/*
 * La página de reservas pinta el fondo con el color del negocio (complemento 1, punto 3). Lo demás sale de acá: texto,
 * acento, botón principal y ranura, cada uno con contraste suficiente.
 */

export interface TemaNegocio {
  /** El color del negocio; se oscurece solo si ni el blanco ni la tinta llegan a 4,5:1 sobre él. */
  fondo: string;
  /** Texto y enlaces sobre el fondo. */
  texto: string;
  /** Fecha del talón, sello y palabras de la frase: 4,5:1 sobre blanco y sobre papel. */
  acento: string;
  boton: string;
  botonTexto: string;
  /** Subrayado de las palabras tocables de la frase. */
  subrayado: string;
  ranura: string;
  /** El fondo es casi papel: el talón necesita un borde para distinguirse. */
  contorno: boolean;
}

/** Oscurece `color` (`#RRGGBB`) una proporción `k` hacia el negro (0 lo deja igual). */
function oscurecer(color: string, k: number): string {
  const canal = (i: number) => Math.max(0, Math.round(parseInt(color.slice(i, i + 2), 16) * (1 - k)));
  return `#${[1, 3, 5].map((i) => canal(i).toString(16).padStart(2, "0")).join("").toUpperCase()}`;
}

export function temaNegocio(color: string | null | undefined): TemaNegocio {
  const base = esColorHex(color) ? color.toUpperCase() : MARCA_POR_DEFECTO;
  let fondo = base;
  if (Math.max(contraste(base, BLANCO), contraste(base, TINTA)) < MINIMO_TEXTO_AA) {
    for (let k = 0.02; contraste(fondo, BLANCO) < MINIMO_TEXTO_AA; k += 0.02) fondo = oscurecer(base, k);
  }
  const texto = contraste(fondo, BLANCO) >= contraste(fondo, TINTA) ? BLANCO : TINTA;
  let acento = base;
  for (let k = 0.02; Math.min(contraste(acento, BLANCO), contraste(acento, FONDO)) < MINIMO_TEXTO_AA; k += 0.02) {
    acento = oscurecer(base, k);
  }
  const [boton, botonTexto] =
    contraste(AMARILLO, fondo) >= MINIMO_BORDE_AA ? [AMARILLO, TINTA] : texto === TINTA ? [TINTA, BLANCO] : [BLANCO, TINTA];
  return {
    fondo,
    texto,
    acento,
    boton,
    botonTexto,
    subrayado: boton === BLANCO ? AMARILLO : boton,
    ranura: contraste(TINTA, fondo) >= 1.5 ? TINTA : BLANCO,
    contorno: contraste(FONDO, fondo) < 1.25,
  };
}

/** Variables CSS de la página de reservas, listas para `style`. */
export function variablesDeNegocio(tema: TemaNegocio): Record<string, string> {
  return {
    "--negocio-fondo": tema.fondo,
    "--negocio-texto": tema.texto,
    "--negocio-acento": tema.acento,
    "--negocio-boton": tema.boton,
    "--negocio-boton-texto": tema.botonTexto,
    "--negocio-subrayado": tema.subrayado,
    "--negocio-ranura": tema.ranura,
    // Las piezas comunes que viven dentro de las hojas y las tarjetas (horarios, chips) usan el acento del negocio.
    ...variablesDeMarca(temaDeMarca(tema.acento)),
  };
}
