import { describe, expect, it } from "vitest";
import { incumplimientoDeEmail, LARGO_MAXIMO_EMAIL } from "./validacionEmail";

describe("incumplimientoDeEmail", () => {
  it.each(["ana@ejemplo.com", "  ana@ejemplo.com  ", "ana.perez+turnos@sub.ejemplo.com.ar"])("acepta %j", (email) => {
    expect(incumplimientoDeEmail(email)).toBeNull();
  });

  it.each(["", "   "])("vacío %j", (email) => {
    expect(incumplimientoDeEmail(email)).toBe("Escribí el email nuevo.");
  });

  it.each(["ana", "ana@", "@ejemplo.com", "ana@ejemplo", "ana@@ejemplo.com", "ana perez@ejemplo.com", "ana@ejemplo..com", "ana@.com"])(
    "forma inválida %j",
    (email) => {
      expect(incumplimientoDeEmail(email)).toBe("El email no tiene un formato válido.");
    },
  );

  it("borde del largo: 254 se acepta y 255 no", () => {
    const con = (largo: number) => "a".repeat(largo - "@e.com".length).concat("@e.com");
    expect(incumplimientoDeEmail(con(LARGO_MAXIMO_EMAIL))).toBeNull();
    expect(incumplimientoDeEmail(con(LARGO_MAXIMO_EMAIL + 1))).toMatch(/254 caracteres/);
  });
});
