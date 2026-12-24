import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ErrorRed } from "../../api/cliente";
import { huecosDePrueba, huecosNegocioDePrueba } from "../../test/falsoBackend";
import { useHorarios, type FuenteDeHorarios, type HuecosDeFuente } from "./useHorarios";

/*
 * "Ver más fechas": cada `verMas` pide los 31 días siguientes a lo ya cargado, hasta el límite de anticipación que
 * informa el backend. Los pedidos quedan retenidos en una puerta que abre el test (sin esperas fijas).
 * Hoy en el negocio: martes 22 de diciembre de 2026; el último día reservable en estas pruebas es el 22 de marzo.
 */

const ZONA = "America/Argentina/Buenos_Aires";
const ULTIMA = "2027-03-22";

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

function fuenteRetenida(id: string): { fuente: FuenteDeHorarios; pedidos: Pedido[] } {
  const pedidos: Pedido[] = [];
  const fuente: FuenteDeHorarios = {
    id,
    nombre: id,
    consultar: (rango, senal) =>
      new Promise<HuecosDeFuente>((resolver, fallar) => {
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

const masDe = (estado: ReturnType<typeof useHorarios>["estado"]) => (estado.tipo === "listo" ? estado.masFechas : undefined);
const horasDe = (estado: ReturnType<typeof useHorarios>["estado"]) =>
  estado.tipo === "listo" ? estado.horarios.map((h) => h.inicio.slice(0, 16)) : [];

async function cargarPrimera(fuenteYPedidos: ReturnType<typeof fuenteRetenida>, respuesta: HuecosDeFuente) {
  const montado = renderHook(({ fuentes }) => useHorarios({ fuentes, zonaHoraria: ZONA, esperaReintentoMs: 0 }), {
    initialProps: { fuentes: [fuenteYPedidos.fuente] },
  });
  await waitFor(() => expect(fuenteYPedidos.pedidos).toHaveLength(1));
  await act(async () => fuenteYPedidos.pedidos[0]?.resolver(respuesta));
  return montado;
}

describe("useHorarios: ver más fechas", () => {
  it("pide los 31 días siguientes, los agrega a la lista y extiende los días mostrados", async () => {
    const f = fuenteRetenida("p");
    const { result } = await cargarPrimera(f, huecosNegocioDePrueba(["2026-12-23T10:00:00-03:00"]));
    expect(f.pedidos[0]?.rango).toEqual({ desde: "2026-12-22", hasta: "2027-01-21" });
    expect(masDe(result.current.estado)).toMatchObject({ hayMas: true, cargando: false, error: null, ultimaFecha: null });

    act(() => result.current.verMas());
    await waitFor(() => expect(f.pedidos).toHaveLength(2));
    expect(f.pedidos[1]?.rango).toEqual({ desde: "2027-01-22", hasta: "2027-02-21" });
    expect(masDe(result.current.estado)?.cargando).toBe(true);

    await act(async () => f.pedidos[1]?.resolver(huecosNegocioDePrueba(["2027-01-25T09:00:00-03:00"])));
    expect(horasDe(result.current.estado)).toEqual(["2026-12-23T10:00", "2027-01-25T09:00"]);
    const estado = result.current.estado;
    expect(estado.tipo === "listo" && estado.dias).toBe(62);
    expect(masDe(estado)).toMatchObject({ hayMas: true, cargando: false });
  });

  it("varias páginas hasta el límite: el último pedido recorta los días y deja de ofrecer más", async () => {
    const f = fuenteRetenida("p");
    const { result } = await cargarPrimera(f, huecosNegocioDePrueba([]));
    act(() => result.current.verMas());
    await waitFor(() => expect(f.pedidos).toHaveLength(2));
    await act(async () => f.pedidos[1]?.resolver(huecosNegocioDePrueba([])));
    act(() => result.current.verMas());
    await waitFor(() => expect(f.pedidos).toHaveLength(3));
    expect(f.pedidos[2]?.rango).toEqual({ desde: "2027-02-22", hasta: "2027-03-24" });
    await act(async () => f.pedidos[2]?.resolver(huecosNegocioDePrueba(["2027-03-22T10:00:00-03:00"], { limiteAlcanzado: true, ultimaFecha: ULTIMA })));

    const estado = result.current.estado;
    // Del 22 de diciembre al 22 de marzo inclusive: 91 días.
    expect(estado.tipo === "listo" && estado.dias).toBe(91);
    expect(masDe(estado)).toMatchObject({ hayMas: false, ultimaFecha: ULTIMA });
    expect(horasDe(estado)).toEqual(["2027-03-22T10:00"]);

    act(() => result.current.verMas());
    expect(f.pedidos).toHaveLength(3);
  });

  it("una pagina que ya llega al límite (o una fuente sin límite informado) no ofrece más fechas", async () => {
    const llega = fuenteRetenida("p");
    const a = await cargarPrimera(llega, huecosNegocioDePrueba([], { limiteAlcanzado: true, ultimaFecha: ULTIMA }));
    expect(masDe(a.result.current.estado)).toMatchObject({ hayMas: false, ultimaFecha: ULTIMA });
    act(() => a.result.current.verMas());
    expect(llega.pedidos).toHaveLength(1);

    const sinLimite = fuenteRetenida("q");
    const b = await cargarPrimera(sinLimite, huecosDePrueba(["2026-12-23T10:00:00-03:00"]));
    expect(masDe(b.result.current.estado)).toMatchObject({ hayMas: false, ultimaFecha: null });
    act(() => b.result.current.verMas());
    expect(sinLimite.pedidos).toHaveLength(1);
  });

  it("un error de red conserva lo ya cargado, avisa, y se puede volver a intentar", async () => {
    const f = fuenteRetenida("p");
    const { result } = await cargarPrimera(f, huecosNegocioDePrueba(["2026-12-23T10:00:00-03:00"]));
    act(() => result.current.verMas());
    await waitFor(() => expect(f.pedidos).toHaveLength(2));
    await fallarSinRemedio(f, 1, new ErrorRed("sin_conexion"));

    expect(result.current.estado.tipo).toBe("listo");
    expect(horasDe(result.current.estado)).toEqual(["2026-12-23T10:00"]);
    expect(masDe(result.current.estado)).toMatchObject({ hayMas: true, cargando: false });
    expect(masDe(result.current.estado)?.error).toMatch(/conexión/);

    act(() => result.current.verMas());
    await waitFor(() => expect(f.pedidos).toHaveLength(4));
    // Se vuelve a pedir la misma ventana, no una más adelante.
    expect(f.pedidos[3]?.rango).toEqual(f.pedidos[1]?.rango);
    expect(masDe(result.current.estado)?.error).toBeNull();
    await act(async () => f.pedidos[3]?.resolver(huecosNegocioDePrueba(["2027-01-25T09:00:00-03:00"])));
    expect(horasDe(result.current.estado)).toHaveLength(2);
  });

  it("el doble clic no repite el pedido mientras el primero está en vuelo", async () => {
    const f = fuenteRetenida("p");
    const { result } = await cargarPrimera(f, huecosNegocioDePrueba([]));
    act(() => {
      result.current.verMas();
      result.current.verMas();
    });
    act(() => result.current.verMas());
    await waitFor(() => expect(f.pedidos).toHaveLength(2));
    expect(f.pedidos).toHaveLength(2);
    await act(async () => f.pedidos[1]?.resolver(huecosNegocioDePrueba([])));
    // Ya terminó: ahora sí se puede pedir la siguiente.
    act(() => result.current.verMas());
    await waitFor(() => expect(f.pedidos).toHaveLength(3));
    expect(f.pedidos[2]?.rango.desde).toBe("2027-02-22");
  });

  it("un horario repetido entre páginas se muestra una sola vez", async () => {
    const f = fuenteRetenida("p");
    const { result } = await cargarPrimera(f, huecosNegocioDePrueba(["2027-01-21T10:00:00-03:00"]));
    act(() => result.current.verMas());
    await waitFor(() => expect(f.pedidos).toHaveLength(2));
    await act(async () => f.pedidos[1]?.resolver(huecosNegocioDePrueba(["2027-01-21T10:00:00-03:00", "2027-01-22T10:00:00-03:00"])));
    expect(horasDe(result.current.estado)).toEqual(["2027-01-21T10:00", "2027-01-22T10:00"]);
  });

  it("si una de varias fuentes falla en la página nueva se conservan las demás y se avisa", async () => {
    const a = fuenteRetenida("a");
    const b = fuenteRetenida("b");
    const montado = renderHook(({ fuentes }) => useHorarios({ fuentes, zonaHoraria: ZONA, esperaReintentoMs: 0 }), { initialProps: { fuentes: [a.fuente, b.fuente] } });
    await waitFor(() => expect(a.pedidos.length + b.pedidos.length).toBe(2));
    await act(async () => {
      a.pedidos[0]?.resolver(huecosNegocioDePrueba(["2026-12-23T10:00:00-03:00"]));
      b.pedidos[0]?.resolver(huecosNegocioDePrueba([]));
    });
    act(() => montado.result.current.verMas());
    await waitFor(() => expect(a.pedidos.length + b.pedidos.length).toBe(4));
    await act(async () => {
      a.pedidos[1]?.resolver(huecosNegocioDePrueba(["2027-01-25T09:00:00-03:00"]));
    });
    await fallarSinRemedio(b, 1, new ErrorRed("sin_conexion"));
    const estado = montado.result.current.estado;
    expect(horasDe(estado)).toHaveLength(2);
    expect(estado.tipo === "listo" && estado.aviso).toMatch(/horarios de b \(del 22 de ene al 21 de feb\)/);
  });

  it("la respuesta tardía de más fechas se descarta si cambió el servicio", async () => {
    const vieja = fuenteRetenida("v");
    const nueva = fuenteRetenida("n");
    const { result, rerender } = renderHook(({ fuentes }) => useHorarios({ fuentes, zonaHoraria: ZONA, esperaReintentoMs: 0 }), { initialProps: { fuentes: [vieja.fuente] } });
    await waitFor(() => expect(vieja.pedidos).toHaveLength(1));
    await act(async () => vieja.pedidos[0]?.resolver(huecosNegocioDePrueba(["2026-12-23T10:00:00-03:00"])));
    act(() => result.current.verMas());
    await waitFor(() => expect(vieja.pedidos).toHaveLength(2));

    rerender({ fuentes: [nueva.fuente] });
    await waitFor(() => expect(nueva.pedidos).toHaveLength(1));
    expect(vieja.pedidos[1]?.senal.aborted).toBe(true);
    await act(async () => nueva.pedidos[0]?.resolver(huecosNegocioDePrueba(["2026-12-24T16:00:00-03:00"])));

    await act(async () => vieja.pedidos[1]?.resolver(huecosNegocioDePrueba(["2027-01-25T09:00:00-03:00"])));
    expect(horasDe(result.current.estado)).toEqual(["2026-12-24T16:00"]);
    expect(masDe(result.current.estado)).toMatchObject({ cargando: false, error: null });

    // Y el error tardío de la fuente vieja tampoco ensucia a la nueva.
    await act(async () => vieja.pedidos[1]?.fallar(new ErrorRed("sin_conexion")));
    expect(masDe(result.current.estado)?.error).toBeNull();
    // El pedido de más fechas de la fuente nueva sale normalmente (no quedó trabado el de la vieja).
    act(() => result.current.verMas());
    await waitFor(() => expect(nueva.pedidos).toHaveLength(2));
  });

  it("al reintentar la consulta inicial se cancela el pedido de más fechas en vuelo", async () => {
    const f = fuenteRetenida("p");
    const { result } = await cargarPrimera(f, huecosNegocioDePrueba(["2026-12-23T10:00:00-03:00"]));
    act(() => result.current.verMas());
    await waitFor(() => expect(f.pedidos).toHaveLength(2));
    act(() => result.current.reintentar());
    await waitFor(() => expect(f.pedidos).toHaveLength(3));
    expect(f.pedidos[1]?.senal.aborted).toBe(true);
    await act(async () => f.pedidos[1]?.resolver(huecosNegocioDePrueba(["2027-01-25T09:00:00-03:00"])));
    expect(result.current.estado.tipo).toBe("cargando");
  });

  it("un cierre del hook con un pedido en vuelo no deja nada pendiente", async () => {
    const f = fuenteRetenida("p");
    const { result, unmount } = await cargarPrimera(f, huecosNegocioDePrueba([]));
    act(() => result.current.verMas());
    await waitFor(() => expect(f.pedidos).toHaveLength(2));
    unmount();
    expect(f.pedidos[1]?.senal.aborted).toBe(true);
  });
});
