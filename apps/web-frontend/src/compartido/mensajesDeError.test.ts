import { describe, expect, it } from "vitest";
import { ErrorApi, ErrorRed } from "../api/cliente";
import { mensajeAlCerrarSesion } from "./mensajesDeError";

describe("mensajeAlCerrarSesion", () => {
  it("sin conexión lo dice y explica qué hacer", () => {
    expect(mensajeAlCerrarSesion(new ErrorRed("sin_conexion"))).toMatch(/^No pudimos cerrar la sesión\. No hay conexión/);
  });

  it("503 con espera la indica", () => {
    const e = new ErrorApi(503, "servicio_no_disponible", "x", { reintentarEnSeg: 30 });
    expect(mensajeAlCerrarSesion(e)).toMatch(/No pudimos cerrar la sesión\..*30 segundos/);
  });

  it("cualquier otro error da un texto fijo y nunca el del servidor", () => {
    const m = mensajeAlCerrarSesion(new ErrorApi(500, "error_interno", "texto del servidor", { reintentarEnSeg: null }));
    expect(m).toBe("No pudimos cerrar la sesión. Probá de nuevo en unos instantes.");
  });
});
