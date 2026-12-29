import { describe, expect, it } from "vitest";
import type { Turno } from "../../api/turnos";
import { columnas, minutosDelDia, turnoPorDefecto, ubicar, ventana } from "./disposicion";

const DIA = "2026-10-08";

/** `desde` y `hasta` en hora de Buenos Aires (UTC-3). */
function turno(id: string, desde: string, hasta: string, extra: Partial<Turno> = {}): Turno {
  return {
    id,
    professional_id: "p-1",
    professional_name: "Ana",
    status: "confirmed",
    start_at: `${DIA}T${desde}:00-03:00`,
    end_at: `${DIA}T${hasta}:00-03:00`,
    ...extra,
  } as Turno;
}

const lugar = (turnos: Turno[]) => ubicar(turnos, DIA).map((u) => [u.turno.id, u.carril, u.carriles]);

describe("minutosDelDia", () => {
  it("usa la hora de Buenos Aires", () => {
    expect(minutosDelDia("2026-10-08T13:30:00+00:00", DIA)).toBe(10 * 60 + 30);
  });

  it("recorta lo que cae fuera del día", () => {
    expect(minutosDelDia("2026-10-07T23:00:00-03:00", DIA)).toBe(0);
    expect(minutosDelDia("2026-10-09T01:00:00-03:00", DIA)).toBe(24 * 60);
  });
});

describe("ventana", () => {
  it("abre y cierra en horas en punto", () => {
    expect(ventana([turno("a", "09:30", "10:00"), turno("b", "16:30", "17:10")], DIA)).toEqual({ desde: 540, hasta: 1080 });
  });

  it("un turno muy corto ocupa el alto mínimo, sin pasarse de la medianoche", () => {
    expect(ventana([turno("a", "09:45", "09:50")], DIA)).toEqual({ desde: 540, hasta: 660 });
    expect(ventana([turno("b", "23:50", "23:55")], DIA)).toEqual({ desde: 1380, hasta: 1440 });
  });
});

describe("ubicar", () => {
  it("turnos seguidos usan todo el ancho", () => {
    expect(lugar([turno("b", "10:30", "11:00"), turno("a", "10:00", "10:30")])).toEqual([
      ["a", 0, 1],
      ["b", 0, 1],
    ]);
  });

  it("los superpuestos van lado a lado y reutilizan el carril que se libera", () => {
    const turnos = [turno("a", "10:00", "11:30"), turno("b", "10:00", "10:30"), turno("c", "10:30", "11:00"), turno("d", "12:00", "12:30")];
    expect(lugar(turnos)).toEqual([
      ["b", 0, 2],
      ["a", 1, 2],
      ["c", 0, 2],
      ["d", 0, 1],
    ]);
  });

  it("dos turnos cortos que se pisan al dibujarlos con el alto mínimo no quedan encimados", () => {
    expect(lugar([turno("a", "10:00", "10:10"), turno("b", "10:15", "10:25")])).toEqual([
      ["a", 0, 2],
      ["b", 1, 2],
    ]);
  });
});

describe("columnas", () => {
  it("una por profesional, por nombre, incluso sin turnos o fuera de la lista", () => {
    const turnos = [turno("a", "10:00", "10:30", { professional_id: "p-3", professional_name: "Zoe" })];
    const resultado = columnas(turnos, [{ id: "p-2", name: "Beto" }, { id: "p-1", name: "Ana" }]);
    expect(resultado.map((c) => [c.nombre, c.turnos.length])).toEqual([
      ["Ana", 0],
      ["Beto", 0],
      ["Zoe", 1],
    ]);
  });
});

describe("turnoPorDefecto", () => {
  const ahora = Date.parse(`${DIA}T11:15:00-03:00`);
  const hecho = turno("hecho", "09:00", "10:00", { status: "completed" });
  const anulado = turno("anulado", "11:00", "12:00", { status: "cancelled" });
  const enCurso = turno("curso", "11:00", "11:30");
  const despues = turno("despues", "12:00", "12:30");

  it("elige el que está en curso o el próximo, salteando cancelados", () => {
    expect(turnoPorDefecto([despues, anulado, enCurso, hecho], ahora)).toBe("curso");
    expect(turnoPorDefecto([despues, anulado, hecho], ahora)).toBe("despues");
  });

  it("si ya pasó todo, el primero no cancelado; sin turnos, ninguno", () => {
    expect(turnoPorDefecto([anulado, hecho], ahora)).toBe("hecho");
    expect(turnoPorDefecto([anulado], ahora)).toBe("anulado");
    expect(turnoPorDefecto([], ahora)).toBeNull();
  });
});
