import { describe, expect, it } from "vitest";
import { DATOS_VACIOS, normalizarNombre, validarDatos } from "./datos";

const BUENOS = { nombre: "Ana Pérez", telefono: "11 5550 0101", email: "ana@ejemplo.com", aceptaPolitica: true };

describe("normalizarNombre", () => {
  it("recorta", () => expect(normalizarNombre("  Ana  ")).toBe("Ana"));
  it.each(["", "   ", "Ana\u0000", "Ana\nPérez"])("rechaza %j", (n) => expect(normalizarNombre(n)).toBeNull());
});

describe("validarDatos", () => {
  it("con todo bien no hay errores", () => expect(validarDatos(BUENOS, { email: true })).toEqual({}));

  it("con todo vacío pide cada dato y la aceptación, con mensajes claros", () => {
    expect(validarDatos(DATOS_VACIOS, { email: true })).toEqual({
      nombre: "Decinos tu nombre.",
      telefono: "Revisá el número de WhatsApp.",
      email: "Revisá el email.",
      aceptaPolitica: "Para seguir, aceptá la política de privacidad.",
    });
  });

  it("sin pedir el email no lo valida", () => {
    expect(validarDatos({ ...BUENOS, email: "" }, { email: false })).toEqual({});
  });

  it("un teléfono inválido pide revisarlo", () => {
    expect(validarDatos({ ...BUENOS, telefono: "12345" }, { email: true }).telefono).toBe("Revisá el número de WhatsApp.");
  });

  it("un email inválido pide revisarlo", () => {
    expect(validarDatos({ ...BUENOS, email: "ana@" }, { email: true }).email).toBe("Revisá el email.");
  });

  it("un nombre con caracteres de control o demasiado largo se rechaza", () => {
    expect(validarDatos({ ...BUENOS, nombre: "Ana\u0007" }, { email: true }).nombre).toMatch(/caracteres/);
    expect(validarDatos({ ...BUENOS, nombre: "a".repeat(101) }, { email: true }).nombre).toMatch(/100/);
  });

  it("sin aceptar la política no pasa", () => {
    expect(validarDatos({ ...BUENOS, aceptaPolitica: false }, { email: true })).toHaveProperty("aceptaPolitica");
  });
});
