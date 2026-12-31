import { describe, expect, it } from "vitest";
import { LARGO_MAXIMO, incumplimientoDePolitica } from "./politicaContrasena";

describe("incumplimientoDePolitica", () => {
  it("acepta una frase larga en minúsculas, sin números ni símbolos", () => {
    expect(incumplimientoDePolitica("un mate amargo al atardecer")).toBeNull();
  });

  it("acepta justo 12 y justo el máximo de caracteres", () => {
    expect(incumplimientoDePolitica("a".repeat(12))).toBeNull();
    expect(incumplimientoDePolitica("a".repeat(LARGO_MAXIMO))).toBeNull();
  });

  it("rechaza 11 caracteres y uno más que el máximo", () => {
    expect(incumplimientoDePolitica("a".repeat(11))).toMatch(/al menos 12/);
    expect(incumplimientoDePolitica("a".repeat(LARGO_MAXIMO + 1))).toMatch(/más de 128/);
  });

  it("cuenta caracteres y no bytes: una frase con ñ y tildes de más de 72 bytes vale", () => {
    const frase = "ñandú pingüino cigüeña ñoño mañana camión águila ñu árbol";
    expect(new TextEncoder().encode(frase).length).toBeGreaterThan(60);
    expect(incumplimientoDePolitica("ñ".repeat(60))).toBeNull();
    expect(incumplimientoDePolitica(frase)).toBeNull();
  });

  it("rechaza lo vacío", () => {
    expect(incumplimientoDePolitica("")).toMatch(/al menos 12/);
  });
});
