import { render, screen, waitFor } from "@testing-library/react";
import { useRef } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { simularTitulos } from "./medidasSimuladas";
import { ajustarTitulo, useTituloAjustado } from "./useTituloAjustado";

function crear() {
  const el = document.createElement("h2");
  el.dataset["titulo"] = "";
  return el;
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("título con una palabra muy larga", () => {
  it.each([
    [390, 12, "30px", ""],
    [320, 12, "24px", ""],
    [390, 30, "24px", "anywhere"],
    [320, 30, "24px", "anywhere"],
  ])("a %i px y %i veces la letra: queda en %s", (anchoDePantalla, largo, tamano, corte) => {
    simularTitulos({ ancho: anchoDePantalla, veces: largo });
    const el = crear();
    ajustarTitulo(el);
    expect(el.style.fontSize).toBe(tamano);
    expect(el.style.overflowWrap).toBe(corte || "normal");
    expect(el.style.hyphens).toBe(corte === "" ? "manual" : "auto");
  });

  it("si entra, no toca la letra de la hoja de estilos", () => {
    simularTitulos({ veces: 5 });
    const el = crear();
    ajustarTitulo(el);
    expect(el.style.fontSize).toBe("");
  });

  it("se ajusta al cargar y al cambiar el ancho, también hacia arriba", () => {
    const pantalla = simularTitulos();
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
    pantalla.ancho = 320;
    window.dispatchEvent(new Event("resize"));
    expect(titulo.style.fontSize).toBe("24px");
    pantalla.ancho = 1366;
    window.dispatchEvent(new Event("resize"));
    expect(titulo.style.fontSize).toBe("");
  });

  it("se vuelve a ajustar cuando terminan de cargar las letras", async () => {
    const pantalla = simularTitulos({ veces: 5 });
    let cargadas = () => {};
    Object.defineProperty(document, "fonts", { configurable: true, value: { ready: new Promise<void>((ok) => (cargadas = ok)) } });
    function Titulo() {
      const ref = useRef<HTMLHeadingElement>(null);
      useTituloAjustado(ref);
      return (
        <h2 ref={ref} data-titulo="">
          Hollingsworthington
        </h2>
      );
    }
    render(<Titulo />);
    expect(screen.getByRole("heading").style.fontSize).toBe("");
    pantalla.veces = 12;
    cargadas();
    await waitFor(() => expect(screen.getByRole("heading").style.fontSize).toBe("30px"));
    Reflect.deleteProperty(document, "fonts");
  });

  it("con partes, ajusta cada una de las de adentro", () => {
    simularTitulos();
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
