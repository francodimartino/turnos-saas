import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { verHuecos } from "../../api/negocios";
import { errorDePrueba, huecosDePrueba, instalarBackend } from "../../test/falsoBackend";
import { useHorarios, type FuenteDeHorarios } from "./useHorarios";

const ZONA = "America/Argentina/Buenos_Aires";
const RUTA = "GET /negocios/sol/huecos";
/** El instante real del servidor: 22 de diciembre, 15:00 hs en Buenos Aires. */
const FECHA_DEL_SERVIDOR = "Tue, 22 Dec 2026 18:00:00 GMT";

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
});

afterEach(() => {
  vi.useRealTimers();
});

// Las dos puntas juntas: el cliente real lee la cabecera `Date` de la respuesta (el backend la expone con
// `Access-Control-Expose-Headers: Date`, fijado en el test del web-backend) y la pantalla la usa para reintentar.
describe("fecha_fuera_de_rango con el reloj del navegador atrasado 30 días", () => {
  const fuentes: FuenteDeHorarios[] = [
    { id: "p", nombre: "Ana", consultar: (rango, senal) => verHuecos("sol", { servicioId: "s", profesionalId: "p", ...rango }, senal) },
  ];

  it("si la respuesta trae Date, el reintento usa la fecha del servidor y deja de fallar", async () => {
    vi.setSystemTime(new Date("2026-11-22T18:00:00Z"));
    const backend = instalarBackend({
      [RUTA]: (url) => {
        const desde = new URL(url).searchParams.get("desde");
        if (desde !== "2026-12-22") return { ...errorDePrueba(400, "fecha_fuera_de_rango"), headers: { Date: FECHA_DEL_SERVIDOR } };
        return { cuerpo: huecosDePrueba(["2026-12-22T16:00:00-03:00"]), headers: { Date: FECHA_DEL_SERVIDOR } };
      },
    });
    const { result } = renderHook(() => useHorarios({ fuentes, zonaHoraria: ZONA }));
    await waitFor(() => expect(result.current.estado.tipo).toBe("listo"));
    const desdes = backend.llamadas.map((l) => new URL(l.url).searchParams.get("desde"));
    expect(desdes).toEqual(["2026-11-22", "2026-12-22"]);
  });

  it("si la respuesta no trae Date legible (el navegador no la ve), el error se muestra con reintento y no se repite en bucle", async () => {
    vi.setSystemTime(new Date("2026-11-22T18:00:00Z"));
    const backend = instalarBackend({ [RUTA]: [errorDePrueba(400, "fecha_fuera_de_rango")] });
    const { result } = renderHook(() => useHorarios({ fuentes, zonaHoraria: ZONA }));
    await waitFor(() => expect(result.current.estado.tipo).toBe("error"));
    expect(backend.cuantas(RUTA)).toBe(1);
  });
});
