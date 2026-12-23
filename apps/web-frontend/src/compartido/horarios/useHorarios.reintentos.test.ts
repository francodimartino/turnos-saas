import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ErrorApi, ErrorRed } from "../../api/cliente";
import { huecosNegocioDePrueba } from "../../test/falsoBackend";
import { useHorarios, type FuenteDeHorarios, type HuecosDeFuente } from "./useHorarios";

/*
 * Una fuente que falla se vuelve a pedir una vez; si sigue fallando, el aviso dice cuál y qué días quedaron sin pedir, y
 * esos días se piden de nuevo en el siguiente `verMas`. Hoy en el negocio: martes 22 de diciembre de 2026.
 */

const ZONA = "America/Argentina/Buenos_Aires";

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-22T18:00:00Z"));
});

afterEach(() => {
  vi.useRealTimers();
});

interface Pedido {
  rango: { desde: string; hasta: string };
  senal: AbortSignal;
  resolver: (huecos: HuecosDeFuente) => void;
  fallar: (error: unknown) => void;
}

function fuenteRetenida(id: string, nombre = id): { fuente: FuenteDeHorarios; pedidos: Pedido[] } {
  const pedidos: Pedido[] = [];
  const fuente: FuenteDeHorarios = {
    id,
    nombre,
    consultar: (rango, senal) =>
      new Promise<HuecosDeFuente>((resolver, fallar) => {
        pedidos.push({ rango, senal, resolver, fallar });
      }),
  };
  return { fuente, pedidos };
}

type Fuente = ReturnType<typeof fuenteRetenida>;

function montar(...fuentes: Fuente[]) {
  const lista = fuentes.map((f) => f.fuente);
  return renderHook(() => useHorarios({ fuentes: lista, zonaHoraria: ZONA, esperaReintentoMs: 0 }));
}

const caida = () => new ErrorRed("sin_conexion");
const total = (f: Fuente) => f.pedidos.length;

/** Falla el pedido `i` de la fuente y espera a que salga su reintento. */
async function fallarYEsperarReintento(f: Fuente, i: number, error: unknown = caida()) {
  await act(async () => f.pedidos[i]?.fallar(error));
  await waitFor(() => expect(total(f)).toBe(i + 2));
}

const listo = (r: ReturnType<typeof montar>) => {
  const e = r.result.current.estado;
  if (e.tipo !== "listo") throw new Error(`estado ${e.tipo}`);
  return e;
};

