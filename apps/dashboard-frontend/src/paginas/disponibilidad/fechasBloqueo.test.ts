import { afterEach, describe, expect, it, vi } from "vitest";
import { cuandoDelBloqueo } from "./fechasBloqueo";

const HOY = new Date("2026-12-30T15:00:00Z");
const local = (valor: string) => `${valor}:00-03:00`;
const cuando = (desde: string, hasta: string) => cuandoDelBloqueo(local(desde), local(hasta), HOY);

afterEach(() => vi.unstubAllEnvs());

describe.each(["Europe/Madrid", "Asia/Tokyo", "America/Anchorage"])("fechas de un bloqueo (equipo en %s)", (zona) => {
  it("se leen en la zona del negocio", () => {
    vi.stubEnv("TZ", zona);
    expect(Intl.DateTimeFormat().resolvedOptions().timeZone).toBe(zona);
    expect(cuando("2027-01-01T00:00", "2027-01-02T00:00")).toBe("Vie 1 de enero");
    expect(cuando("2027-01-11T00:00", "2027-01-25T00:00")).toBe("11 al 24 de enero");
    expect(cuando("2027-01-28T00:00", "2027-02-04T00:00")).toBe("28 de enero al 3 de febrero");
    expect(cuando("2027-01-01T10:00", "2027-01-01T11:30")).toBe("Vie 1 de enero, 10:00 a 11:30");
    expect(cuando("2027-01-01T10:00", "2027-01-02T11:00")).toBe("1 de enero 10:00 al 2 de enero 11:00");
    expect(cuando("2027-12-31T00:00", "2028-01-01T00:00")).toBe("Vie 31 de diciembre de 2027");
  });
});
