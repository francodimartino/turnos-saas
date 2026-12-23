import { describe, expect, it } from "vitest";
import { ErrorApi, ErrorRed } from "../../api/cliente";
import { mensajeDeErrorDeHorarios } from "./errores";

const api = (estado: number, codigo: string, reintentarEnSeg: number | null = null) =>
  new ErrorApi(estado, codigo, "Mensaje del servidor", { reintentarEnSeg });

describe("mensajeDeErrorDeHorarios", () => {
  it.each([
    [404, "no_disponible", /dejó de estar disponible/],
    [404, "no_encontrado", /servicio o profesional ya no está disponible/],
    [422, "fecha_fuera_de_rango", /fechas ya no se pueden consultar/],
    [404, "negocio_inexistente", /dejó de estar disponible/],
    [503, "anticipacion_maxima_no_disponible", /No pudimos consultar los horarios en este momento. Probá de nuevo en unos segundos/],
    [422, "fecha_invalida", /No pudimos cargar los horarios/],
    [422, "rango_invalido", /No pudimos cargar los horarios/],
    [422, "rango_demasiado_grande", /No pudimos cargar los horarios/],
    [422, "parametros_invalido", /No pudimos cargar los horarios/],
    [422, "parametros_invalidos", /No pudimos cargar los horarios/],
    [500, "error_interno", /Algo salió mal de nuestro lado/],
    [503, "base_no_disponible", /problemas en este momento. Probá de nuevo en unos segundos/],
    [503, "servicio_ocupado", /mucha gente consultando a la vez. Probá de nuevo en unos segundos/],
    [418, "error_desconocido", /No pudimos cargar los horarios/],
  ])("%i %s", (estado, codigo, esperado) => {
    expect(mensajeDeErrorDeHorarios(api(estado, codigo))).toMatch(esperado);
  });

  it("un 503 con Retry-After dice cuántos segundos esperar", () => {
    expect(mensajeDeErrorDeHorarios(api(503, "servicio_ocupado", 5))).toMatch(/Probá de nuevo en 5 segundos\.$/);
    expect(mensajeDeErrorDeHorarios(api(503, "servicio_ocupado", 1))).toMatch(/en 1 segundo\.$/);
  });

  it.each([
    ["sin_conexion", /No hay conexión con el servidor/],
    ["tiempo_agotado", /tardó demasiado/],
    ["respuesta_invalida", /No pudimos cargar los horarios/],
  ] as const)("de red: %s", (causa, esperado) => {
    expect(mensajeDeErrorDeHorarios(new ErrorRed(causa))).toMatch(esperado);
  });

  it("cualquier otra cosa es el mensaje genérico, sin texto técnico", () => {
    expect(mensajeDeErrorDeHorarios(new TypeError("x is undefined"))).toBe("No pudimos cargar los horarios. Probá de nuevo en unos instantes.");
  });

  it("nunca muestra el mensaje que mandó el servidor", () => {
    expect(mensajeDeErrorDeHorarios(api(500, "error_interno"))).not.toMatch(/Mensaje del servidor/);
  });
});
