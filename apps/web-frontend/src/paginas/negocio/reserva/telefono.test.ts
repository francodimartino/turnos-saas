import { describe, expect, it } from "vitest";
import { normalizarTelefono } from "./telefono";

/** Cada caso se contrastó con `turnos_telefonos.normalizar_e164` del servidor: tienen que dar lo mismo. */
const CASOS: [string, string | null][] = [
  ["+5491155500101", "+5491155500101"],
  ["11 5550-0101", "+5491155500101"],
  ["011 15 5550 0101", "+5491155500101"],
  ["0341 15 555 0101", "+5493415550101"],
  ["541155500101", "+5491155500101"],
  ["5491155500101", "+5491155500101"],
  ["+54 9 11 5550 0101", "+5491155500101"],
  ["+1 202 555 0101", "+12025550101"],
  ["00 1 202 555 0101", "+12025550101"],
  ["+34 600 123 456", "+34600123456"],
  ["(011) 4555-0101", "+5491145550101"],
  ["02966 15 123456", "+5492966123456"],
  ["15 5550 0101", "+5491555500101"],
  ["911 5550 0101", "+5491155500101"],
  ["549 11 5550 0101", "+5491155500101"],
  ["0054 9 11 5550 0101", "+5491155500101"],
  ["abc", null],
  ["", null],
  ["   ", null],
  ["+", null],
  ["1234567", null],
  ["11 5550 010", null],
  ["+0123456789", null],
  ["+5411555 0101", null],
  ["++5491155500101", null],
  ["11 5550 0101 ext 2", null],
  ["١١٥٥٥٠٠١٠١", null],
];

describe("normalizarTelefono", () => {
  it.each(CASOS)("%j -> %j", (entrada, esperado) => {
    expect(normalizarTelefono(entrada)).toBe(esperado);
  });

  it("es idempotente", () => {
    for (const [, salida] of CASOS) if (salida !== null) expect(normalizarTelefono(salida)).toBe(salida);
  });
});
