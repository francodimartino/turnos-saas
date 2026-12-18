import { describe, expect, it } from "vitest";
import { ErrorApi, ErrorRed } from "../../../api/cliente";
import { falloAlReservar } from "./mensajes";

const api = (estado: number, codigo: string, reintentarEnSeg: number | null = null) => new ErrorApi(estado, codigo, "texto del servidor", { reintentarEnSeg });

describe("falloAlReservar: red y mensajes", () => {
  it.each([
    ["sin_conexion", /No hay conexión/],
    ["tiempo_agotado", /tardó demasiado/],
    ["respuesta_invalida", /Algo salió mal/],
  ] as const)("%s se puede reintentar", (causa, esperado) => {
    expect(falloAlReservar(new ErrorRed(causa))).toMatchObject({ tipo: "reintentar", mensaje: expect.stringMatching(esperado) });
  });

  it("nunca muestra el texto que mandó el servidor", () => {
    expect(falloAlReservar(api(500, "error_interno"))).not.toMatchObject({ mensaje: expect.stringMatching(/texto del servidor/) });
  });
});

describe("falloAlReservar", () => {
  it.each([
    ["horario_ocupado", 409, "ocupado"],
    ["anticipacion_insuficiente", 422, "vencido"],
    ["fecha_fuera_de_rango", 422, "vencido"],
    ["inicio_invalido", 422, "vencido"],
    ["horario_pasado", 422, "vencido"],
    ["sesion_invalida", 401, "sesion"],
    ["datos_requeridos", 422, "datos"],
    ["consentimiento_requerido", 422, "datos"],
    ["nombre_invalido", 422, "datos"],
    ["telefono_invalido", 422, "datos"],
    ["politica_desactualizada", 409, "politica"],
    ["tope_de_turnos_activos", 409, "informar"],
    ["demasiadas_reservas", 429, "informar"],
    ["no_encontrado", 404, "informar"],
    ["no_disponible", 404, "informar"],
    ["origen_no_permitido", 403, "informar"],
    ["operacion_para_reintentar", 503, "reintentar"],
    ["error_interno", 500, "reintentar"],
    ["algo_que_no_conocemos", 418, "reintentar"],
  ])("%s -> %s", (codigo, estado, tipo) => expect(falloAlReservar(api(estado, codigo)).tipo).toBe(tipo));
});
