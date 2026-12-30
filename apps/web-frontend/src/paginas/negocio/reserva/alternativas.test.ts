import { describe, expect, it } from "vitest";
import type { Horario } from "../../../compartido/horarios/tipos";
import { masCercanos } from "./alternativas";

const ZONA = "America/Argentina/Buenos_Aires";
const horario = (inicio: string): Horario => ({ inicio, fin: inicio, profesionales: ["p"] });
const inicios = (lista: Horario[]) => lista.map((h) => h.inicio);

describe("masCercanos", () => {
  const OCUPADO = "2026-12-18T12:00:00-03:00";

  it("prefiere los del mismo día aunque otro día quede más cerca, y los devuelve en orden", () => {
    const libres = ["2026-12-17T20:00:00-03:00", "2026-12-18T09:00:00-03:00", "2026-12-18T13:00:00-03:00", "2026-12-18T19:00:00-03:00", "2026-12-18T20:00:00-03:00"];
    expect(inicios(masCercanos(libres.map(horario), OCUPADO, ZONA))).toEqual([libres[1], libres[2], libres[3]]);
  });

  it("completa con otros días si el mismo día no alcanza", () => {
    const libres = ["2026-12-18T15:00:00-03:00", "2026-12-19T10:00:00-03:00", "2026-12-20T10:00:00-03:00", "2026-12-25T10:00:00-03:00"];
    expect(inicios(masCercanos(libres.map(horario), OCUPADO, ZONA))).toEqual(libres.slice(0, 3));
  });

  it("no ofrece el horario ocupado, aunque venga escrito con otro desfase", () => {
    const libres = ["2026-12-18T15:00:00Z", "2026-12-18T12:30:00-03:00"];
    expect(inicios(masCercanos(libres.map(horario), OCUPADO, ZONA))).toEqual([libres[1]]);
  });

  it("sin horarios o con un ocupado ilegible no ofrece nada", () => {
    expect(masCercanos([], OCUPADO, ZONA)).toEqual([]);
    expect(masCercanos([horario(OCUPADO)], "mañana", ZONA)).toEqual([]);
  });
});
