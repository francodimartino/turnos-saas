import { describe, expect, it } from "vitest";
import { CLAVE_TURNSTILE_DE_PRUEBA, urlApi, validarClaveTurnstile, validarUrlApi } from "./entorno";

describe("validarUrlApi", () => {
  it.each([
    ["https://reservas-api.agendemos.ar", "https://reservas-api.agendemos.ar"],
    ["https://reservas-api.agendemos.ar/", "https://reservas-api.agendemos.ar"],
    ["  https://reservas-api.agendemos.ar  ", "https://reservas-api.agendemos.ar"],
    ["http://localhost:8000", "http://localhost:8000"],
    ["http://127.0.0.1:8000/", "http://127.0.0.1:8000"],
  ])("acepta %s", (entrada, esperado) => {
    expect(validarUrlApi(entrada)).toBe(esperado);
  });

  it.each([
    [undefined, /Falta VITE_API_URL/],
    ["", /Falta VITE_API_URL/],
    ["reservas-api.agendemos.ar", /no es una URL válida/],
    ["http://reservas-api.agendemos.ar", /https/],
    ["ftp://reservas-api.agendemos.ar", /https/],
    ["https://usuario:clave@reservas-api.agendemos.ar", /usuario/],
    ["https://reservas-api.agendemos.ar/v1", /solo el origen/],
    ["https://reservas-api.agendemos.ar/?x=1", /solo el origen/],
    ["https://reservas-api.agendemos.ar/#a", /solo el origen/],
  ])("rechaza %s", (entrada, motivo) => {
    expect(() => validarUrlApi(entrada)).toThrow(motivo);
  });
});

describe("urlApi", () => {
  it("usa VITE_API_URL del entorno de la app", () => {
    expect(urlApi()).toBe("https://reservas-api.test");
  });
});

describe("validarClaveTurnstile", () => {
  it.each([
    ["0x4AAAAAAABkMYinukE8nzYS", "0x4AAAAAAABkMYinukE8nzYS"],
    ["  0x4AAAAAAABkMYinukE8nzYS\n", "0x4AAAAAAABkMYinukE8nzYS"],
    [CLAVE_TURNSTILE_DE_PRUEBA, CLAVE_TURNSTILE_DE_PRUEBA],
  ])("acepta %j", (entrada, esperado) => {
    expect(validarClaveTurnstile(entrada, false)).toBe(esperado);
  });

  it.each([
    [undefined, /Falta VITE_TURNSTILE_SITE_KEY/],
    ["", /Falta VITE_TURNSTILE_SITE_KEY/],
    ["   ", /Falta VITE_TURNSTILE_SITE_KEY/],
    ["\t\n", /Falta VITE_TURNSTILE_SITE_KEY/],
    ["0x4AAAA 0x4AAAA", /espacios/],
    ["0x4AAAA\n0x4BBBB", /espacios/],
  ])("rechaza %j", (entrada, motivo) => {
    expect(() => validarClaveTurnstile(entrada, false)).toThrow(motivo);
  });

  it("el mensaje de la clave faltante dice dónde cargarla", () => {
    expect(() => validarClaveTurnstile("", false)).toThrow(/Cloudflare|Vercel/);
  });

  it.each(["1x00000000000000000000AA", "2x00000000000000000000AB", "3x00000000000000000000FF", "1x00000000000000000000BB"])(
    "las claves de prueba de Cloudflare (%s) se aceptan salvo si se pide rechazarlas",
    (clave) => {
      expect(validarClaveTurnstile(clave, false)).toBe(clave);
      expect(() => validarClaveTurnstile(clave, true)).toThrow(/de prueba/);
      expect(() => validarClaveTurnstile(` ${clave} `, true)).toThrow(/de prueba/);
    },
  );

  it("una clave real se acepta también cuando se rechazan las de prueba", () => {
    expect(validarClaveTurnstile("0x4AAAAAAABkMYinukE8nzYS", true)).toBe("0x4AAAAAAABkMYinukE8nzYS");
  });
});
