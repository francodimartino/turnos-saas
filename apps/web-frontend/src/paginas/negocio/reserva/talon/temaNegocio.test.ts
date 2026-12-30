import { describe, expect, it } from "vitest";
import { AMARILLO, contraste, FONDO, MARCA_POR_DEFECTO, TINTA } from "../../../../compartido/ui/tema";
import { temaNegocio, variablesDeNegocio } from "./temaNegocio";

const BLANCO = "#FFFFFF";
const PASOS = ["00", "33", "66", "80", "99", "cc", "ff"];
const GRILLA = PASOS.flatMap((r) => PASOS.flatMap((g) => PASOS.map((b) => `#${r}${g}${b}`)));

function cumple(color: string) {
  const t = temaNegocio(color);
  expect(contraste(t.texto, t.fondo), `${color}: texto sobre fondo`).toBeGreaterThanOrEqual(4.5);
  for (const sobre of [BLANCO, FONDO]) expect(contraste(t.acento, sobre), `${color}: acento sobre ${sobre}`).toBeGreaterThanOrEqual(4.5);
  expect(contraste(t.botonTexto, t.boton), `${color}: botón`).toBeGreaterThanOrEqual(4.5);
  expect(contraste(t.boton, t.fondo), `${color}: botón sobre fondo`).toBeGreaterThanOrEqual(3);
}

describe("temaNegocio", () => {
  it("negro: texto blanco, botón amarillo y ranura blanca", () => {
    expect(temaNegocio("#000000")).toMatchObject({ fondo: "#000000", texto: BLANCO, boton: AMARILLO, botonTexto: TINTA, ranura: BLANCO, contorno: false });
    cumple("#000000");
  });

  it("amarillo: texto tinta, botón tinta, acento oscurecido y talón con contorno", () => {
    const t = temaNegocio("#FFD84D");
    expect(t).toMatchObject({ fondo: "#FFD84D", texto: TINTA, boton: TINTA, botonTexto: BLANCO, contorno: true });
    expect(t.acento).not.toBe("#FFD84D");
    expect(temaNegocio("#0B4F8A").contorno).toBe(false);
    cumple("#FFD84D");
  });

  it("blanco: texto tinta, botón tinta, acento gris y talón con contorno", () => {
    const t = temaNegocio("#FFFFFF");
    expect(t).toMatchObject({ texto: TINTA, boton: TINTA, contorno: true });
    expect(t.acento).toMatch(/^#([0-9A-F]{2})\1\1$/);
    cumple("#FFFFFF");
  });

  it("rojo medio: texto tinta, botón tinta y un acento más oscuro", () => {
    const t = temaNegocio("#e8474c");
    expect(t).toMatchObject({ fondo: "#E8474C", texto: TINTA, boton: TINTA });
    expect(t.acento).not.toBe("#E8474C");
    cumple("#e8474c");
  });

  it("azul: texto blanco y botón amarillo, con el color tal cual como acento", () => {
    expect(temaNegocio("#0b4f8a")).toMatchObject({ fondo: "#0B4F8A", texto: BLANCO, boton: AMARILLO, acento: "#0B4F8A" });
    cumple("#0b4f8a");
  });

  it("cumple el contraste con toda una grilla de colores", () => {
    for (const color of GRILLA) cumple(color);
  });

  it.each([null, undefined, "", "rojo", "#000000;position:fixed", "url(https://x)"])("con %s usa el violeta", (valor) => {
    expect(temaNegocio(valor).fondo).toBe(MARCA_POR_DEFECTO);
    for (const v of Object.values(variablesDeNegocio(temaNegocio(valor)))) expect(v).toMatch(/^#[0-9A-F]{6}$/);
  });
});
