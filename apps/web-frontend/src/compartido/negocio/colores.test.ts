import { describe, expect, it } from "vitest";
import { contraste, esColorHex, PRINCIPAL_POR_DEFECTO, temaDelNegocio, textoSobre, variablesDelTema } from "./colores";

const FONDO_DE_PAGINA = "#F3EEE3";

/** Una grilla de colores que incluye los difíciles: amarillos, grises medios, blancos, negros y saturados. */
function muestra(): string[] {
  const pasos = [0, 51, 102, 128, 153, 204, 255];
  const colores: string[] = [];
  for (const r of pasos) for (const g of pasos) for (const b of pasos) {
    colores.push(`#${[r, g, b].map((c) => c.toString(16).padStart(2, "0")).join("")}`);
  }
  return colores;
}

describe("esColorHex", () => {
  it.each(["#0B4F8A", "#ffffff", "#AbCdEf"])("acepta %s", (c) => expect(esColorHex(c)).toBe(true));
  it.each([
    ["sin almohadilla", "0B4F8A"],
    ["corto", "#FFF"],
    ["cinco dígitos", "#12345"],
    ["siete dígitos", "#1234567"],
    ["letras fuera de hex", "#GGGGGG"],
    ["con alfa", "#0B4F8AFF"],
    ["nombre de color", "red"],
    ["función css", "rgb(0,0,0)"],
    ["inyección de estilo", "#0B4F8A;background:url(//x)"],
    ["salto de línea final", "#0B4F8A\n"],
    ["vacío", ""],
    ["no es texto", 123],
    ["nulo", null],
  ])("rechaza %s", (_nombre, valor) => expect(esColorHex(valor)).toBe(false));
});

describe("temaDelNegocio", () => {
  it("usa el color principal válido del negocio (en mayúsculas)", () => {
    expect(temaDelNegocio("#d81b60")).toMatchObject({ principal: "#D81B60" });
  });

  it.each([
    ["nulo", null],
    ["inválido", "azul"],
    ["con estilo inyectado", "#000000;position:fixed"],
  ])("con un color %s cae al color por defecto", (_nombre, principal) => {
    const tema = temaDelNegocio(principal);
    expect(tema.principal).toBe(PRINCIPAL_POR_DEFECTO);
    for (const valor of Object.values(variablesDelTema(tema))) expect(valor).toMatch(/^#[0-9A-F]{6}$/);
  });

  it("el color por defecto es el violeta de la marca, cumple AA con su texto y no hay color secundario", () => {
    const tema = temaDelNegocio(null);
    expect(tema.principal).toBe("#3A1FC4");
    expect(contraste(tema.principal, tema.textoPrincipal)).toBeGreaterThanOrEqual(4.5);
    expect(variablesDelTema(tema)).not.toHaveProperty("--secundario");
  });
});

describe("contraste AA con cualquier color del negocio", () => {
  const colores = muestra();

  it("el texto de botones y horarios elegidos (blanco o negro) tiene al menos 4,5:1 sobre el color principal", () => {
    for (const color of colores) {
      const texto = textoSobre(color);
      expect(contraste(color, texto), `${color} con ${texto}`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("elige texto blanco sobre fondos oscuros y negro sobre claros", () => {
    expect(textoSobre("#0B4F8A")).toBe("#FFFFFF");
    expect(textoSobre("#000000")).toBe("#FFFFFF");
    expect(textoSobre("#FFFFFF")).toBe("#000000");
    expect(textoSobre("#FFEB3B")).toBe("#000000");
    expect(textoSobre("#808080")).toBe("#000000");
  });

  it("el acento (bordes, foco, texto de enlace) tiene al menos 4,5:1 sobre el fondo de la página", () => {
    for (const color of colores) {
      const { acento } = temaDelNegocio(color);
      expect(contraste(acento, FONDO_DE_PAGINA), `${color} -> ${acento}`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("un color que ya contrasta queda como está y uno claro se oscurece sin perder el tono", () => {
    expect(temaDelNegocio("#0B4F8A").acento).toBe("#0B4F8A");
    expect(temaDelNegocio("#FFEB3B").acento).not.toBe("#FFEB3B");
  });

  it("calcula el contraste conocido de blanco sobre negro", () => {
    expect(contraste("#FFFFFF", "#000000")).toBeCloseTo(21, 5);
    expect(contraste("#777777", "#FFFFFF")).toBeCloseTo(4.48, 1);
  });
});

describe("el color del negocio ocupa el lugar del violeta", () => {
  it("pisa las variables de marca y conserva el resto de la paleta", () => {
    const variables = variablesDelTema(temaDelNegocio("#0B4F8A"));
    expect(variables["--violeta"]).toBe("#0B4F8A");
    expect(variables["--ui-boton"]).toBe("#0B4F8A");
    for (const nombre of ["--tinta", "--papel", "--amarillo", "--durazno", "--menta", "--lila", "--linea", "--ui-fondo", "--ui-tinta"])
      expect(variables).not.toHaveProperty(nombre);
  });

  it("el texto sobre ese color tiene al menos 4,5:1", () => {
    for (const color of muestra()) {
      const variables = variablesDelTema(temaDelNegocio(color));
      expect(contraste(variables["--violeta"]!, variables["--sobre-violeta"]!), color).toBeGreaterThanOrEqual(4.5);
    }
  });
});
