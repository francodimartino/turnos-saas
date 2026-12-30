import { describe, expect, it } from "vitest";
import { cadaCuanto, datoDeFila, diaDeTurno, fechaCorta, turnoCorto } from "./fechas";

const HOY = new Date("2026-12-30T12:00:00-03:00");
const NADA = { proximo_turno: null, ultima_visita: null, para_recuperar: false };

describe("fechas de Clientes", () => {
  it("escribe el día en la hora del local", () => {
    // Las 01:00 UTC del 31 todavía son las 22:00 del 30 en Buenos Aires.
    expect(turnoCorto("2026-12-31T01:00:00Z", HOY)).toBe("Mié 30 · 22:00");
    expect(diaDeTurno("2026-12-31T17:00:00-03:00", HOY)).toBe("jue 31");
    expect(diaDeTurno("2027-01-07T17:00:00-03:00", HOY)).toBe("jue 7 ene 2027");
    expect(fechaCorta("2026-12-09", HOY)).toBe("9 dic");
    expect(fechaCorta("2025-03-02", HOY)).toBe("2 mar 2025");
  });

  it.each([
    ["el próximo turno gana", { ...NADA, proximo_turno: "2026-12-31T10:00:00-03:00", ultima_visita: "2026-10-01", para_recuperar: true }, "viene el jue 31"],
    ["para recuperar", { ...NADA, ultima_visita: "2026-11-04", para_recuperar: true }, "no vuelve hace 8 semanas"],
    ["una semana", { ...NADA, ultima_visita: "2026-12-22", para_recuperar: true }, "no vuelve hace 1 semana"],
    ["menos de una semana", { ...NADA, ultima_visita: "2026-12-28", para_recuperar: true }, "vino el 28 dic"],
    ["vino", { ...NADA, ultima_visita: "2026-12-09" }, "vino el 9 dic"],
    ["sin visitas", NADA, "todavía no vino"],
  ])("dato de la fila: %s", (_caso, visitas, texto) => {
    expect(datoDeFila(visitas, HOY)).toBe(texto);
  });

  it("cada cuánto viene", () => {
    expect([cadaCuanto(1), cadaCuanto(10), cadaCuanto(21)]).toEqual(["1 día", "10 días", "3 sem."]);
  });
});
