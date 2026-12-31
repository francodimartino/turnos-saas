import { describe, expect, it } from "vitest";
import { ErrorApi, ErrorRed } from "../../../api/cliente";
import { avisoDeEmail, falloAlReservar } from "./mensajes";

const api = (estado: number, codigo: string, reintentarEnSeg: number | null = null) => new ErrorApi(estado, codigo, "texto del servidor", { reintentarEnSeg });

describe("falloAlReservar: red y mensajes", () => {
  it.each([
    ["sin_conexion", /No hay conexión/],
    ["respuesta_invalida", /Algo salió mal/],
  ] as const)("%s se puede reintentar", (causa, esperado) => {
    expect(falloAlReservar(new ErrorRed(causa))).toMatchObject({ tipo: "reintentar", mensaje: expect.stringMatching(esperado) });
  });

  it("nunca muestra el texto que mandó el servidor", () => {
    expect(falloAlReservar(api(500, "error_interno"))).not.toMatchObject({ mensaje: expect.stringMatching(/texto del servidor/) });
  });
});

describe("falloAlReservar: tiempo agotado", () => {
  it("no afirma que la reserva falló: dice que no se pudo confirmar y que puede haberse hecho", () => {
    const f = falloAlReservar(new ErrorRed("tiempo_agotado"));
    expect(f.tipo).toBe("incierto");
    expect(f.mensaje).toMatch(/No pudimos confirmar tu reserva/);
    expect(f.mensaje).toMatch(/puede haberse hecho/);
    expect(f.mensaje).toMatch(/no se va a duplicar/);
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
    ["demasiados_intentos", 429, "reintentar"],
    ["no_encontrado", 404, "informar"],
    ["no_disponible", 404, "informar"],
    ["origen_no_permitido", 403, "informar"],
    ["reintentar_reserva", 409, "reintentar"],
    ["reserva_no_completada", 409, "reintentar"],
    ["reserva_ya_no_vigente", 409, "nueva_clave"],
    ["clave_reutilizada", 409, "nueva_clave"],
    ["clave_idempotencia_invalida", 422, "nueva_clave"],
    ["operacion_para_reintentar", 503, "reintentar"],
    ["error_interno", 500, "reintentar"],
    ["algo_que_no_conocemos", 418, "reintentar"],
  ])("%s -> %s", (codigo, estado, tipo) => expect(falloAlReservar(api(estado, codigo)).tipo).toBe(tipo));
});

describe("falloAlReservar: reintento seguro", () => {
  it("reserva_ya_no_vigente explica que el turno ya terminó y que se reserva de nuevo", () => {
    expect(falloAlReservar(api(409, "reserva_ya_no_vigente"))).toEqual({
      tipo: "nueva_clave",
      mensaje: "Ese turno ya no está vigente: se canceló, venció o ya pasó. Podés reservar de nuevo.",
    });
  });

  it.each(["reintentar_reserva", "reserva_no_completada"])("%s dice que reintentar no duplica el turno", (codigo) => {
    const f = falloAlReservar(api(409, codigo));
    expect(f.tipo).toBe("reintentar");
    expect(f.mensaje).toMatch(/no se va a duplicar/);
  });

  it.each(["clave_reutilizada", "clave_idempotencia_invalida"])("%s pide empezar la reserva de nuevo", (codigo) => {
    const f = falloAlReservar(api(codigo === "clave_reutilizada" ? 409 : 422, codigo));
    expect(f).toMatchObject({ tipo: "nueva_clave", mensaje: expect.stringMatching(/de nuevo/) });
  });
});

describe("avisoDeEmail", () => {
  it("pendiente: avisa por email cuando el negocio confirme, con el email tal como vino", () => {
    expect(avisoDeEmail("pending", "a***@gmail.com")).toBe("Te avisaremos por email a a***@gmail.com cuando el negocio confirme.");
  });

  it("confirmado: dice que se envió la confirmación", () => {
    expect(avisoDeEmail("confirmed", "a***@gmail.com")).toBe("Te enviamos la confirmación a a***@gmail.com.");
  });

  it.each([[null], [""], ["   "]])("sin email (%j) no hay aviso", (email) => {
    expect(avisoDeEmail("pending", email)).toBeNull();
    expect(avisoDeEmail("confirmed", email)).toBeNull();
  });
});
