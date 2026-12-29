import { describe, expect, it } from "vitest";
import { cuando, vencimiento } from "./presentacion";

// 2026-10-08 12:00 en Buenos Aires.
const AHORA = Date.parse("2026-10-08T15:00:00Z");
const en = (minutos: number) => new Date(AHORA + minutos * 60_000).toISOString();

describe("vencimiento", () => {
  it.each([
    [40, "Vence en 40 min", true],
    [220, "Vence en 3 h 40 min", true],
    [240, "Vence en 4 h", false],
    [20 * 60 + 30, "Vence en 20 h", false],
    [72 * 60, "Vence en 3 días", false],
    [0, "Vencido", true],
    [-5, "Vencido", true],
  ])("a %i minutos dice %s", (minutos, texto, urgente) => {
    expect(vencimiento(en(minutos), AHORA)).toEqual({ texto, urgente });
  });

  it("sin fecha de vencimiento no dice nada", () => {
    expect(vencimiento(null, AHORA)).toBeNull();
  });
});

describe("cuando", () => {
  it("nombra hoy y mañana, y escribe la fecha del resto", () => {
    expect(cuando("2026-10-08T16:30:00-03:00", "2026-10-08")).toBe("hoy 16:30");
    expect(cuando("2026-10-09T10:00:00-03:00", "2026-10-08")).toBe("mañana 10:00");
    expect(cuando("2026-10-12T09:00:00-03:00", "2026-10-08")).toMatch(/^lunes.*12 de octubre, 09:00$/);
  });
});
