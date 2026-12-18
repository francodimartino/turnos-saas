import { describe, expect, it } from "vitest";
import { DATOS_VACIOS, normalizarEmail, normalizarNombre, soloDigitosDelCodigo, validarDatos } from "./datos";

const BUENOS = { nombre: "Ana Pérez", telefono: "11 5550 0101", email: "ana@ejemplo.com", aceptaPolitica: true };

describe("normalizarEmail", () => {
  it("recorta y pasa a minúsculas", () => expect(normalizarEmail("  Ana@Ejemplo.COM ")).toBe("ana@ejemplo.com"));
  it.each(["sin-arroba", "a@b", "a b@c.de", "ñandú@ejemplo.test", "a@b.cd\nBcc: x@y.zz", "@x.yz", "", "  ", "x@y@z.ar"])(
    "rechaza %j",
    (e) => expect(normalizarEmail(e)).toBeNull(),
  );
  it("rechaza uno de más de 254 caracteres", () => expect(normalizarEmail(`${"a".repeat(250)}@b.cd`)).toBeNull());
});

describe("normalizarNombre", () => {
  it("recorta", () => expect(normalizarNombre("  Ana  ")).toBe("Ana"));
  it.each(["", "   ", "Ana\u0000", "Ana\nPérez"])("rechaza %j", (n) => expect(normalizarNombre(n)).toBeNull());
});

describe("soloDigitosDelCodigo", () => {
  it.each([
    ["123456", "123456"],
    ["123 456", "123456"],
    ["12-34-56", "123456"],
    ["12345678", "123456"],
    ["abc12", "12"],
    ["", ""],
  ])("%j -> %j", (entrada, esperado) => expect(soloDigitosDelCodigo(entrada)).toBe(esperado));
});

describe("validarDatos", () => {
  it("con todo bien no hay errores", () => expect(validarDatos(BUENOS, { email: true })).toEqual({}));

  it("con todo vacío pide cada dato y la aceptación, con mensajes claros", () => {
    expect(validarDatos(DATOS_VACIOS, { email: true })).toEqual({
      nombre: "Escribí tu nombre.",
      telefono: "Escribí tu teléfono.",
      email: "Escribí tu email.",
      aceptaPolitica: "Para reservar tenés que aceptar la política de privacidad.",
    });
  });

  it("sin pedir el email no lo valida", () => {
    expect(validarDatos({ ...BUENOS, email: "" }, { email: false })).toEqual({});
  });

  it("un teléfono inválido dice cómo escribirlo", () => {
    expect(validarDatos({ ...BUENOS, telefono: "12345" }, { email: true }).telefono).toMatch(/código de área/);
  });

  it("un email inválido dice qué forma tiene", () => {
    expect(validarDatos({ ...BUENOS, email: "ana@" }, { email: true }).email).toMatch(/nombre@ejemplo.com/);
  });

  it("un nombre con caracteres de control o demasiado largo se rechaza", () => {
    expect(validarDatos({ ...BUENOS, nombre: "Ana\u0007" }, { email: true }).nombre).toMatch(/caracteres/);
    expect(validarDatos({ ...BUENOS, nombre: "a".repeat(101) }, { email: true }).nombre).toMatch(/100/);
  });

  it("sin aceptar la política no pasa", () => {
    expect(validarDatos({ ...BUENOS, aceptaPolitica: false }, { email: true })).toHaveProperty("aceptaPolitica");
  });
});
