import { vi } from "vitest";

/**
 * jsdom no calcula medidas. Acá los títulos (`h1`, `h2`, `.palabra` y lo marcado con `data-titulo`) parten de 34 px y su
 * palabra más larga mide `veces` el tamaño de la letra; se puede cambiar el ancho de la pantalla. Se deshace con
 * `vi.restoreAllMocks()`.
 */
export function simularTitulos({ ancho = 390, veces = 12 } = {}) {
  const pantalla = { ancho, veces };
  const base = window.getComputedStyle.bind(window);
  const pedido = (el: HTMLElement) => parseFloat(el.style.fontSize || "34");
  vi.spyOn(window, "getComputedStyle").mockImplementation((el, pseudo) => {
    const estilo = base(el, pseudo);
    if (el.matches("h1, h2, .palabra, [data-titulo]")) Object.defineProperty(estilo, "fontSize", { configurable: true, value: `${pedido(el as HTMLElement)}px` });
    return estilo;
  });
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(() => pantalla.ancho - 28);
  vi.spyOn(HTMLElement.prototype, "scrollWidth", "get").mockImplementation(function (this: HTMLElement) {
    return this.style.overflowWrap === "anywhere" ? pantalla.ancho - 28 : Math.max(pantalla.ancho - 28, pedido(this) * pantalla.veces);
  });
  return pantalla;
}
