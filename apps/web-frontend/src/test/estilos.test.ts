import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { afterAll, describe, expect, it } from "vitest";
import { CELULAR, escribirHoja, fijarAncho, resolverMedios } from "./estilos";

const hoja = document.head.appendChild(document.createElement("style"));
escribirHoja(
  hoja,
  `.testigo { width: 1px; height: 1px; }
   @media (min-width: 768px) { .testigo { width: 2px; } }
   @media (max-width: 767px) { .testigo { height: 2px; } }`,
);
const testigo = document.body.appendChild(document.createElement("div"));
testigo.className = "testigo";
afterAll(() => {
  fijarAncho(CELULAR);
  hoja.remove();
  testigo.remove();
});

const medidas = () => [getComputedStyle(testigo).width, getComputedStyle(testigo).height];

describe("las hojas de las pruebas usan el ancho simulado", () => {
  it("en celular vale `max-width: 767px` y no `min-width: 768px`; en una pantalla ancha, al revés", () => {
    expect(medidas()).toEqual(["1px", "2px"]);
    fijarAncho(1366);
    expect(medidas()).toEqual(["2px", "1px"]);
  });

  it("resuelve `rem`, `em`, las combinadas y las alternativas", () => {
    const css = "@media (min-width: 48rem) and (max-width: 1199px) { a {} } @media (max-width: 20em), (min-width: 900px) { b {} }";
    const quedan = (ancho: number) => resolverMedios(css, ancho).replace(/\s/g, "");
    expect([quedan(320), quedan(767), quedan(768), quedan(1200)]).toEqual(["b{}", "", "a{}", "b{}"]);
  });

  it.each(["@media (orientation: portrait) { a {} }", "@media screen and (hover: hover) { a {} }", "@container (min-width: 1px) { a {} }"])(
    "falla con lo que no sabe resolver: %s",
    (css) => {
      expect(() => resolverMedios(css, CELULAR)).toThrow("No sé resolver");
    },
  );

  it("ninguna prueba carga CSS por fuera", () => {
    const src = join(import.meta.dirname, "..");
    const sueltas = readdirSync(src, { recursive: true, encoding: "utf8" })
      .filter((ruta) => /\.test\.tsx?$/.test(ruta))
      .filter((ruta) => {
        const texto = readFileSync(join(src, ruta), "utf8");
        const creadas = texto.match(/createElement\(["'`]style["'`]\)/g)?.length ?? 0;
        return creadas > (texto.match(/escribirHoja\(/g)?.length ?? 0) || texto.includes("<style");
      });
    // Este archivo nombra lo que busca.
    expect(sueltas.filter((ruta) => !ruta.endsWith("estilos.test.ts"))).toEqual([]);
  });
});
