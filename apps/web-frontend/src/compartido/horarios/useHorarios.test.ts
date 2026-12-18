import { waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { huecosDePrueba } from "../../test/falsoBackend";
import { correrConLimite, unirHorarios } from "./useHorarios";

describe("correrConLimite", () => {
  it("nunca tiene más tareas en vuelo que el límite y respeta el orden de los resultados", async () => {
    let enVuelo = 0;
    let maximo = 0;
    // Las tareas esperan una puerta que el test abre cuando ya hay tres en vuelo: no depende de cuánto tarda cada una.
    let abrirPuerta: () => void = () => {};
    const puerta = new Promise<void>((r) => (abrirPuerta = r));
    const tareas = Array.from({ length: 8 }, (_, i) => async () => {
      enVuelo++;
      maximo = Math.max(maximo, enVuelo);
      await puerta;
      enVuelo--;
      return i;
    });
    const corriendo = correrConLimite(tareas, 3, new AbortController().signal);
    await waitFor(() => expect(enVuelo).toBe(3));
    abrirPuerta();
    const resultados = await corriendo;
    expect(maximo).toBe(3);
    expect(resultados).toEqual(Array.from({ length: 8 }, (_, i) => ({ ok: true, valor: i })));
  });

  it("una tarea que falla no frena a las demás", async () => {
    const falla = new Error("x");
    const resultados = await correrConLimite([async () => 1, async () => Promise.reject(falla), async () => 3], 2, new AbortController().signal);
    expect(resultados).toEqual([{ ok: true, valor: 1 }, { ok: false, error: falla }, { ok: true, valor: 3 }]);
  });

  it("cancelada, no arranca las que faltan (solo las que ya habían arrancado)", async () => {
    const control = new AbortController();
    let arrancadas = 0;
    const tareas = Array.from({ length: 6 }, () => async () => {
      arrancadas++;
      control.abort();
      return 0;
    });
    await correrConLimite(tareas, 2, control.signal);
    expect(arrancadas).toBeLessThan(3);
    expect(arrancadas).toBeGreaterThan(0);
  });
});

describe("unirHorarios", () => {
  const A = "pro-a";
  const B = "pro-b";

  it("junta los horarios de varios profesionales, ordenados, anotando quién tiene cada uno", () => {
    const unidos = unirHorarios([
      { profesionalId: A, huecos: huecosDePrueba(["2026-12-18T11:00:00-03:00", "2026-12-18T10:00:00-03:00"]) },
      { profesionalId: B, huecos: huecosDePrueba(["2026-12-18T10:00:00-03:00", "2026-12-18T09:30:00-03:00"]) },
    ]);
    expect(unidos.map((h) => [h.inicio.slice(11, 16), [...h.profesionales]])).toEqual([
      ["09:30", [B]],
      ["10:00", [A, B]],
      ["11:00", [A]],
    ]);
  });

  it("el mismo instante escrito con otro desfase es un solo horario", () => {
    const unidos = unirHorarios([
      { profesionalId: A, huecos: huecosDePrueba(["2026-12-18T10:00:00-03:00"]) },
      { profesionalId: B, huecos: huecosDePrueba(["2026-12-18T13:00:00Z"]) },
    ]);
    expect(unidos).toHaveLength(1);
    expect(unidos[0]?.profesionales).toEqual([A, B]);
  });

  it("no repite al profesional si el backend manda el mismo horario dos veces, y descarta fechas inválidas", () => {
    const huecos = huecosDePrueba(["2026-12-18T10:00:00-03:00", "2026-12-18T10:00:00-03:00"]);
    huecos.huecos.push({ inicio: "mañana", fin: "pasado" });
    const unidos = unirHorarios([{ profesionalId: A, huecos }]);
    expect(unidos).toHaveLength(1);
    expect(unidos[0]?.profesionales).toEqual([A]);
  });

  it("sin horarios devuelve una lista vacía", () => {
    expect(unirHorarios([{ profesionalId: A, huecos: huecosDePrueba([]) }])).toEqual([]);
    expect(unirHorarios([])).toEqual([]);
  });
});
