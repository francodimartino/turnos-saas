import { describe, expect, it } from "vitest";
import { normalizarEmail, soloDigitosDelCodigo } from "./codigo";

describe("normalizarEmail", () => {
  it("recorta y pasa a minúsculas", () => expect(normalizarEmail("  Ana@Ejemplo.COM ")).toBe("ana@ejemplo.com"));
  it.each(["sin-arroba", "a@b", "a b@c.de", "ñandú@ejemplo.test", "a@b.cd\nBcc: x@y.zz", "@x.yz", "", "  ", "x@y@z.ar"])(
    "rechaza %j",
    (e) => expect(normalizarEmail(e)).toBeNull(),
  );
  it("rechaza uno de más de 254 caracteres", () => expect(normalizarEmail(`${"a".repeat(250)}@b.cd`)).toBeNull());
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
