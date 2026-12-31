import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/** Las declaraciones de las reglas cuyo selector termina en `selector`. */
function reglas(ruta: string, selector: string): string {
  const hoja = readFileSync(join(import.meta.dirname, ruta), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
  return [...hoja.matchAll(/([^{}]+)\{([^{}]*)\}/g)]
    .filter(([, s]) => s!.trim().endsWith(selector))
    .map(([, , cuerpo]) => cuerpo)
    .join("");
}

describe("lo que el diseño fija en las hojas de estilo", () => {
  it("el contacto del enlace va separado por una línea y se puede seleccionar", () => {
    const contacto = reglas("negocio/enlace/enlace.css", ".enlace-contacto");
    expect(contacto).toMatch(/border-top: 1px solid/);
    expect(contacto).toMatch(/user-select: text;/);
  });

  it("la política aceptada de Mis datos va en 13 px y sin tarjeta", () => {
    const politica = reglas("misDatos/misDatos.css", ".datos-politica");
    expect(politica).toMatch(/font-size: 13px;/);
    expect(politica).not.toMatch(/background|border|padding|box-shadow/);
  });

  it("el enlace 'Mis turnos' del encabezado no se parte", () => {
    expect(reglas("../compartido/negocio/negocio.css", ".encabezado-negocio > a")).toMatch(/white-space: nowrap;/);
  });
});