describe("useHorarios: reintento de la fuente que falla", () => {
  it("si el reintento responde, no hay aviso y se muestran los horarios de esa fuente", async () => {
    const a = fuenteRetenida("a", "Ana");
    const b = fuenteRetenida("b", "Beto");
    const r = montar(a, b);
    await waitFor(() => expect(total(a) + total(b)).toBe(2));
    await act(async () => b.pedidos[0]?.resolver(huecosNegocioDePrueba(["2026-12-23T10:00:00-03:00"])));
    await fallarYEsperarReintento(a, 0);
    expect(a.pedidos[1]?.rango).toEqual(a.pedidos[0]?.rango);
    await act(async () => a.pedidos[1]?.resolver(huecosNegocioDePrueba(["2026-12-23T11:00:00-03:00"])));
    expect(listo(r).aviso).toBeNull();
    expect(listo(r).horarios).toHaveLength(2);
  });

  it("falla parcial: el aviso trae el nombre y los días sin pedir, y los demás horarios se muestran", async () => {
    const a = fuenteRetenida("a", "Ana");
    const b = fuenteRetenida("b", "Beto");
    const r = montar(a, b);
    await waitFor(() => expect(total(a) + total(b)).toBe(2));
    await act(async () => b.pedidos[0]?.resolver(huecosNegocioDePrueba(["2026-12-23T10:00:00-03:00"])));
    await fallarYEsperarReintento(a, 0);
    await act(async () => a.pedidos[1]?.fallar(caida()));
    const e = listo(r);
    expect(e.horarios).toHaveLength(1);
    expect(e.aviso).toContain("Ana (del 22 de dic al 21 de ene)");
    expect(e.aviso).not.toContain("Beto");
    expect(e.masFechas?.hayMas).toBe(true);
  });

  it("falla total: es un error tras el reintento de cada fuente", async () => {
    const a = fuenteRetenida("a", "Ana");
    const r = montar(a);
    await waitFor(() => expect(total(a)).toBe(1));
    await fallarYEsperarReintento(a, 0);
    await act(async () => a.pedidos[1]?.fallar(caida()));
    expect(r.result.current.estado).toMatchObject({ tipo: "error" });
  });

  it("un error 4xx del backend no se reintenta", async () => {
    const a = fuenteRetenida("a", "Ana");
    const r = montar(a);
    await waitFor(() => expect(total(a)).toBe(1));
    await act(async () => a.pedidos[0]?.fallar(new ErrorApi(404, "no_encontrado", "no")));
    expect(r.result.current.estado.tipo).toBe("error");
    expect(total(a)).toBe(1);
  });

  it("un 503 sí se reintenta", async () => {
    const a = fuenteRetenida("a", "Ana");
    montar(a);
    await waitFor(() => expect(total(a)).toBe(1));
    await fallarYEsperarReintento(a, 0, new ErrorApi(503, "servicio_ocupado", "ocupado"));
  });

  it("al desmontar durante la espera no sale el reintento", async () => {
    const a = fuenteRetenida("a", "Ana");
    const lista = [a.fuente];
    const r = renderHook(() => useHorarios({ fuentes: lista, zonaHoraria: ZONA, esperaReintentoMs: 50 }));
    await waitFor(() => expect(total(a)).toBe(1));
    await act(async () => a.pedidos[0]?.fallar(caida()));
    r.unmount();
    await new Promise((resolver) => setTimeout(resolver, 120));
    expect(total(a)).toBe(1);
  });

  it("al desmontar con el reintento en vuelo se cancela su señal", async () => {
    const a = fuenteRetenida("a", "Ana");
    const r = montar(a);
    await waitFor(() => expect(total(a)).toBe(1));
    await fallarYEsperarReintento(a, 0);
    r.unmount();
    expect(a.pedidos[1]?.senal.aborted).toBe(true);
  });
});

