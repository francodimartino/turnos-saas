import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ErrorApi } from "../api/cliente";
import { quedoSinSaber, useSinSaber } from "./useSinSaber";

describe("qué deja sin saber si se guardó", () => {
  it.each([
    ["red caída", new ErrorApi(0, "sin_conexion", "x")],
    ["500", new ErrorApi(500, "x", "x")],
    ["503 al confirmar", new ErrorApi(503, "resultado_incierto", "x")],
    ["el mismo pedido todavía en curso", new ErrorApi(409, "pedido_en_curso", "x")],
    ["un error que no es de la API", new TypeError("x")],
  ])("%s", (_caso, error) => expect(quedoSinSaber(error)).toBe(true));

  it.each([403, 404, 409, 422, 429])("un rechazo %i no: se cuenta qué pasó", (estado) => {
    const { result } = renderHook(() => useSinSaber());
    let preguntado = true;
    act(() => {
      preguntado = result.current.preguntar(new ErrorApi(estado, "x", "x"), async () => undefined, () => undefined);
    });
    expect(preguntado).toBe(false);
    expect(result.current.hoja).toBeNull();
  });
});
