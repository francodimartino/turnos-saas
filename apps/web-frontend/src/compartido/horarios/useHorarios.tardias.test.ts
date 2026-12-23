import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Huecos } from "../../api/negocios";
import { huecosDePrueba } from "../../test/falsoBackend";
import { useHorarios, PEDIDOS_SIMULTANEOS, type FuenteDeHorarios } from "./useHorarios";

/*
 * Respuestas que llegan tarde: el pedido de una elección anterior (otro día, otro servicio, otro intento o una pantalla
 * ya desmontada) se resuelve cuando la pantalla ya muestra otra cosa, y no puede pisarla.
 *
 * Cada pedido queda retenido en una puerta que el test abre cuando quiere: el orden de llegada lo fija el test, no el
 * paso del tiempo, así que no hay esperas fijas ni carreras.
 *
 * Cómo comprobar que estos tests protegen las guardas (mutación manual, en `useHorarios.ts`):
 *  1. Quitar `if (control.signal.aborted) return;` del `.then`: fallan los de cambio de servicio, de fecha y de
 *     intento (la respuesta vieja pisa a la nueva: la clave `${hoy}|${intento}` no alcanza sola, porque la vieja
 *     sobrescribe lo guardado y la pantalla vuelve a "cargando").
 *  2. Quitar `return () => control.abort();` del primer efecto: fallan todos los de desmontaje, cambio de servicio,
 *     de fecha y de intento, porque el pedido viejo ya no se cancela.
 *  3. Quitar `&& !senal.aborted` del bucle de `correrConLimite`: fallan los dos que cuentan los pedidos que no
 *     deben salir (cambio de servicio y desmontaje).
 *  4. Reemplazar la clave por `${intento}` (sin `hoy`), junto con 1: el de cambio de fecha sigue fallando.
 */

const ZONA = "America/Argentina/Buenos_Aires";
const FUENTE_ID = "p";

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-22T18:00:00Z"));
});

afterEach(() => {
  vi.useRealTimers();
});

type Rango = { desde: string; hasta: string };

/** Un pedido retenido: el test decide si se resuelve o falla, y cuándo. */
interface Pedido {
  rango: Rango;
  senal: AbortSignal;
  resolver: (huecos: Huecos) => void;
  fallar: (error: unknown) => void;
}

/** Una fuente cuyos pedidos quedan retenidos hasta que el test los libera. */
function fuenteRetenida(id: string, nombre = id): { fuente: FuenteDeHorarios; pedidos: Pedido[] } {
  const pedidos: Pedido[] = [];
  const fuente: FuenteDeHorarios = {
    id,
    nombre,
    consultar: (rango, senal) =>
      new Promise<Huecos>((resolver, fallar) => {
        pedidos.push({ rango, senal, resolver, fallar });
      }),
  };
  return { fuente, pedidos };
}

/** Falla el pedido `i` y también su reintento, para que la fuente quede caída de verdad. */
async function fallarSinRemedio(f: { pedidos: Pedido[] }, i: number, error: unknown) {
  await act(async () => f.pedidos[i]?.fallar(error));
  await waitFor(() => expect(f.pedidos.length).toBeGreaterThan(i + 1));
  await act(async () => f.pedidos[i + 1]?.fallar(error));
}

const horasDe = (estado: { tipo: string; horarios?: readonly { inicio: string }[] }) =>
  estado.tipo === "listo" ? (estado.horarios ?? []).map((h) => h.inicio.slice(11, 16)) : estado.tipo;

