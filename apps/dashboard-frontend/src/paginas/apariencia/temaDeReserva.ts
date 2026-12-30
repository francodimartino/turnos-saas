import { AMARILLO, contraste, esColorHex, FONDO, MARCA_POR_DEFECTO, textoSobre, TINTA } from "../../compartido/ui/tema";

/*
 * Los colores con que la web de reservas pinta la página de un negocio, para la vista previa. Es la misma cuenta que
 * `temaNegocio` en `apps/web-frontend` (los frontends no comparten paquete): si cambia allá, se cambia acá.
 */

// Sobre la tinta, el texto que corresponde es el blanco.
const BLANCO = textoSobre(TINTA);
const MINIMO_TEXTO_AA = 4.5;
const MINIMO_BORDE_AA = 3;

function oscurecer(color: string, k: number): string {
  const canal = (i: number) => Math.max(0, Math.round(parseInt(color.slice(i, i + 2), 16) * (1 - k)));
  return `#${[1, 3, 5].map((i) => canal(i).toString(16).padStart(2, "0")).join("").toUpperCase()}`;
}

export function temaDeReserva(color: string) {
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
    /** El color elegido no se leía y el fondo quedó más oscuro. */
    ajustado: fondo !== base,
    /** El fondo es casi papel: lleva un borde para distinguirse. */
    contorno: contraste(FONDO, fondo) < 1.25,
  };
}
