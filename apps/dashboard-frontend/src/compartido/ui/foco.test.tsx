import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { Chip } from "./Pastilla";
import { escribirHoja } from "../../test/estilos";

// El contorno (`outline`) es del foco: si marcara también lo elegido, un botón elegido se vería igual con y sin foco.
// Se cargan todas las hojas de la app, en el orden en que las importa `main.tsx`, para medir la cascada real.
const SRC = join(import.meta.dirname, "../..");
const BASE = ["tokens.css", "base.css", "componentes.css"].map((nombre) => join(import.meta.dirname, nombre));
const PROPIAS = readdirSync(SRC, { recursive: true, encoding: "utf8" })
  .filter((ruta) => ruta.endsWith(".css"))
  .map((ruta) => join(SRC, ruta))
  .filter((ruta) => !BASE.includes(ruta));

const hoja = document.createElement("style");
// jsdom no aplica `:focus-visible`; `:focus` tiene la misma especificidad, así que la cascada se resuelve igual.
escribirHoja(hoja, [...BASE, ...PROPIAS]
  .map((ruta) => readFileSync(ruta, "utf8"))
  .join("\n")
  .replaceAll(":focus-visible", ":focus"));
beforeAll(() => document.head.append(hoja));
afterAll(() => hoja.remove());

/** Todo lo que puede distinguir a la vista un estado de otro. */
function apariencia(elemento: Element) {
  const estilo = getComputedStyle(elemento);
  return ["outline", "outline-offset", "box-shadow", "border", "border-color", "background", "font-weight"].map((p) => estilo.getPropertyValue(p));
}

describe("foco visible sobre un botón elegido", () => {
  it.each([
    ["un botón con aria-pressed", <button key="b" type="button" aria-pressed="true">Turnos</button>],
    [
      "un chip",
      <Chip key="c" seleccionado>
        Turnos
      </Chip>,
    ],
  ])("%s: el foco se distingue del elegido sin foco, y la elección no usa outline", async (_nombre, componente) => {
    render(componente);
    const boton = screen.getByRole("button", { name: "Turnos", pressed: true });
    const sinFoco = apariencia(boton);
    // Sin contorno puede leerse vacío o como ancho y color, pero nunca con un estilo de línea.
    expect(getComputedStyle(boton).getPropertyValue("outline")).not.toMatch(/solid|dashed|dotted|double|auto/);
    await userEvent.tab();
    expect(boton).toHaveFocus();
    // jsdom guarda el estilo calculado hasta que cambia el DOM: el foco solo no lo invalida.
    boton.dataset.enfocado = "si";
    expect(apariencia(boton)).not.toEqual(sinFoco);
    expect(getComputedStyle(boton).getPropertyValue("outline")).toContain("3px solid");
  });
});
