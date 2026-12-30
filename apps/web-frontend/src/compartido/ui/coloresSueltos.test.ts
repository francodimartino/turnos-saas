import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

// Los colores y las fuentes se definen en `tokens.css` (y en `tema.ts`, que deriva los de cada negocio).
const SRC = join(import.meta.dirname, "../..");
const PERMITIDOS = ["compartido/ui/tokens.css", "compartido/ui/tema.ts"];

const archivos = readdirSync(SRC, { recursive: true, encoding: "utf8" })
  .map((ruta) => relative(SRC, join(SRC, ruta)).replaceAll("\\", "/"))
  .filter((ruta) => /\.(css|ts|tsx)$/.test(ruta) && !/\.test\.tsx?$/.test(ruta) && !ruta.startsWith("test/") && !ruta.includes("generado/"))
  .filter((ruta) => !PERMITIDOS.includes(ruta));

const sinComentarios = (texto: string) => texto.replace(/\/\*[\s\S]*?\*\//g, "");

const EN_CSS = [
  /#[0-9a-fA-F]{3,8}\b/,
  /\b(rgba?|hsla?|oklch)\(/,
  /:\s*[^;{]*(?<![-\w])(white|black|red|green|blue|gray|grey|yellow|orange|purple)(?![-\w])/,
  /font-family:(?!\s*(var\(|inherit))/,
  /(linear|radial|conic)-gradient\(/,
];
// En el código, un color es un texto que es solo el color (una frase que cita un ejemplo no cuenta).
const EN_CODIGO = [/["'`]#[0-9a-fA-F]{3,8}["'`]/, /["'`](rgba?|hsla?)\(/, /fontFamily/];

describe("colores y fuentes", () => {
  it("revisa hojas de estilo y componentes", () => {
    expect(archivos.some((a) => a.endsWith(".css"))).toBe(true);
    expect(archivos.some((a) => a.endsWith(".tsx"))).toBe(true);
  });

  it("no hay ninguno escrito fuera de los tokens", () => {
    const sueltos = archivos.flatMap((ruta) => {
      const patrones = ruta.endsWith(".css") ? EN_CSS : EN_CODIGO;
      return sinComentarios(readFileSync(join(SRC, ruta), "utf8"))
        .split("\n")
        .filter((linea) => patrones.some((p) => p.test(linea)))
        .map((linea) => `${ruta}: ${linea.trim()}`);
    });
    expect(sueltos).toEqual([]);
  });
});
