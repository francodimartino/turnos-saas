import { useEffect, useLayoutEffect, type RefObject } from "react";

/** Hasta dónde se achica la letra antes de cortar la palabra con guion. */
const MINIMO = 24;

/**
 * Una palabra que no entra en un título primero achica la letra de a 2 px, hasta 24, y recién después se corta con guion.
 * Parte siempre del tamaño que da la hoja de estilos (con el zoom y la letra que eligió la persona) y da una cantidad
 * acotada de pasos.
 */
export function ajustarTitulo(el: HTMLElement): void {
  el.style.fontSize = "";
  el.style.overflowWrap = "normal";
  el.style.hyphens = "manual";
  let tamano = parseFloat(getComputedStyle(el).fontSize);
  while (el.scrollWidth > el.clientWidth && tamano > MINIMO) {
    tamano = Math.max(MINIMO, tamano - 2);
    el.style.fontSize = `${tamano}px`;
  }
  if (el.scrollWidth > el.clientWidth) {
    el.style.hyphens = "auto";
    el.style.overflowWrap = "anywhere";
  }
}

function ajustarEn(el: HTMLElement | null, partes: string | undefined): void {
  if (el === null) return;
  if (partes === undefined) ajustarTitulo(el);
  else el.querySelectorAll<HTMLElement>(partes).forEach(ajustarTitulo);
}

/**
 * Ajusta el título de `ref` al dibujarlo, al cambiar el ancho de la ventana y cuando terminan de cargar las letras. Con
 * `partes` se ajusta cada uno de esos elementos de adentro (los que tienen su propio tamaño de letra).
 */
export function useTituloAjustado(ref: RefObject<HTMLElement | null>, partes?: string): void {
  useLayoutEffect(() => ajustarEn(ref.current, partes));
  useEffect(() => {
    let vigente = true;
    const ajustar = () => {
      if (vigente) ajustarEn(ref.current, partes);
    };
    window.addEventListener("resize", ajustar);
    void document.fonts?.ready.then(ajustar);
    return () => {
      vigente = false;
      window.removeEventListener("resize", ajustar);
    };
  }, [ref, partes]);
}
