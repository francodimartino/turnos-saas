import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render } from "@testing-library/react";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { negocioDePrueba } from "../../test/falsoBackend";
import { temaNegocio, variablesDeNegocio } from "../../paginas/negocio/reserva/talon/temaNegocio";
import { contraste } from "../ui/tema";
import { EncabezadoNegocio } from "./EncabezadoNegocio";
import { calculado, escribirHoja } from "../../test/estilos";

// Se mide lo que pinta el encabezado de verdad en la reserva: el color que le da la cascada de `negocio.css`, con las
// variables del tema del negocio, sobre el fondo de la página.
const hoja = document.createElement("style");
escribirHoja(hoja, readFileSync(join(import.meta.dirname, "negocio.css"), "utf8"));
beforeAll(() => document.head.append(hoja));
afterAll(() => hoja.remove());

const PASOS = ["00", "33", "66", "80", "99", "cc", "ff"];
const GRILLA = PASOS.flatMap((r) => PASOS.flatMap((g) => PASOS.map((b) => `#${r}${g}${b}`)));

describe("contraste del encabezado del negocio", () => {
  it.each([
    ["el violeta por defecto", [null]],
    ["el negro", ["#000000"]],
    ["una grilla de colores", GRILLA],
  ])("con %s, el nombre y la dirección tienen 4,5:1 o más sobre el fondo", (_nombre, colores) => {
    const { container } = render(<EncabezadoNegocio negocio={negocioDePrueba()} />);
    // Un color testigo en la variable comprueba que el encabezado se pinta con ella.
    document.documentElement.style.setProperty("--negocio-texto", "#010203");
    expect(calculado(container.querySelector(".encabezado-negocio")!, "color")).toBe("rgb(1, 2, 3)");
    document.documentElement.removeAttribute("style");
    for (const color of colores) {
      const variables = variablesDeNegocio(temaNegocio(color));
      expect(contraste(variables["--negocio-texto"]!, variables["--negocio-fondo"]!), String(color)).toBeGreaterThanOrEqual(4.5);
    }
  });
});
