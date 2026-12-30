import { describe, expect, it } from "vitest";
import { formatearTelefono, textoDeBusqueda } from "./telefono";

describe("formatearTelefono", () => {
  it.each([
    ["+5491155500101", "+54 9 11 5550-0101"],
    ["+5493415550101", "+54 9 341 555-0101"],
    ["+5492901550101", "+54 9 2901 55-0101"],
    ["+541155500101", "+54 11 5550-0101"],
  ])("un número argentino %s se muestra %s", (guardado, visto) => {
    expect(formatearTelefono(guardado)).toBe(visto);
  });

  it.each(["+59899123456", "+34600111222", "11 5555-1234", "+549115550", "1100000000", ""])(
    "lo demás se muestra tal cual: %s",
    (guardado) => expect(formatearTelefono(guardado)).toBe(guardado),
  );
});

describe("textoDeBusqueda", () => {
  it.each([
    ["+54 9 11 5550-0101", "+5491155500101"],
    ["5550-0101", "55500101"],
    ["María José", "María José"],
    ["Juan 2", "Juan 2"],
    [" - ", " - "],
  ])("%j se busca como %j", (escrito, buscado) => {
    expect(textoDeBusqueda(escrito)).toBe(buscado);
  });
});