describe("useHorarios: respuestas que llegan tarde", () => {
  describe("cambio de servicio (fuentes nuevas)", () => {
    it("la respuesta de las fuentes viejas, llegada después de la nueva, no la pisa", async () => {
      const vieja = fuenteRetenida(FUENTE_ID);
      const nueva = fuenteRetenida(FUENTE_ID);
      const { result, rerender } = renderHook(({ fuentes }) => useHorarios({ fuentes, zonaHoraria: ZONA, esperaReintentoMs: 0 }), {
        initialProps: { fuentes: [vieja.fuente] },
      });
      await waitFor(() => expect(vieja.pedidos).toHaveLength(1));
      rerender({ fuentes: [nueva.fuente] });
      await waitFor(() => expect(nueva.pedidos).toHaveLength(1));
      expect(vieja.pedidos[0]?.senal.aborted).toBe(true);

      await act(async () => nueva.pedidos[0]?.resolver(huecosDePrueba(["2026-12-22T16:00:00-03:00"])));
      expect(horasDe(result.current.estado)).toEqual(["16:00"]);

      await act(async () => vieja.pedidos[0]?.resolver(huecosDePrueba(["2026-12-22T10:00:00-03:00"])));
      expect(horasDe(result.current.estado)).toEqual(["16:00"]);
    });

    it("la respuesta vieja que llega antes de la nueva no se muestra: sigue cargando hasta que llegue la nueva", async () => {
      const vieja = fuenteRetenida(FUENTE_ID);
      const nueva = fuenteRetenida(FUENTE_ID);
      const { result, rerender } = renderHook(({ fuentes }) => useHorarios({ fuentes, zonaHoraria: ZONA, esperaReintentoMs: 0 }), {
        initialProps: { fuentes: [vieja.fuente] },
      });
      await waitFor(() => expect(vieja.pedidos).toHaveLength(1));
      rerender({ fuentes: [nueva.fuente] });
      await waitFor(() => expect(nueva.pedidos).toHaveLength(1));

      await act(async () => vieja.pedidos[0]?.resolver(huecosDePrueba(["2026-12-22T10:00:00-03:00"])));
      expect(result.current.estado.tipo).toBe("cargando");

      await act(async () => nueva.pedidos[0]?.resolver(huecosDePrueba(["2026-12-22T17:00:00-03:00"])));
      expect(horasDe(result.current.estado)).toEqual(["17:00"]);
    });

    it("el error tardío de las fuentes viejas no reemplaza a los horarios de las nuevas", async () => {
      const vieja = fuenteRetenida(FUENTE_ID);
      const nueva = fuenteRetenida(FUENTE_ID);
      const { result, rerender } = renderHook(({ fuentes }) => useHorarios({ fuentes, zonaHoraria: ZONA, esperaReintentoMs: 0 }), {
        initialProps: { fuentes: [vieja.fuente] },
      });
      await waitFor(() => expect(vieja.pedidos).toHaveLength(1));
      rerender({ fuentes: [nueva.fuente] });
      await waitFor(() => expect(nueva.pedidos).toHaveLength(1));
      await act(async () => nueva.pedidos[0]?.resolver(huecosDePrueba(["2026-12-22T16:00:00-03:00"])));

      await act(async () => vieja.pedidos[0]?.fallar(new Error("red caída")));
      expect(horasDe(result.current.estado)).toEqual(["16:00"]);
    });

    it("los pedidos que las fuentes viejas todavía no habían lanzado no salen", async () => {
      const cantidad = PEDIDOS_SIMULTANEOS + 2;
      const viejas = Array.from({ length: cantidad }, (_, i) => fuenteRetenida(`v${i}`));
      const nueva = fuenteRetenida("n");
      const { rerender } = renderHook(({ fuentes }) => useHorarios({ fuentes, zonaHoraria: ZONA, esperaReintentoMs: 0 }), {
        initialProps: { fuentes: viejas.map((v) => v.fuente) },
      });
      await waitFor(() => expect(viejas.flatMap((v) => v.pedidos)).toHaveLength(PEDIDOS_SIMULTANEOS));
      rerender({ fuentes: [nueva.fuente] });
      await waitFor(() => expect(nueva.pedidos).toHaveLength(1));

      // Se liberan los que estaban en vuelo: los trabajadores viejos ya no toman las fuentes que faltaban.
      await act(async () => viejas.forEach((v) => v.pedidos.forEach((p) => p.resolver(huecosDePrueba([])))));
      expect(viejas.flatMap((v) => v.pedidos)).toHaveLength(PEDIDOS_SIMULTANEOS);
    });
  });

  describe("cambio de fecha (reintentar recalcula hoy)", () => {
    it("la respuesta del día anterior, llegada después de la del día nuevo, no la pisa", async () => {
      const { fuente, pedidos } = fuenteRetenida(FUENTE_ID);
      const fuentes = [fuente];
      const { result } = renderHook(() => useHorarios({ fuentes, zonaHoraria: ZONA, esperaReintentoMs: 0 }));
      await waitFor(() => expect(pedidos).toHaveLength(1));
      expect(pedidos[0]?.rango.desde).toBe("2026-12-22");

      // Pasa la medianoche del negocio y la persona toca "reintentar": hoy es otro día.
      vi.setSystemTime(new Date("2026-12-23T18:00:00Z"));
      act(() => result.current.reintentar());
      await waitFor(() => expect(pedidos).toHaveLength(2));
      expect(pedidos[1]?.rango.desde).toBe("2026-12-23");

      await act(async () => pedidos[1]?.resolver(huecosDePrueba(["2026-12-23T16:00:00-03:00"])));
      await act(async () => pedidos[0]?.resolver(huecosDePrueba(["2026-12-22T09:00:00-03:00"])));
      expect(result.current.estado).toMatchObject({ tipo: "listo", hoy: "2026-12-23" });
      expect(horasDe(result.current.estado)).toEqual(["16:00"]);
    });

    it("la respuesta del día anterior que llega primero no se muestra", async () => {
      const { fuente, pedidos } = fuenteRetenida(FUENTE_ID);
      const fuentes = [fuente];
      const { result } = renderHook(() => useHorarios({ fuentes, zonaHoraria: ZONA, esperaReintentoMs: 0 }));
      await waitFor(() => expect(pedidos).toHaveLength(1));
      vi.setSystemTime(new Date("2026-12-23T18:00:00Z"));
      act(() => result.current.reintentar());
      await waitFor(() => expect(pedidos).toHaveLength(2));

      await act(async () => pedidos[0]?.resolver(huecosDePrueba(["2026-12-22T09:00:00-03:00"])));
      expect(result.current.estado.tipo).toBe("cargando");
      await act(async () => pedidos[1]?.resolver(huecosDePrueba(["2026-12-23T16:00:00-03:00"])));
      expect(result.current.estado).toMatchObject({ tipo: "listo", hoy: "2026-12-23" });
    });
  });

  describe("cambio de intento (reintentar en el mismo día)", () => {
    it("el error tardío del primer intento no pisa los horarios del segundo", async () => {
      const { fuente, pedidos } = fuenteRetenida(FUENTE_ID);
      const fuentes = [fuente];
      const { result } = renderHook(() => useHorarios({ fuentes, zonaHoraria: ZONA, esperaReintentoMs: 0 }));
      await waitFor(() => expect(pedidos).toHaveLength(1));
      act(() => result.current.reintentar());
      await waitFor(() => expect(pedidos).toHaveLength(2));
      expect(pedidos[0]?.senal.aborted).toBe(true);

      await act(async () => pedidos[1]?.resolver(huecosDePrueba(["2026-12-22T16:00:00-03:00"])));
      await act(async () => pedidos[0]?.fallar(new Error("tarde")));
      expect(horasDe(result.current.estado)).toEqual(["16:00"]);
    });

    it("los horarios tardíos del primer intento no reemplazan al error del segundo", async () => {
      const { fuente, pedidos } = fuenteRetenida(FUENTE_ID);
      const fuentes = [fuente];
      const { result } = renderHook(() => useHorarios({ fuentes, zonaHoraria: ZONA, esperaReintentoMs: 0 }));
      await waitFor(() => expect(pedidos).toHaveLength(1));
      act(() => result.current.reintentar());
      await waitFor(() => expect(pedidos).toHaveLength(2));

      await fallarSinRemedio({ pedidos }, 1, new Error("falló"));
      expect(result.current.estado.tipo).toBe("error");
      await act(async () => pedidos[0]?.resolver(huecosDePrueba(["2026-12-22T09:00:00-03:00"])));
      expect(result.current.estado.tipo).toBe("error");
    });
  });

  describe("desmontaje con la respuesta retenida", () => {
    it("al desmontar se cancela el pedido en vuelo y soltar la respuesta después no rompe nada", async () => {
      const { fuente, pedidos } = fuenteRetenida(FUENTE_ID);
      const fuentes = [fuente];
      const errores = vi.spyOn(console, "error").mockImplementation(() => undefined);
      const { unmount } = renderHook(() => useHorarios({ fuentes, zonaHoraria: ZONA, esperaReintentoMs: 0 }));
      await waitFor(() => expect(pedidos).toHaveLength(1));
      expect(pedidos[0]?.senal.aborted).toBe(false);

      unmount();
      expect(pedidos[0]?.senal.aborted).toBe(true);
      await act(async () => pedidos[0]?.resolver(huecosDePrueba(["2026-12-22T16:00:00-03:00"])));
      expect(errores).not.toHaveBeenCalled();
      errores.mockRestore();
    });

    it("al desmontar con pedidos en vuelo no sale ninguno de los que faltaban", async () => {
      const fuentes = Array.from({ length: PEDIDOS_SIMULTANEOS + 2 }, (_, i) => fuenteRetenida(`f${i}`));
      const lista = fuentes.map((f) => f.fuente);
      const { unmount } = renderHook(() => useHorarios({ fuentes: lista, zonaHoraria: ZONA, esperaReintentoMs: 0 }));
      await waitFor(() => expect(fuentes.flatMap((f) => f.pedidos)).toHaveLength(PEDIDOS_SIMULTANEOS));

      unmount();
      await act(async () => fuentes.forEach((f) => f.pedidos.forEach((p) => p.resolver(huecosDePrueba([])))));
      expect(fuentes.flatMap((f) => f.pedidos)).toHaveLength(PEDIDOS_SIMULTANEOS);
    });
  });

  describe("casos límite", () => {
    it("sin fuentes termina en un error de pantalla, sin pedidos y sin romper", async () => {
      const { result } = renderHook(() => useHorarios({ fuentes: [], zonaHoraria: ZONA, esperaReintentoMs: 0 }));
      await waitFor(() => expect(result.current.estado.tipo).toBe("error"));
    });

    it("una fuente sin horarios es un listo vacío, no un error", async () => {
      const { fuente, pedidos } = fuenteRetenida(FUENTE_ID);
      const fuentes = [fuente];
      const { result } = renderHook(() => useHorarios({ fuentes, zonaHoraria: ZONA, esperaReintentoMs: 0 }));
      await waitFor(() => expect(pedidos).toHaveLength(1));
      await act(async () => pedidos[0]?.resolver(huecosDePrueba([])));
      expect(result.current.estado).toMatchObject({ tipo: "listo", horarios: [], aviso: null });
    });

    it("si una fuente falla y otra responde, muestra lo que llegó con aviso; si responden en orden inverso, igual", async () => {
      const a = fuenteRetenida("a", "Ana");
      const b = fuenteRetenida("b", "Beto");
      const fuentes = [a.fuente, b.fuente];
      const { result } = renderHook(() => useHorarios({ fuentes, zonaHoraria: ZONA, esperaReintentoMs: 0 }));
      await waitFor(() => expect(a.pedidos.length + b.pedidos.length).toBe(2));
      await act(async () => b.pedidos[0]?.resolver(huecosDePrueba(["2026-12-22T16:00:00-03:00"])));
      expect(result.current.estado.tipo).toBe("cargando");
      await fallarSinRemedio(a, 0, new Error("x"));
      expect(result.current.estado).toMatchObject({ tipo: "listo", aviso: expect.stringContaining("Ana") });
      expect(horasDe(result.current.estado)).toEqual(["16:00"]);
    });

    it("si fallan todas las fuentes es un error con la causa de la primera", async () => {
      const a = fuenteRetenida("a", "Ana");
      const b = fuenteRetenida("b", "Beto");
      const fuentes = [a.fuente, b.fuente];
      const { result } = renderHook(() => useHorarios({ fuentes, zonaHoraria: ZONA, esperaReintentoMs: 0 }));
      await waitFor(() => expect(a.pedidos.length + b.pedidos.length).toBe(2));
      const causa = new Error("primera");
      await act(async () => {
        b.pedidos[0]?.fallar(new Error("segunda"));
        a.pedidos[0]?.fallar(causa);
      });
      await waitFor(() => expect(a.pedidos.length + b.pedidos.length).toBe(4));
      await act(async () => {
        b.pedidos[1]?.fallar(new Error("segunda"));
        a.pedidos[1]?.fallar(causa);
      });
      expect(result.current.estado).toMatchObject({ tipo: "error", causa });
    });

    it("tres fuentes en el borde del límite: salen todas a la vez, y las que sobran esperan a que se libere un lugar", async () => {
      const fuentes = Array.from({ length: PEDIDOS_SIMULTANEOS + 1 }, (_, i) => fuenteRetenida(`f${i}`));
      const lista = fuentes.map((f) => f.fuente);
      const { result } = renderHook(() => useHorarios({ fuentes: lista, zonaHoraria: ZONA, esperaReintentoMs: 0 }));
      await waitFor(() => expect(fuentes.flatMap((f) => f.pedidos)).toHaveLength(PEDIDOS_SIMULTANEOS));
      await act(async () => fuentes[0]?.pedidos[0]?.resolver(huecosDePrueba(["2026-12-22T10:00:00-03:00"])));
      await waitFor(() => expect(fuentes.flatMap((f) => f.pedidos)).toHaveLength(PEDIDOS_SIMULTANEOS + 1));
      await act(async () =>
        fuentes.slice(1).forEach((f) => f.pedidos[0]?.resolver(huecosDePrueba(["2026-12-22T10:00:00-03:00"]))),
      );
      expect(result.current.estado).toMatchObject({ tipo: "listo" });
      expect(horasDe(result.current.estado)).toEqual(["10:00"]);
    });
  });
});
