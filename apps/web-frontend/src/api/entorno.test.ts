import { describe, expect, it } from "vitest";
import { urlApi, validarUrlApi } from "./entorno";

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
