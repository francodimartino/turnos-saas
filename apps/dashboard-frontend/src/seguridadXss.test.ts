import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { ESLint } from "eslint";
import { describe, expect, it } from "vitest";

/**
 * Patrones que abren la puerta a XSS (ARCHITECTURE.md §6.1): ningún código del frontend inserta HTML crudo, evalúa texto
 * ni arma un destino de navegación con datos que no pasaron por una validación http/https. Hay dos redes: este recorrido
 * de las fuentes y las reglas de ESLint, comprobadas aquí con código que las viola.
 */

const RAIZ = join(import.meta.dirname, "..");

function archivos(dir: string): string[] {
  return readdirSync(dir).flatMap((nombre) => {
    const ruta = join(dir, nombre);
    return statSync(ruta).isDirectory() ? archivos(ruta) : [ruta];
  });
}

const fuentes = archivos(join(RAIZ, "src")).filter(
  (f) => /\.(ts|tsx)$/.test(f) && !/\.test\.tsx?$/.test(f) && !f.includes(join("src", "test")) && !f.includes("generado"),
);

const PROHIBIDOS: [string, RegExp][] = [
  ["dangerouslySetInnerHTML", /dangerouslySetInnerHTML/],
  ["innerHTML u outerHTML", /\b(innerHTML|outerHTML)\b/],
  ["insertAdjacentHTML", /insertAdjacentHTML/],
  ["document.write", /document\s*\.\s*write(ln)?\s*\(/],
  ["eval", /(^|[^\w.])eval\s*\(/],
  ["new Function", /new\s+Function\s*\(/],
  ["setTimeout o setInterval con texto", /set(Timeout|Interval)\s*\(\s*["'`]/],
  ["URL javascript:", /javascript:/i],
  ["srcdoc", /srcDoc|srcdoc/],
];

/** Destinos de navegación armados por código: asignar .href, setAttribute de href, asignar location, location.assign/replace y window.open. */
const DESTINOS_PROHIBIDOS =
  /\.\s*href\s*=[^=]|setAttribute\s*\(\s*["'`]href["'`]|(^|[^\w.])(window\s*\.\s*|document\s*\.\s*|globalThis\s*\.\s*)?location\s*=[^=]|\blocation\s*\.\s*(assign|replace)|window\s*\.\s*open\s*\(|\bopen\s*\(\s*["'`]http/i;

describe("patrones XSS prohibidos en el código del frontend", () => {
  it("hay fuentes que recorrer (el recorrido no pasa en vacío)", () => {
    expect(fuentes.length).toBeGreaterThan(10);
  });

  for (const [nombre, patron] of PROHIBIDOS) {
    it(`ninguna fuente usa ${nombre}`, () => {
      for (const f of fuentes) {
        expect(readFileSync(f, "utf8"), relative(RAIZ, f)).not.toMatch(patron);
      }
    });
  }

  it("el detector reconoce cada patrón prohibido (si no, el recorrido no protege nada)", () => {
    const ejemplos = [
      "<div dangerouslySetInnerHTML={{ __html: x }} />",
      "el.innerHTML = x;",
      "el.outerHTML = x;",
      "el.insertAdjacentHTML('beforeend', x);",
      "document.write(x);",
      "eval(x);",
      "new Function('return 1');",
      "setTimeout('alert(1)', 1);",
      "const u = 'javascript:alert(1)';",
      "<iframe srcDoc={x} />",
    ];
    for (const ejemplo of ejemplos) {
      expect(
        PROHIBIDOS.some(([, patron]) => patron.test(ejemplo)),
        ejemplo,
      ).toBe(true);
    }
    expect(PROHIBIDOS.some(([, p]) => p.test("const evaluar = 1; medieval(2); setTimeout(() => 1, 5);"))).toBe(false);
  });

  it("el detector de destinos reconoce asignaciones de navegación", () => {
    for (const e of ["a.href = u;", "el.setAttribute('href', u);", "window.location = u;", "location = u;", "document.location = u;", "location.assign(u);", "window.open(u);"]) {
      expect(DESTINOS_PROHIBIDOS.test(e), e).toBe(true);
    }
    expect(DESTINOS_PROHIBIDOS.test("const hrefs = 1; window.location.reload(); if (a.href === b) {}")).toBe(false);
  });

  it("un href armado con una expresión solo puede ser un mailto: con una constante del propio sitio", () => {
    for (const f of fuentes) {
      const texto = readFileSync(f, "utf8");
      for (const [, expresion] of texto.matchAll(/\bhref=\{([^}]*(?:\}[^}]*)?)\}/g)) {
        expect(expresion, `${relative(RAIZ, f)}: ${expresion}`).toMatch(/^`mailto:\$\{[A-Z_]+\}`$/);
      }
    }
  });

  it("los destinos de navegación no se asignan con datos: ni .href =, ni setAttribute de href, ni location = fuera de compartido/navegacion.ts", () => {
    const navegacion = join("src", "compartido", "navegacion.ts");
    for (const f of fuentes) {
      const texto = readFileSync(f, "utf8");
      if (f.endsWith(navegacion)) continue;
      expect(texto, relative(RAIZ, f)).not.toMatch(DESTINOS_PROHIBIDOS);
    }
  });

  it("irAUrlExterna valida https dentro de la propia función, así ninguna llamada puede saltearlo", () => {
    const texto = readFileSync(join(RAIZ, "src", "compartido", "navegacion.ts"), "utf8");
    expect(texto).toMatch(/export function irAUrlExterna\([^)]*\)[^{]*\{[^}]*esUrlHttps\(url\)[^}]*throw[^}]*window\.location\.assign\(url\)/);
    expect(texto).toMatch(/new URL\(url\)\.protocol === "https:"/);
  });
});

describe("las reglas de ESLint frenan los patrones XSS", () => {
  const eslint = new ESLint({ cwd: RAIZ });
  const casos: [string, string][] = [
    ["dangerouslySetInnerHTML", "export const A = ({ x }: { x: string }) => <div dangerouslySetInnerHTML={{ __html: x }} />;"],
    ["innerHTML", "export function f(el: HTMLElement, x: string) { el.innerHTML = x; }"],
    ["outerHTML", "export function f(el: HTMLElement, x: string) { el.outerHTML = x; }"],
    ["insertAdjacentHTML", "export function f(el: HTMLElement, x: string) { el.insertAdjacentHTML('beforeend', x); }"],
    ["document.write", "export function f(x: string) { document.write(x); }"],
    ["eval", "export function f(x: string) { return eval(x); }"],
    ["new Function", "export function f(x: string) { return new Function(x); }"],
    ["setTimeout con texto", "export function f() { setTimeout('alert(1)', 1); }"],
    ["URL javascript:", "export const u = 'javascript:alert(1)';"],
    ["asignación a .href de un elemento", "export function f(u: string) { const a = document.createElement('a'); a.href = u; a.click(); }"],
    ["setAttribute href", "export function f(el: HTMLElement, u: string) { el.setAttribute('href', u); }"],
    ["window.location = dato", "export function f(u: string) { window.location = u as unknown as Location; }"],
    ["location = dato", "export function f(u: string) { location = u as unknown as Location; }"],
    ["document.location = dato", "export function f(u: string) { document.location = u as unknown as Location; }"],
    ["href armado con un dato", "export const A = ({ u }: { u: string }) => <a href={u}>x</a>;"],
    ["href armado con una plantilla que no es mailto", "export const A = ({ u }: { u: string }) => <a href={`${u}/x`}>x</a>;"],
  ];

  for (const [nombre, codigo] of casos) {
    it(`falla con ${nombre}`, async () => {
      const [resultado] = await eslint.lintText(codigo, { filePath: join(RAIZ, "src", "violacion.tsx") });
      const reglas = (resultado?.messages ?? []).filter((m) => m.severity === 2 && m.ruleId !== null);
      expect(reglas, JSON.stringify(resultado?.messages)).not.toHaveLength(0);
    }, 60_000);
  }

  it("no marca un mailto: con una constante ni un href literal", async () => {
    const codigo = "const EMAIL = 'a@b.c';\nexport const A = () => <><a href={`mailto:${EMAIL}`}>x</a><a href=\"/privacidad\">y</a></>;";
    const [resultado] = await eslint.lintText(codigo, { filePath: join(RAIZ, "src", "limpio.tsx") });
    expect(resultado?.messages.filter((m) => m.ruleId === "no-restricted-syntax")).toEqual([]);
  }, 60_000);
});
