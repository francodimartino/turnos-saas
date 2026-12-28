import { describe, expect, it } from "vitest";
import { BYTES_MAXIMOS, incumplimientoDePolitica } from "./politicaContrasena";

describe("incumplimientoDePolitica", () => {
  it("acepta una contraseña que cumple todo", () => {
    expect(incumplimientoDePolitica("Abcdefgh1234!")).toBeNull();
  });

  it("acepta justo 12 caracteres y justo 72 bytes", () => {
    expect(incumplimientoDePolitica("Abcdefgh12!x")).toBeNull();
    const en72 = "Aa1!" + "x".repeat(BYTES_MAXIMOS - 4);
    expect(incumplimientoDePolitica(en72)).toBeNull();
  });

  it("rechaza 11 caracteres y 73 bytes", () => {
    expect(incumplimientoDePolitica("Abcdefgh12!")).toMatch(/al menos 12/);
    expect(incumplimientoDePolitica("Aa1!" + "x".repeat(BYTES_MAXIMOS - 3))).toMatch(/72 bytes/);
  });

  it("cuenta bytes y no caracteres", () => {
    // 36 letras "ñ" son 72 bytes; sumarle los requisitos pasa el borde.
    expect(incumplimientoDePolitica("Aa1!" + "ñ".repeat(35))).toMatch(/72 bytes/);
    expect(incumplimientoDePolitica("Aa1!" + "ñ".repeat(34))).toBeNull();
  });

  it.each([
    ["abcdefgh1234!", /mayúscula/],
    ["ABCDEFGH1234!", /minúscula/],
    ["Abcdefghijkl!", /número/],
    ["Abcdefgh12345", /símbolo/],
    ["", /al menos 12/],
    ["            ", /minúscula/],
  ])("rechaza %j", (contrasena, mensaje) => {
    expect(incumplimientoDePolitica(contrasena)).toMatch(mensaje);
  });
});
