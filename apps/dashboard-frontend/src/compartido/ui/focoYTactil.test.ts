import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { calculado, escribirHoja, pixelesDeRaiz } from "../../test/estilos";

// Recorre todas las hojas y componentes de la app: el foco es de tinta (amarillo sobre violeta, por `--ui-foco`) y
// lo que se toca mide al menos 44 px.
const SRC = join(import.meta.dirname, "../..");
const archivos = readdirSync(SRC, { recursive: true, encoding: "utf8" }).map((ruta) => relative(SRC, join(SRC, ruta)).replaceAll("\\", "/"));
const leer = (ruta: string) => readFileSync(join(SRC, ruta), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const hojas = archivos.filter((a) => a.endsWith(".css"));
const componentes = archivos.filter((a) => a.endsWith(".tsx") && !a.endsWith(".test.tsx") && !a.startsWith("test/") && !a.startsWith("compartido/ui/"));

/** Contenedores que reciben el foco por código (no son controles): no dibujan contorno. */
const SIN_CONTORNO = ["main:focus", ".marco-contenido:focus", ".flujo-reserva:focus-within h2:focus", '.hoja-espera h3[tabindex="-1"]:focus'];

describe("foco", () => {
  it("ningún contorno de foco pisa el de la base", () => {
    const ajenos = hojas.flatMap((ruta) =>
      [...leer(ruta).matchAll(/([^{}]+)\{([^{}]*)\}/g)].flatMap(([, selector, cuerpo]) =>
        [...cuerpo!.matchAll(/(?<![-\w])outline(?:-color)?:\s*([^;}]+)/g)]
          .map((m) => m[1]!.trim())
          .filter((valor) => (/^(none|0)$/.test(valor) ? !SIN_CONTORNO.includes(selector!.trim()) : !/var\(--ui-foco\)$/.test(valor)))
          .map((valor) => `${ruta}: ${selector!.trim()} { ${valor} }`),
      ),
    );
    expect(ajenos).toEqual([]);
  });
});

/** Clases que le dan alto táctil a un enlace suelto. */
const DE_ENLACE = ["ui-enlace-suelto", "ui-boton", "boton", "saltar", "marca", "marco-marca", "marco-enlace", "ui-pestana"];
/** Enlaces dentro de una frase: miden lo que la línea de texto. */
const EN_UNA_FRASE = ["paginas/Privacidad.tsx: mailto:", "paginas/negocio/reserva/FormularioDeDatos.tsx: /privacidad", "paginas/misDatos/DatosPropios.tsx: /privacidad"];
/** Etiquetas que envuelven una casilla o un radio y son el área que se toca. */
const DE_CASILLA = ["ui-casilla", "casilla", "opcion", "dia", "hora"];

const conClase = (etiqueta: string, clases: string[]) =>
  (/className=(?:"([^"]*)"|\{`([^`]*)`\})/.exec(etiqueta)?.slice(1).join(" ") ?? "").split(/[\s$]+/).some((c) => clases.includes(c));

describe("área táctil", () => {
  it("los enlaces sueltos tienen una clase con alto táctil", () => {
    const chicos = componentes.flatMap((ruta) =>
      [...leer(ruta).matchAll(/<(?:Link|NavLink|a)\s(?:=>|[^>])*>/g)]
        .map((m) => m[0])
        .filter((etiqueta) => !conClase(etiqueta, DE_ENLACE))
        .filter((etiqueta) => !EN_UNA_FRASE.some((e) => e.startsWith(`${ruta}: `) && etiqueta.includes(e.slice(ruta.length + 2))))
        .map((etiqueta) => `${ruta}: ${etiqueta}`),
    );
    expect(chicos).toEqual([]);
  });

  it("las casillas y los radios van dentro de una etiqueta con alto táctil", () => {
    const sueltas = componentes.flatMap((ruta) => {
      const texto = leer(ruta);
      return [...texto.matchAll(/type="(?:checkbox|radio)"/g)]
        .filter((m) => {
          const antes = texto.slice(0, m.index);
          const abre = antes.lastIndexOf("<label");
          if (abre < 0 || abre < antes.lastIndexOf("</label>")) return true;
          return !conClase(antes.slice(abre, antes.indexOf(">", abre) + 1), DE_CASILLA);
        })
        .map((m) => `${ruta}: línea ${texto.slice(0, m.index).split("\n").length}`);
    });
    expect(sueltas).toEqual([]);
  });

  const hoja = document.createElement("style");
  beforeAll(() => {
    escribirHoja(hoja, ["compartido/ui/componentes.css", ...hojas.filter((h) => h !== "compartido/ui/componentes.css")].map(leer).join("\n"));
    document.head.append(hoja);
  });
  afterAll(() => hoja.remove());

  it.each(["ui-enlace-suelto", "ui-casilla"])("`.%s` mide 44 px de alto y de ancho", (clase) => {
    const elemento = document.body.appendChild(document.createElement("label"));
    elemento.className = clase;
    // `--ui-alto` son 2.75rem: en px depende de la raíz que declare cada app.
    const alto = `${2.75 * pixelesDeRaiz()}px`;
    expect(calculado(elemento, "min-height")).toBe(alto);
    expect(calculado(elemento, "min-width")).toBe(alto);
    elemento.remove();
  });

  it("`.casilla` mide al menos 44 px de alto", () => {
    const reglas = hojas.flatMap((h) => [...leer(h).matchAll(/([^{}]+)\{([^{}]*)\}/g)]);
    const conAlto = reglas.filter(([, s, cuerpo]) => /(^|,)\s*\.casilla\s*$/.test(s!.trim()) && /min-height:\s*(var\(--ui-alto\)|2\.75rem)/.test(cuerpo!));
    expect(conAlto).not.toEqual([]);
  });
});
