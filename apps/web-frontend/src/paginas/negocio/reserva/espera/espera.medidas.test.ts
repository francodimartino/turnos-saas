import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// Medidas de la imagen 22 en píxeles. La raíz de la web es de 17 px, así que los `rem` se resuelven con ella.
const SRC = join(import.meta.dirname, "../../../..");
const leer = (ruta: string) => readFileSync(join(SRC, ruta), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const RAIZ = Number(/font-size:\s*([\d.]+)rem/.exec(leer("estilos.css"))![1]) * 16;
const tokens = leer("compartido/ui/tokens.css");

/** El valor en píxeles de una propiedad en la regla de ese selector (sigue `var(--…)` y convierte los `rem`). */
function px(hoja: string, selector: string, propiedad: string): number {
  const regla = [...leer(hoja).matchAll(/([^{}]+)\{([^{}]*)\}/g)].find(([, s]) => s!.split(",").some((x) => x.trim() === selector));
  let valor = new RegExp(`(?<![-\\w])${propiedad}:\\s*([^;]+)`).exec(regla![2]!)![1]!.trim();
  const variable = /^var\((--[\w-]+)\)$/.exec(valor);
  if (variable !== null) valor = new RegExp(`${variable[1]}:\\s*([^;]+)`).exec(tokens)![1]!.trim();
  return valor.endsWith("rem") ? parseFloat(valor) * RAIZ : parseFloat(valor);
}

const ESPERA = "paginas/negocio/reserva/espera/espera.css";

describe("medidas de la lista de espera", () => {
  it("la raíz es de 17 px", () => expect(RAIZ).toBe(17));

  it.each([
    [".espera-franja", "min-height", 44],
    [".espera-franja", "min-width", 44],
    [".pagina-reserva .espera .campo:not(.campo-casilla) input:not(.campo-codigo)", "min-height", 48],
    [".pagina-reserva .espera .reserva-principal", "min-height", 48],
    [".pagina-reserva .espera .reserva-principal", "font-size", 16],
    [".cliente-hoja.hoja-espera .cliente-hoja-titulo", "font-size", 22],
    [".pagina-reserva .espera .campo label", "font-size", 14],
    [".espera", "font-size", 16],
  ])("%s %s: %i px", (selector, propiedad, medida) => expect(px(ESPERA, selector, propiedad)).toBe(medida));

  it.each([
    ["paginas/negocio/reserva/reserva.css", ".reserva-enlace", "min-height"],
    ["paginas/negocio/reserva/reserva.css", ".reserva-enlace", "min-width"],
    ["compartido/acceso/formularios.css", ".campo-casilla .casilla", "min-height"],
    ["paginas/negocio/reserva/talon/hoja.css", ".cliente-hoja-cerrar", "min-height"],
  ])("en %s, %s %s llega a 44 px", (hoja, selector, propiedad) => expect(px(hoja, selector, propiedad)).toBeGreaterThanOrEqual(44));
});

describe("carga de la lista de espera", () => {
  it("los bloques se ven recién a los 300 ms", () => {
    const css = leer(ESPERA);
    expect(css).toMatch(/\.espera-cargando\s*\{[^}]*animation:\s*espera-aparecer 0s linear 0\.3s backwards/);
    expect(css).toMatch(/@keyframes espera-aparecer\s*\{\s*from\s*\{\s*opacity:\s*0/);
  });

  it("tienen la forma de lo que llega", () => {
    expect(px(ESPERA, ".espera-bloque-franjas", "height")).toBe(44);
    expect(px(ESPERA, ".espera-bloque-campo", "height")).toBe(48);
    expect(px(ESPERA, ".espera-bloque-fila", "height")).toBe(64);
  });

  it("son de color línea", () => {
    expect(leer(ESPERA)).toMatch(/\.espera-cargando \.esqueleto\s*\{[^}]*background:\s*var\(--ui-linea\)/);
  });
});