describe("useHorarios: días sin pedir", () => {
  const sinLimite = (inicios: string[]) => huecosNegocioDePrueba(inicios);

  async function conAnaCaidaEnLaPrimera() {
    const a = fuenteRetenida("a", "Ana");
    const b = fuenteRetenida("b", "Beto");
    const r = montar(a, b);
    await waitFor(() => expect(total(a) + total(b)).toBe(2));
    await act(async () => b.pedidos[0]?.resolver(sinLimite(["2026-12-23T10:00:00-03:00"])));
    await fallarYEsperarReintento(a, 0);
    await act(async () => a.pedidos[1]?.fallar(caida()));
    return { a, b, r };
  }

  it("verMas vuelve a pedir los días caídos junto con la ventana siguiente; el aviso se va cuando llegan", async () => {
    const { a, b, r } = await conAnaCaidaEnLaPrimera();
    act(() => r.result.current.verMas());
    await waitFor(() => expect(total(a)).toBe(4));
    await waitFor(() => expect(total(b)).toBe(2));
    // Ana: los días de antes (no marcados como consultados) y también la ventana nueva.
    expect(a.pedidos[2]?.rango).toEqual({ desde: "2026-12-22", hasta: "2027-01-21" });
    expect(a.pedidos[3]?.rango).toEqual({ desde: "2027-01-22", hasta: "2027-02-21" });
    await act(async () => {
      a.pedidos[2]?.resolver(sinLimite(["2026-12-24T09:00:00-03:00"]));
      a.pedidos[3]?.resolver(sinLimite([]));
      b.pedidos[1]?.resolver(sinLimite([]));
    });
    expect(listo(r).aviso).toBeNull();
    expect(listo(r).horarios).toHaveLength(2);
    expect(listo(r).dias).toBe(62);
  });

  it("si la fuente sigue caída el aviso no desaparece y los días se piden otra vez", async () => {
    const { a, b, r } = await conAnaCaidaEnLaPrimera();
    act(() => r.result.current.verMas());
    await waitFor(() => expect(total(a)).toBe(4));
    await act(async () => b.pedidos[1]?.resolver(sinLimite([])));
    // Ana falla en los días de antes y en la ventana nueva; cada uno tiene su reintento.
    await act(async () => {
      a.pedidos[2]?.fallar(caida());
      a.pedidos[3]?.fallar(caida());
    });
    await waitFor(() => expect(total(a)).toBe(6));
    await act(async () => {
      a.pedidos[4]?.fallar(caida());
      a.pedidos[5]?.fallar(caida());
    });
    const e = listo(r);
    expect(e.aviso).toContain("Ana (del 22 de dic al 21 de ene y del 22 de ene al 21 de feb)");
    expect(e.masFechas).toMatchObject({ hayMas: true, cargando: false });
  });

  it("al llegar al límite con días sin pedir, el botón sigue y solo se piden esos días", async () => {
    const a = fuenteRetenida("a", "Ana");
    const b = fuenteRetenida("b", "Beto");
    const r = montar(a, b);
    await waitFor(() => expect(total(a) + total(b)).toBe(2));
    const alLimite = huecosNegocioDePrueba([], { limiteAlcanzado: true, ultimaFecha: "2027-01-10" });
    await act(async () => b.pedidos[0]?.resolver(alLimite));
    await fallarYEsperarReintento(a, 0);
    await act(async () => a.pedidos[1]?.fallar(caida()));
    expect(listo(r).masFechas).toMatchObject({ hayMas: true, ultimaFecha: "2027-01-10" });

    act(() => r.result.current.verMas());
    await waitFor(() => expect(total(a)).toBe(3));
    expect(a.pedidos[2]?.rango).toEqual({ desde: "2026-12-22", hasta: "2027-01-21" });
    expect(total(b)).toBe(1);
    await act(async () => a.pedidos[2]?.resolver(alLimite));
    expect(listo(r).aviso).toBeNull();
    expect(listo(r).masFechas).toMatchObject({ hayMas: false, ultimaFecha: "2027-01-10" });
  });

  it("si todo lo pedido en verMas falla, no se avanza y los días se piden de nuevo", async () => {
    const a = fuenteRetenida("a", "Ana");
    const r = montar(a);
    await waitFor(() => expect(total(a)).toBe(1));
    await act(async () => a.pedidos[0]?.resolver(sinLimite([])));
    act(() => r.result.current.verMas());
    await waitFor(() => expect(total(a)).toBe(2));
    await fallarYEsperarReintento(a, 1);
    await act(async () => a.pedidos[2]?.fallar(caida()));
    expect(listo(r).dias).toBe(31);
    expect(listo(r).masFechas?.error).toMatch(/conexión/);
    expect(listo(r).aviso).toBeNull();
    act(() => r.result.current.verMas());
    await waitFor(() => expect(total(a)).toBe(4));
    expect(a.pedidos[3]?.rango).toEqual(a.pedidos[1]?.rango);
  });

  it("con dos fuentes iguales de nombre o duplicados, cada una conserva sus días pendientes", async () => {
    const a = fuenteRetenida("a", "Ana");
    const b = fuenteRetenida("b", "Ana");
    const r = montar(a, b);
    await waitFor(() => expect(total(a) + total(b)).toBe(2));
    await act(async () => {
      a.pedidos[0]?.fallar(caida());
      b.pedidos[0]?.fallar(caida());
    });
    await waitFor(() => expect(total(a) + total(b)).toBe(4));
    await act(async () => {
      a.pedidos[1]?.fallar(caida());
      b.pedidos[1]?.resolver(sinLimite(["2026-12-23T10:00:00-03:00"]));
    });
    const e = listo(r);
    expect(e.aviso?.match(/Ana/g)).toHaveLength(1);
    expect(e.horarios).toHaveLength(1);
  });
});
