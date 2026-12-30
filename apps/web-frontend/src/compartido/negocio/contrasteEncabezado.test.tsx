import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render } from "@testing-library/react";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { negocioDePrueba } from "../../test/falsoBackend";
import { contraste, temaDelNegocio, variablesDelTema } from "./colores";
import { EncabezadoNegocio } from "./EncabezadoNegocio";

// Se mide lo que pinta el encabezado de verdad: los colores que le da la cascada de `negocio.css`, con las variables
// de `tokens.css` pisadas por el tema del negocio.
const hoja = document.createElement("style");
hoja.textContent = readFileSync(join(import.meta.dirname, "negocio.css"), "utf8");
beforeAll(() => document.head.append(hoja));
afterAll(() => hoja.remove());

const tokens = readFileSync(join(import.meta.dirname, "../ui/tokens.css"), "utf8");
const BASE = Object.fromEntries([...tokens.matchAll(/^\s*(--[\w-]+):\s*(#[0-9a-fA-F]{6}|var\(--[\w-]+\));/gm)].map((m) => [m[1]!, m[2]!]));

function resolver(valor: string, variables: Record<string, string>): string {
  const nombre = /^var\((--[\w-]+)\)$/.exec(valor)?.[1];
  if (nombre) return resolver(variables[nombre] ?? "", variables);
  if (!/^#[0-9a-fA-F]{6}$/.test(valor)) throw new Error(`No es un color que se pueda medir: "${valor}"`);
  return valor;
}

const PASOS = ["00", "33", "66", "80", "99", "cc", "ff"];
const GRILLA = PASOS.flatMap((r) => PASOS.flatMap((g) => PASOS.map((b) => `#${r}${g}${b}`)));

describe("contraste del encabezado del negocio", () => {
  it.each([
    ["el violeta por defecto", [null]],
    ["el negro", ["#000000"]],
    ["una grilla de colores", GRILLA],
  ])("con %s, la dirección y quiénes atienden tienen 4,5:1 o más", (_nombre, colores) => {
    const { container } = render(<EncabezadoNegocio negocio={negocioDePrueba()} />);
    const fondo = getComputedStyle(container.querySelector(".encabezado-negocio")!).getPropertyValue("background");
    const textos = [".direccion", ".atienden", ".atienden-rotulo"].map((s) => getComputedStyle(container.querySelector(s)!).color);
    for (const color of colores) {
      const variables = { ...BASE, ...variablesDelTema(temaDelNegocio(color, null)) };
      for (const texto of textos) {
        expect(contraste(resolver(texto, variables), resolver(fondo, variables)), `${color}: ${texto}`).toBeGreaterThanOrEqual(4.5);
      }
    }
  });
});
