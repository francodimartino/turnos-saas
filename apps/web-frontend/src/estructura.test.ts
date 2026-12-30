import { existsSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/** Los frontends comparten nombres de carpeta: `compartido/` (lo usado por 2+ páginas) y `paginas/` (una por pantalla). */

const SRC = import.meta.dirname;

describe("estructura de carpetas de src", () => {
  it("usa compartido/ y paginas/", () => {
    expect(existsSync(join(SRC, "compartido"))).toBe(true);
    expect(existsSync(join(SRC, "paginas"))).toBe(true);
  });

  it("el selector de horarios, el acceso por código, los datos del negocio y el corte del talón, usados por dos pantallas, viven en compartido/ y no se copian", () => {
    for (const ruta of [
      ["compartido", "horarios", "SelectorDeHorarios.tsx"],
      ["compartido", "horarios", "useHorarios.ts"],
      ["compartido", "acceso", "useAccesoPorCodigo.ts"],
      ["compartido", "acceso", "PasoCodigo.tsx"],
      ["compartido", "acceso", "AccesoConCodigo.tsx"],
      ["compartido", "acceso", "WidgetTurnstile.tsx"],
      ["compartido", "negocio", "ConsultaDeNegocio.tsx"],
      ["compartido", "negocio", "EncabezadoNegocio.tsx"],
      ["compartido", "talon", "Troquel.tsx"],
    ]) {
      expect(existsSync(join(SRC, ...ruta)), ruta.join("/")).toBe(true);
    }
    expect(existsSync(join(SRC, "paginas", "negocio", "horarios"))).toBe(false);
    expect(existsSync(join(SRC, "paginas", "negocio", "reserva", "WidgetTurnstile.tsx"))).toBe(false);
    expect(existsSync(join(SRC, "paginas", "negocio", "reserva", "PasoCodigo.tsx"))).toBe(false);
    expect(existsSync(join(SRC, "paginas", "misTurnos", "AccesoMisTurnos.tsx"))).toBe(false);
  });

  it("no usa shared/ ni features/ en lugar de compartido/ y paginas/", () => {
    expect(existsSync(join(SRC, "shared"))).toBe(false);
    expect(existsSync(join(SRC, "features"))).toBe(false);
  });
});
