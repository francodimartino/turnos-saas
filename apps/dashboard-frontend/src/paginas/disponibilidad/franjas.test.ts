import { describe, expect, it } from "vitest";
import { adoptar, conDiaEncendido, hayPendientes, horaLegible, pendientes, rebasar, textoDelCruce, type Franja } from "./franjas";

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
    const { borrador, cruces } = rebasar(escrito, [MANANA], ahora);
    expect(cruces).toEqual([]);
    expect(pendientes(borrador, ahora)).toEqual({ altas: [escrito[2]], cambios: [], bajas: [] });
    expect(borrador.map((x) => x.id)).toEqual(["r-1", "r-7", null, "r-8"]);
  });

  describe("lo que otra persona hizo mientras tanto", () => {
    const antes = [MANANA, TARDE];
    const nada = { altas: [], cambios: [], bajas: [] };

    it("una franja que acá no se tocó y la otra persona quitó no se vuelve a crear", () => {
      const r = rebasar(antes, antes, [MANANA]);
      expect(r).toEqual({ borrador: [MANANA], cruces: [] });
      expect(pendientes(r.borrador, [MANANA])).toEqual(nada);
    });

    it("una franja que acá no se tocó toma las horas nuevas y no se pisa", () => {
      const ahora = [MANANA, { ...TARDE, hasta: "19:00" }];
      const r = rebasar(antes, antes, ahora);
      expect(r).toEqual({ borrador: ahora, cruces: [] });
      expect(pendientes(r.borrador, ahora)).toEqual(nada);
    });

    it("cambiada acá y allá: queda lo de acá, pendiente, y se avisa", () => {
      const mia = { ...MANANA, hasta: "12:00" };
      const ajena = { ...MANANA, hasta: "11:00" };
      const r = rebasar([mia, TARDE], antes, [ajena, TARDE]);
      expect(pendientes(r.borrador, [ajena, TARDE]).cambios).toEqual([mia]);
      expect(r.cruces).toEqual([{ tipo: "cambiada", mia, ajena }]);
      expect(textoDelCruce(r.cruces[0]!)).toBe(
        "Otra persona dejó ese horario en lunes 9:00 a 11:00. En la pantalla está el tuyo, lunes 9:00 a 12:00: si guardás, queda el tuyo.",
      );
    });

    it("el mismo cambio de los dos lados no es un cruce", () => {
      const igual = { ...MANANA, hasta: "12:00" };
      expect(rebasar([igual], [MANANA], [igual])).toEqual({ borrador: [igual], cruces: [] });
    });

    it("cambiada acá y quitada allá: queda para crear de nuevo y se avisa", () => {
      const mia = { ...MANANA, hasta: "12:00" };
      const r = rebasar([mia, TARDE], antes, [TARDE]);
      expect(pendientes(r.borrador, [TARDE]).altas).toEqual([{ ...mia, id: null }]);
      expect(textoDelCruce(r.cruces[0]!)).toBe("Otra persona quitó un horario que cambiaste. Si guardás, se crea lunes 9:00 a 12:00.");
    });

    it("quitada acá y cambiada allá: vuelve a la pantalla, no se quita sola y se avisa", () => {
      const ajena = { ...TARDE, hasta: "19:00" };
      const r = rebasar([MANANA], antes, [MANANA, ajena]);
      expect(r.borrador).toEqual([MANANA, ajena]);
      expect(pendientes(r.borrador, [MANANA, ajena])).toEqual(nada);
      expect(textoDelCruce(r.cruces[0]!)).toBe(
        "Otra persona cambió un horario que quitaste y volvió a la pantalla: lunes 14:00 a 19:00. Si no va, quitalo de nuevo.",
      );
    });

    it("quitada acá y sin cambios allá sigue pendiente; quitada en los dos lados no queda nada", () => {
      expect(pendientes(rebasar([MANANA], antes, antes).borrador, antes).bajas).toEqual([TARDE]);
      expect(rebasar([MANANA], antes, [MANANA])).toEqual({ borrador: [MANANA], cruces: [] });
    });
  });

  it("la hora se lee sin el cero de adelante", () => {
    expect([horaLegible("09:00"), horaLegible("14:30"), horaLegible("00:00")]).toEqual(["9:00", "14:30", "0:00"]);
  });
});
