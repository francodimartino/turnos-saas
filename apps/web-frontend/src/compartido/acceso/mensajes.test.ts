import { describe, expect, it } from "vitest";
import { ErrorApi, ErrorRed } from "../../api/cliente";
import { textoEspera } from "../mensajesDeError";
import { falloAlIngresarCodigo, falloAlPedirCodigo } from "./mensajes";

const api = (estado: number, codigo: string, reintentarEnSeg: number | null = null) => new ErrorApi(estado, codigo, "texto del servidor", { reintentarEnSeg });

describe("textoEspera", () => {
  it.each([
    [1, "1 segundo"],
    [45, "45 segundos"],
    [60, "1 minuto"],
    [61, "2 minutos"],
    [3600, "60 minutos"],
  ])("%i -> %s", (s, texto) => expect(textoEspera(s)).toBe(texto));
});

describe("mensajes por tipo de falla de red", () => {
  it.each([
    ["sin_conexion", /No hay conexión/],
    ["tiempo_agotado", /tardó demasiado/],
    ["respuesta_invalida", /Algo salió mal/],
  ] as const)("%s en los dos pedidos", (causa, esperado) => {
    const e = new ErrorRed(causa);
    expect(falloAlPedirCodigo(e).mensaje).toMatch(esperado);
    expect(falloAlIngresarCodigo(e).mensaje).toMatch(esperado);
  });
});

describe("falloAlIngresarCodigo", () => {
  it("todo 401 es el mismo mensaje, sin motivo ni intentos", () => {
    for (const codigo of ["codigo_invalido", "otro_motivo", "sesion_invalida"]) {
      expect(falloAlIngresarCodigo(api(401, codigo)).mensaje).toBe("El código no es válido o venció. Revisalo o pedí uno nuevo.");
    }
  });
  it("nunca muestra el texto que mandó el servidor", () => {
    expect(falloAlIngresarCodigo(api(500, "error_interno")).mensaje).not.toMatch(/texto del servidor/);
    expect(falloAlPedirCodigo(api(500, "error_interno")).mensaje).not.toMatch(/texto del servidor/);
  });
});

describe("el 429 de pedidos a la vez desde una conexión", () => {
  it("no dice que se pidieron demasiados códigos y dice cuánto esperar", () => {
    const mensaje = falloAlPedirCodigo(api(429, "demasiados_intentos", 1)).mensaje;
    expect(mensaje).toBe("Hay demasiados pedidos a la vez. Probá de nuevo en 1 segundo.");
  });
});
