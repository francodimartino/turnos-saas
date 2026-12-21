import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { ESLint } from "eslint";
import { describe, expect, it } from "vitest";

/**
 * Patrones que abren la puerta a XSS (ARCHITECTURE.md §3.8): ningún código del frontend inserta HTML crudo, evalúa texto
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

/** Destinos de navegación armados por código: asignar .href o location, setAttribute, location.assign/replace, open y createElement con objetos. */
const DESTINOS_PROHIBIDOS =
  /\.\s*href\s*=[^=]|\[\s*["'`]href["'`]\s*\]\s*=[^=]|\bhref\s*["'`]?\s*:|setAttribute(NS)?\s*\(|(^|[^\w.])(window\s*\.\s*|document\s*\.\s*|globalThis\s*\.\s*|self\s*\.\s*)?location\s*=[^=]|\[\s*["'`]location["'`]\s*\]|\blocation\s*\.\s*(assign|replace)|(^|[^\w])(window|self|globalThis|parent|top)?\s*\.?\s*open\s*\(|\.\s*open\b|\[\s*["'`]open["'`]\s*\]|\bcreateElement\s*\(\s*["'`](a|area|form)["'`]/i;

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
    for (const e of ["a.href = u;", "a['href'] = u;", "el.setAttribute('href', u);", "el.setAttributeNS(null, 'href', u);", "window.location = u;", "location = u;", "document.location = u;", "window['location'] = u;", "location.assign(u);", "window.open(u);", "open(u);", "self.open(u);", "globalThis.open(u);", "const o = window.open;", "createElement('a', { href: u });", "({ href: u })"]) {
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
  /**
   * Fragmentos de ataque: cada uno tiene que ser marcado por ESLint con una regla de seguridad. Para cubrir una vía nueva
   * se agrega una línea acá; que algo pase sin error es lo que este bloque existe para impedir.
   */
  const casos: [string, string][] = [
    // HTML crudo y código evaluado
    ["dangerouslySetInnerHTML", "export const A = ({ x }: { x: string }) => <div dangerouslySetInnerHTML={{ __html: x }} />;"],
    ["innerHTML", "export function f(el: HTMLElement, x: string) { el.innerHTML = x; }"],
    ["outerHTML", "export function f(el: HTMLElement, x: string) { el.outerHTML = x; }"],
    ["insertAdjacentHTML", "export function f(el: HTMLElement, x: string) { el.insertAdjacentHTML('beforeend', x); }"],
    ["document.write", "export function f(x: string) { document.write(x); }"],
    ["eval", "export function f(x: string) { return eval(x); }"],
    ["new Function", "export function f(x: string) { return new Function(x); }"],
    ["setTimeout con texto", "export function f() { setTimeout('alert(1)', 1); }"],
    ["URL javascript:", "export const u = 'javascript:alert(1)';"],
    // href en JSX
    ["href armado con un dato", "export const A = ({ u }: { u: string }) => <a href={u}>x</a>;"],
    ["href armado con una plantilla que no es mailto", "export const A = ({ u }: { u: string }) => <a href={`${u}/x`}>x</a>;"],
    ["href con una condición", "export const A = ({ u, v }: { u: string; v: string }) => <a href={u ? v : '#'}>x</a>;"],
    ["href dentro de un spread JSX", "export const A = ({ u }: { u: string }) => <a {...{ href: u }}>x</a>;"],
    ["spread de props sobre un a", "export const A = (props: { href: string }) => <a {...props}>x</a>;"],
    ["spread de props sobre un Link", "export const A = (props: { to: string }) => <Link {...props}>x</Link>;"],
    ["action de un formulario con un dato", "export const A = ({ u }: { u: string }) => <form action={u} />;"],
    ["formAction con un dato", "export const A = ({ u }: { u: string }) => <button formAction={u}>x</button>;"],
    // react-router
    ["Link con un dato", "export const A = ({ u }: { u: string }) => <Link to={u}>x</Link>;"],
    ["NavLink con un dato", "export const A = ({ u }: { u: string }) => <NavLink to={u}>x</NavLink>;"],
    ["Navigate con un dato", "export const A = ({ u }: { u: string }) => <Navigate to={u} replace />;"],
    ["Link con una plantilla que empieza con un dato", "export const A = ({ u }: { u: string }) => <Link to={`${u}/x`}>x</Link>;"],
    ["Link con un literal externo", "export const A = () => <Link to=\"https://evil.example\">x</Link>;"],
    ["Link con un literal externo entre llaves", "export const A = () => <Link to={'https://evil.example'}>x</Link>;"],
    ["Link con una condición", "export const A = ({ u }: { u: string }) => <Link to={u ? '/a' : u}>x</Link>;"],
    ["navigate con un dato", "export function f(navigate: (t: string) => void, u: string) { navigate(u); }"],
    ["navigate con una plantilla que empieza con un dato", "export function f(navigate: (t: string) => void, u: string) { navigate(`${u}/x`); }"],
    ["createElement de Link con un dato", "export const f = (u: string) => createElement(Link, { to: u });"],
    // abrir ventanas
    ["open con una variable", "export function f(u: string) { open(u); }"],
    ["self.open", "export function f(u: string) { self.open(u); }"],
    ["globalThis.open", "export function f(u: string) { globalThis.open(u); }"],
    ["window.open", "export function f(u: string) { window.open(u); }"],
    ["window['open']", "export function f(u: string) { window['open'](u); }"],
    ["parent.open", "export function f(u: string) { parent.open(u); }"],
    ["alias de window.open", "export function f(u: string) { const o = window.open; o(u); }"],
    // location
    ["location.assign", "export function f(u: string) { location.assign(u); }"],
    ["location.replace", "export function f(u: string) { location.replace(u); }"],
    ["window.location.assign", "export function f(u: string) { window.location.assign(u); }"],
    ["window.location.replace", "export function f(u: string) { window.location.replace(u); }"],
    ["window['location'].assign", "export function f(u: string) { window['location'].assign(u); }"],
    ["globalThis.location.replace", "export function f(u: string) { globalThis.location.replace(u); }"],
    ["location['assign']", "export function f(u: string) { location['assign'](u); }"],
    ["location = dato", "export function f(u: string) { location = u as unknown as Location; }"],
    ["window.location = dato", "export function f(u: string) { window.location = u as unknown as Location; }"],
    ["window['location'] = dato", "export function f(u: string) { window['location'] = u as unknown as Location; }"],
    ["document.location = dato", "export function f(u: string) { document.location = u as unknown as Location; }"],
    ["top.location = dato", "export function f(u: string) { top!.location = u as unknown as Location; }"],
    ["location.href = dato", "export function f(u: string) { location.href = u; }"],
    ["window.location.href += dato", "export function f(u: string) { window.location.href += u; }"],
    // href por código
    ["asignación a .href de un elemento", "export function f(u: string) { const a = document.createElement('a'); a.href = u; a.click(); }"],
    ["asignación a ['href']", "export function f(u: string) { const a = document.createElement('a'); a['href'] = u; a.click(); }"],
    ["asignación a ['HREF']", "export function f(u: string) { const a = document.createElement('a'); a['HREF'] = u; }"],
    ["setAttribute href", "export function f(el: HTMLElement, u: string) { el.setAttribute('href', u); }"],
    ["setAttribute HREF", "export function f(el: HTMLElement, u: string) { el.setAttribute('HREF', u); }"],
    ["setAttribute con un nombre variable", "export function f(el: HTMLElement, n: string, u: string) { el.setAttribute(n, u); }"],
    ["setAttributeNS href", "export function f(el: Element, u: string) { el.setAttributeNS(null, 'href', u); }"],
    ["createElement con href", "export const f = (u: string) => createElement('a', { href: u });"],
    ["React.createElement con href", "export const f = (u: string) => React.createElement('a', { href: u });"],
    ["objeto con href", "export const f = (u: string) => ({ href: u });"],
    ["objeto con 'href' entre comillas", "export const f = (u: string) => ({ 'href': u });"],
  ];

  /** Lo que el código del producto sí hace: ESLint no puede marcarlo (las reglas de seguridad no dan falsos positivos acá). */
  const permitidos: [string, string][] = [
    ["Link con un literal", "export const A = () => <Link to=\"/privacidad\">x</Link>;"],
    ["Link con una plantilla que empieza con /", "export const A = ({ id }: { id: string }) => <Link to={`/tenants/${id}`}>x</Link>;"],
    ["NavLink de una sección", "export const A = ({ s }: { s: { ruta: string } }) => <NavLink to={s.ruta}>x</NavLink>;"],
    ["Navigate al destino de MFA", "export const A = ({ destinoMfa }: { destinoMfa: string }) => <Navigate to={destinoMfa} replace />;"],
    ["Navigate con destino de MFA o /login", "export const A = ({ destinoMfa }: { destinoMfa?: string }) => <Navigate to={destinoMfa ?? '/login'} replace />;"],
    ["Navigate con rutaDe", "export const A = ({ slug }: { slug: string }) => <Navigate to={rutaDe(slug)} replace />;"],
    ["navigate hacia atrás", "export function f(navigate: (n: number) => void) { navigate(-1); }"],
    ["navigate con un literal interno", "export function f(navigate: (t: string) => void) { navigate('/clientes'); }"],
    ["recargar la página", "export function f() { window.location.reload(); }"],
    ["href literal interno", "export const A = () => <a href=\"/privacidad\">y</a>;"],
    ["mailto con una constante", "const EMAIL = 'a@b.c';\nexport const A = () => <a href={`mailto:${EMAIL}`}>x</a>;"],
    ["leer location", "export const f = () => window.location.pathname;"],
  ];

  const REGLAS_DE_SEGURIDAD = ["no-restricted-syntax", "no-restricted-globals", "no-restricted-properties", "no-eval", "no-implied-eval", "no-new-func", "no-script-url"];

  async function reglasDeSeguridad(codigo: string, archivo = "violacion.tsx") {
    const [resultado] = await eslint.lintText(codigo, { filePath: join(RAIZ, "src", archivo) });
    return (resultado?.messages ?? []).filter((m) => m.severity === 2 && REGLAS_DE_SEGURIDAD.includes(m.ruleId ?? ""));
  }

  for (const [nombre, codigo] of casos) {
    it(`falla con ${nombre}`, async () => {
      expect(await reglasDeSeguridad(codigo), codigo).not.toHaveLength(0);
    }, 60_000);
  }

  for (const [nombre, codigo] of permitidos) {
    it(`no marca ${nombre}`, async () => {
      expect(await reglasDeSeguridad(codigo, "limpio.tsx"), codigo).toEqual([]);
    }, 60_000);
  }

  it("compartido/navegacion.ts es el único archivo que puede navegar: ahí las reglas de destino no aplican y el resto de las reglas sí", async () => {
    const [resultado] = await eslint.lintFiles([join(RAIZ, "src", "compartido", "navegacion.ts")]);
    expect(resultado?.messages.filter((m) => m.severity === 2)).toEqual([]);
    const [mala] = await eslint.lintText("export function f(el: HTMLElement, x: string) { el.innerHTML = x; window.location.assign(x); }", {
      filePath: join(RAIZ, "src", "compartido", "navegacion.ts"),
    });
    expect(mala?.messages.filter((m) => m.ruleId === "no-restricted-syntax")).not.toHaveLength(0);
  }, 60_000);

  it("no marca un mailto: con una constante ni un href literal", async () => {
    const codigo = "const EMAIL = 'a@b.c';\nexport const A = () => <><a href={`mailto:${EMAIL}`}>x</a><a href=\"/privacidad\">y</a></>;";
    const [resultado] = await eslint.lintText(codigo, { filePath: join(RAIZ, "src", "limpio.tsx") });
    expect(resultado?.messages.filter((m) => m.ruleId === "no-restricted-syntax")).toEqual([]);
  }, 60_000);
});
