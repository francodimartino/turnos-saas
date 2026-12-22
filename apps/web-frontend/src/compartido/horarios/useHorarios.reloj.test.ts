import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ErrorApi } from "../../api/cliente";
import { registrarFechaDelServidor } from "../../api/relojDelServidor";
import type { Huecos } from "../../api/negocios";
import { huecosDePrueba } from "../../test/falsoBackend";
import { useHorarios, type FuenteDeHorarios } from "./useHorarios";

const ZONA = "America/Argentina/Buenos_Aires";
const DIA_MS = 24 * 3600 * 1000;
/** El instante real del servidor: 22 de diciembre, 15:00 hs en Buenos Aires. */
const SERVIDOR = new Date("2026-12-22T18:00:00Z");

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
});

afterEach(() => {
  vi.useRealTimers();
});

type Rango = { desde: string; hasta: string };
type Consulta = (rango: Rango) => Promise<Huecos>;

const fueraDeRango = () => new ErrorApi(400, "fecha_fuera_de_rango", "fuera de rango");

describe("useHorarios con el reloj del navegador desfasado", () => {
  it.each([
    ["1 día atrasado", -DIA_MS],
    ["1 día adelantado", DIA_MS],
    ["30 días atrasado", -30 * DIA_MS],
    ["30 días adelantado", 30 * DIA_MS],
  ])("con el reloj %s y la hora del servidor ya conocida, pide el rango de hoy del negocio", async (_n, desfase) => {
    vi.setSystemTime(new Date(SERVIDOR.getTime() + desfase));
    registrarFechaDelServidor(SERVIDOR.toUTCString());
    const consultar = vi.fn<Consulta>(async () => huecosDePrueba(["2026-12-22T16:00:00-03:00"]));
    const fuentes: FuenteDeHorarios[] = [{ id: "p", nombre: "Ana", consultar }];
    const { result } = renderHook(() => useHorarios({ fuentes, zonaHoraria: ZONA }));
    await waitFor(() => expect(result.current.estado.tipo).toBe("listo"));
    expect(consultar).toHaveBeenCalledTimes(1);
    expect(consultar.mock.calls[0]?.[0]).toEqual({ desde: "2026-12-22", hasta: "2027-01-21" });
  });

  it.each([
    ["1 día atrasado", -DIA_MS],
    ["30 días adelantado", 30 * DIA_MS],
    ["30 días atrasado", -30 * DIA_MS],
    ["1 día adelantado", DIA_MS],
  ])("con el reloj %s, el primer pedido rechazado enseña la hora del servidor y se reintenta solo con el rango correcto", async (_n, desfase) => {
    vi.setSystemTime(new Date(SERVIDOR.getTime() + desfase));
    const rangos: string[] = [];
    const consultar = vi.fn(async (rango: Rango) => {
      rangos.push(rango.desde);
      // El servidor acepta solo desde hoy: contesta con su fecha en la cabecera Date, como cualquier respuesta.
      registrarFechaDelServidor(SERVIDOR.toUTCString());
      if (rango.desde !== "2026-12-22") throw fueraDeRango();
      return huecosDePrueba(["2026-12-22T16:00:00-03:00"]);
    });
    const fuentes: FuenteDeHorarios[] = [{ id: "p", nombre: "Ana", consultar }];
    const { result } = renderHook(() => useHorarios({ fuentes, zonaHoraria: ZONA }));
    await waitFor(() => expect(result.current.estado.tipo).toBe("listo"));
    expect(rangos).toHaveLength(2);
    expect(rangos[1]).toBe("2026-12-22");
    expect(result.current.estado).toMatchObject({ tipo: "listo", hoy: "2026-12-22" });
  });

  it("si fecha_fuera_de_rango persiste con el reloj ya corregido, muestra el error con reintento y no reintenta en bucle", async () => {
    vi.setSystemTime(SERVIDOR);
    registrarFechaDelServidor(SERVIDOR.toUTCString());
    const consultar = vi.fn<Consulta>(async () => {
      throw fueraDeRango();
    });
    const fuentes: FuenteDeHorarios[] = [{ id: "p", nombre: "Ana", consultar }];
    const { result } = renderHook(() => useHorarios({ fuentes, zonaHoraria: ZONA }));
    await waitFor(() => expect(result.current.estado.tipo).toBe("error"));
    expect(result.current.estado).toMatchObject({ mensaje: expect.stringContaining("Reintentá") });
    expect(consultar).toHaveBeenCalledTimes(1);
  });

  it("sin cabecera Date legible, fecha_fuera_de_rango termina en un error con reintento y no en un bucle", async () => {
    vi.setSystemTime(new Date(SERVIDOR.getTime() - 30 * DIA_MS));
    const consultar = vi.fn<Consulta>(async () => {
      registrarFechaDelServidor(null);
      registrarFechaDelServidor("no es una fecha");
      throw fueraDeRango();
    });
    const fuentes: FuenteDeHorarios[] = [{ id: "p", nombre: "Ana", consultar }];
    const { result } = renderHook(() => useHorarios({ fuentes, zonaHoraria: ZONA }));
    await waitFor(() => expect(result.current.estado.tipo).toBe("error"));
    expect(consultar).toHaveBeenCalledTimes(1);
  });

  it("reintentar recalcula el rango con la hora del servidor", async () => {
    vi.setSystemTime(new Date(SERVIDOR.getTime() - 30 * DIA_MS));
    const consultar = vi.fn<Consulta>(async () => huecosDePrueba(["2026-12-22T16:00:00-03:00"]));
    const fuentes: FuenteDeHorarios[] = [{ id: "p", nombre: "Ana", consultar }];
    const { result } = renderHook(() => useHorarios({ fuentes, zonaHoraria: ZONA }));
    await waitFor(() => expect(result.current.estado.tipo).toBe("listo"));
    expect(consultar.mock.calls[0]?.[0]?.desde).toBe("2026-11-22");
    registrarFechaDelServidor(SERVIDOR.toUTCString());
    result.current.reintentar();
    await waitFor(() => expect(consultar).toHaveBeenCalledTimes(2));
    expect(consultar.mock.calls[1]?.[0]?.desde).toBe("2026-12-22");
  });
});
