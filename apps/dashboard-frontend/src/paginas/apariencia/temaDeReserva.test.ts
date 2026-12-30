import { describe, expect, it } from "vitest";
import { AMARILLO, contraste, TINTA } from "../../compartido/ui/tema";
import { temaDeReserva } from "./temaDeReserva";

describe("colores de la vista previa de la reserva", () => {
  it.each([
    ["#000000", "#FFFFFF", AMARILLO, false],
    ["#FFFF00", TINTA, TINTA, true],
    ["#FFFFFF", TINTA, TINTA, true],
    ["#0B4F8A", "#FFFFFF", AMARILLO, false],
    ["#E8474C", TINTA, TINTA, false],
  ])("con %s: texto %s y botón %s", (color, texto, boton, contorno) => {
    expect(temaDeReserva(color)).toMatchObject({ fondo: color, texto, boton, contorno, ajustado: false });
  });

  it("oscurece el fondo cuando ni el blanco ni la tinta se leen, y lo avisa", () => {
    const tema = temaDeReserva("#FF0000");
    expect(tema.ajustado).toBe(true);
    expect(tema.fondo).not.toBe("#FF0000");
    expect(contraste(tema.fondo, tema.texto)).toBeGreaterThanOrEqual(4.5);
  });

  it("un valor que no es un color cae al violeta", () => {
    expect(temaDeReserva("rojo").fondo).toBe("#3A1FC4");
  });
});
