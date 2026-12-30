import { describe, expect, it } from "vitest";
import { adoptar, conDiaEncendido, hayPendientes, horaLegible, pendientes, rebasar, type Franja } from "./franjas";

const f = (id: string | null, dia: number, desde: string, hasta: string, clave = id ?? `n-${desde}`): Franja => ({
  clave,
  id,
  dia,
  desde,
  hasta,
});
const MANANA = f("r-1", 1, "09:00", "13:00");
const TARDE = f("r-2", 1, "14:00", "18:00");

describe("franjas de la semana", () => {
  it("separa altas, cambios y bajas", () => {
    const borrador = [{ ...MANANA, hasta: "12:00" }, f(null, 3, "10:00", "11:00")];
    const p = pendientes(borrador, [MANANA, TARDE]);
    expect(p.altas).toHaveLength(1);
    expect(p.cambios.map((x) => x.id)).toEqual(["r-1"]);
    expect(p.bajas.map((x) => x.id)).toEqual(["r-2"]);
  });

  it("quitar una franja y volver a ponerla igual no es un cambio", () => {
    const borrador = adoptar([TARDE, f(null, 1, "09:00", "13:00")], [MANANA, TARDE]);
    expect(hayPendientes(pendientes(borrador, [MANANA, TARDE]))).toBe(false);
  });

  it("una franja repetida sí se crea", () => {
    const borrador = adoptar([MANANA, f(null, 1, "09:00", "13:00")], [MANANA]);
    expect(pendientes(borrador, [MANANA]).altas).toHaveLength(1);
  });

  it("prender un día devuelve lo guardado y, sin nada guardado, pone de 9 a 18", () => {
    expect(conDiaEncendido([], [MANANA, TARDE], 1, "n-1").map((x) => x.id)).toEqual(["r-1", "r-2"]);
    expect(conDiaEncendido([], [MANANA], 2, "n-1")).toEqual([{ clave: "n-1", id: null, dia: 2, desde: "09:00", hasta: "18:00" }]);
  });

  it("tras un guardado a medias no repite lo que entró ni borra lo que agregó otra persona", () => {
    const escrito = [MANANA, f(null, 2, "10:00", "11:00"), f(null, 3, "10:00", "11:00")];
    const ahora = [MANANA, f("r-7", 2, "10:00", "11:00"), f("r-8", 5, "08:00", "09:00")];
    const borrador = rebasar(escrito, [MANANA], ahora);
    expect(pendientes(borrador, ahora)).toEqual({ altas: [escrito[2]], cambios: [], bajas: [] });
    expect(borrador.map((x) => x.id)).toEqual(["r-1", "r-7", null, "r-8"]);
  });

  it("la hora se lee sin el cero de adelante", () => {
    expect([horaLegible("09:00"), horaLegible("14:30"), horaLegible("00:00")]).toEqual(["9:00", "14:30", "0:00"]);
  });
});
