import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen } from "@testing-library/react";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { Hoja } from "./compartido/ui/Hoja";
import { Talon } from "./compartido/ui/Talon";

const leer = (ruta: string) => readFileSync(join(import.meta.dirname, ruta), "utf8").replace(/\r\n/g, "\n");
const tokens = leer("compartido/ui/tokens.css");
const componentes = leer("compartido/ui/componentes.css");
const estilo = document.createElement("style");

beforeAll(() => {
  estilo.textContent = componentes;
  document.head.append(estilo);
});
afterAll(() => estilo.remove());

/** El valor que fija tokens.css para un `var(--x)`. */
const token = (valor: string) => valor.replace(/var\((--[\w-]+)\)/, (_, nombre: string) => new RegExp(`${nombre}: ([^;]+);`).exec(tokens)![1]!);

describe("medidas de las hojas y el talón, sobre el CSS aplicado", () => {
  it("la hoja mide como mucho 88vh y desplaza por dentro", () => {
    render(
      <Hoja titulo="Una hoja" alCerrar={() => undefined}>
        contenido
      </Hoja>,
    );
    const estilos = getComputedStyle(screen.getByRole("dialog"));
    expect(estilos.maxHeight).toMatch(/^88d?vh$/);
    expect(estilos.overflowY).toBe("auto");
  });

  it("el cajón lateral respeta el mismo alto máximo", () => {
    expect(componentes).not.toMatch(/max-height: none/);
    expect(componentes).toMatch(/\.ui-velo-lateral \.ui-hoja \{\s+height: 88vh;/);
  });

  it.each([
    ["tarea", "20px", "22px"],
    ["detalle", "24px", "26px"],
  ] as const)("talón %s: radio %s, muescas de %s, cuerpo 20 y pie 14 x 20", (variante, radio, muesca) => {
    render(
      <Talon variante={variante} pie="pie">
        cuerpo
      </Talon>,
    );
    const talon = screen.getByRole("article");
    const pie = talon.querySelector(".ui-talon-pie")!;
    expect(token(getComputedStyle(talon).borderRadius)).toBe(radio);
    expect(getComputedStyle(talon.querySelector(".ui-talon-cuerpo")!).padding).toBe("20px");
    expect(getComputedStyle(pie).padding).toBe("14px 20px");
    expect(getComputedStyle(pie).getPropertyValue("--ui-muesca")).toBe(muesca);
  });
});
