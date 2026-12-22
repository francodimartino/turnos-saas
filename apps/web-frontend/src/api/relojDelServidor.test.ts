import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fechaEnZona } from "../compartido/horarios/fechas";
import { ahoraDelServidor, registrarFechaDelServidor, reiniciarRelojDelServidor } from "./relojDelServidor";

const ZONA = "America/Argentina/Buenos_Aires";
const DIA_MS = 24 * 3600 * 1000;

/** El instante real del servidor en estos tests: 22 de diciembre, 15:00 hs en Buenos Aires. */
const SERVIDOR = new Date("2026-12-22T18:00:00Z");

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
});

afterEach(() => {
  vi.useRealTimers();
  reiniciarRelojDelServidor();
});

/** Pone el reloj del navegador `desfaseMs` por delante (positivo) o por detrás (negativo) del servidor y registra su cabecera. */
function conRelojDesfasado(desfaseMs: number, servidor = SERVIDOR) {
  vi.setSystemTime(new Date(servidor.getTime() + desfaseMs));
  registrarFechaDelServidor(servidor.toUTCString());
}

describe("ahoraDelServidor", () => {
  it("sin cabecera registrada es el reloj del navegador", () => {
    vi.setSystemTime(new Date("2026-12-22T10:00:00Z"));
    expect(ahoraDelServidor().toISOString()).toBe("2026-12-22T10:00:00.000Z");
  });

  it.each([
    ["1 día atrasado", -DIA_MS],
    ["1 día adelantado", DIA_MS],
    ["30 días atrasado", -30 * DIA_MS],
    ["30 días adelantado", 30 * DIA_MS],
  ])("con el reloj del navegador %s, la fecha de hoy del negocio es la del servidor", (_n, desfase) => {
    conRelojDesfasado(desfase);
    expect(fechaEnZona(new Date(), ZONA)).not.toBe("2026-12-22");
    expect(fechaEnZona(ahoraDelServidor(), ZONA)).toBe("2026-12-22");
  });

  it("sigue el paso del tiempo: lo que pasa en el navegador después del pedido corre también para el servidor", () => {
    conRelojDesfasado(-30 * DIA_MS);
    vi.setSystemTime(Date.now() + 60_000);
    expect(ahoraDelServidor().toISOString()).toBe("2026-12-22T18:01:00.000Z");
  });

  it("la fecha es la del negocio y no la de UTC: pasadas las 21:00 en Buenos Aires ya es otro día en UTC", () => {
    conRelojDesfasado(-DIA_MS, new Date("2026-12-22T23:30:00Z"));
    expect(fechaEnZona(ahoraDelServidor(), ZONA)).toBe("2026-12-22");
    expect(ahoraDelServidor().toISOString().slice(0, 10)).toBe("2026-12-22");
    conRelojDesfasado(DIA_MS, new Date("2026-12-23T02:30:00Z"));
    expect(fechaEnZona(ahoraDelServidor(), ZONA)).toBe("2026-12-22");
  });

  it("borde de medianoche del negocio: un segundo antes es el día anterior y a las 00:00 es el siguiente", () => {
    conRelojDesfasado(-30 * DIA_MS, new Date("2026-12-23T02:59:59Z"));
    expect(fechaEnZona(ahoraDelServidor(), ZONA)).toBe("2026-12-22");
    conRelojDesfasado(-30 * DIA_MS, new Date("2026-12-23T03:00:00Z"));
    expect(fechaEnZona(ahoraDelServidor(), ZONA)).toBe("2026-12-23");
  });
});

describe("registrarFechaDelServidor", () => {
  it.each([[null], [""], ["no es una fecha"], ["Thu, 99 Foo 2026 25:61:00 GMT"], ["0"]])(
    "una cabecera Date ausente o inválida (%j) no cambia nada",
    (cabecera) => {
      vi.setSystemTime(new Date("2026-12-22T10:00:00Z"));
      registrarFechaDelServidor(cabecera);
      expect(ahoraDelServidor().toISOString()).toBe("2026-12-22T10:00:00.000Z");
    },
  );

  it("una cabecera inválida posterior no borra la corrección anterior", () => {
    conRelojDesfasado(-30 * DIA_MS);
    registrarFechaDelServidor(null);
    registrarFechaDelServidor("basura");
    expect(fechaEnZona(ahoraDelServidor(), ZONA)).toBe("2026-12-22");
  });

  it("una cabecera nueva reemplaza a la anterior", () => {
    conRelojDesfasado(-DIA_MS);
    registrarFechaDelServidor(new Date(Date.now() + 2 * DIA_MS).toUTCString());
    expect(fechaEnZona(ahoraDelServidor(), ZONA)).toBe("2026-12-23");
  });
});
