import { describe, expect, it } from "vitest";
import { formatearDuracion, formatearPrecio } from "./formatos";

describe("formatearDuracion", () => {
  it.each([
    [5, "5 min"],
    [30, "30 min"],
    [59, "59 min"],
    [60, "1 h"],
    [90, "1 h 30 min"],
    [120, "2 h"],
    [135, "2 h 15 min"],
  ])("%i minutos se lee %s", (minutos, texto) => expect(formatearDuracion(minutos)).toBe(texto));
});

describe("formatearPrecio", () => {
  it("usa punto de miles y sin centavos si el precio es entero", () => {
    expect(formatearPrecio(8500)).toBe("$ 8.500");
    expect(formatearPrecio(1250000)).toBe("$ 1.250.000");
  });

  it("muestra dos decimales con coma si hay centavos", () => {
    expect(formatearPrecio(24000.5)).toBe("$ 24.000,50");
  });

  it.each([0, -5, -0.5, Number.NaN, Number.POSITIVE_INFINITY, null, undefined])("muestra Consultar con el precio %s", (precio) => expect(formatearPrecio(precio)).toBe("Consultar"));
  it("formatea valores grandes y con decimales", () => {
    expect(formatearPrecio(123456789)).toBe("$ 123.456.789");
    expect(formatearPrecio(0.5)).toBe("$ 0,50");
  });
});
