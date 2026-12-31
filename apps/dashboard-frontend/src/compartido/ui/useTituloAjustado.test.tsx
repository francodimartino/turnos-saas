import { render, screen } from "@testing-library/react";
import { useRef } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ajustarTitulo, useTituloAjustado } from "./useTituloAjustado";

// jsdom no calcula medidas: la palabra más larga mide una cantidad fija de veces el tamaño de la letra.
let ancho = 390;
let veces = 12;
const pedido = (el: HTMLElement) => parseFloat(el.style.fontSize || "34");
const base = window.getComputedStyle.bind(window);

function medir() {
  vi.spyOn(window, "getComputedStyle").mockImplementation((el) => ((el as HTMLElement).dataset["titulo"] === undefined ? base(el) : ({ fontSize: `${pedido(el as HTMLElement)}px` } as CSSStyleDeclaration)));
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(() => ancho - 28);
  vi.spyOn(HTMLElement.prototype, "scrollWidth", "get").mockImplementation(function (this: HTMLElement) {
    return this.style.overflowWrap === "anywhere" ? ancho - 28 : Math.max(ancho - 28, pedido(this) * veces);
  });
}

function crear() {
  const el = document.createElement("h2");
  el.dataset["titulo"] = "";
  return el;
}

afterEach(() => {
  vi.restoreAllMocks();
  ancho = 390;
  veces = 12;
});

describe("título con una palabra muy larga", () => {
  it.each([
    [390, 12, "30px", ""],
    [320, 12, "24px", ""],
    [390, 30, "24px", "anywhere"],
    [320, 30, "24px", "anywhere"],
  ])("a %i px y %i veces la letra: queda en %s", (anchoDePantalla, largo, tamano, corte) => {
    medir();
    ancho = anchoDePantalla;
    veces = largo;
    const el = crear();
    ajustarTitulo(el);
    expect(el.style.fontSize).toBe(tamano);
    expect(el.style.overflowWrap).toBe(corte || "normal");
    expect(el.style.hyphens).toBe(corte === "" ? "manual" : "auto");
  });

  it("si entra, no toca la letra de la hoja de estilos", () => {
    medir();
    veces = 5;
    const el = crear();
    ajustarTitulo(el);
    expect(el.style.fontSize).toBe("");
  });

  it("se ajusta al cargar y al cambiar el ancho, también hacia arriba", () => {
    medir();
    function Titulo() {
      const ref = useRef<HTMLHeadingElement>(null);
      useTituloAjustado(ref);
      return (
        <h2 ref={ref} data-titulo="">
          Maximiliana Hollingsworthington
        </h2>
      );
    }
    render(<Titulo />);
    const titulo = screen.getByRole("heading");
    expect(titulo.style.fontSize).toBe("30px");
    ancho = 320;
    window.dispatchEvent(new Event("resize"));
    expect(titulo.style.fontSize).toBe("24px");
    ancho = 1366;
    window.dispatchEvent(new Event("resize"));
    expect(titulo.style.fontSize).toBe("");
  });

  it("con partes, ajusta cada una de las de adentro", () => {
    medir();
    function Frase() {
      const ref = useRef<HTMLParagraphElement>(null);
      useTituloAjustado(ref, ".palabra");
      return (
        <p ref={ref}>
          Quiero <button className="palabra" data-titulo="">un nombre larguísimo</button>
        </p>
      );
    }
    render(<Frase />);
    expect(screen.getByRole("button").style.fontSize).toBe("30px");
  });
});
