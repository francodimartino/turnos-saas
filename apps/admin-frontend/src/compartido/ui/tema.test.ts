import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { contraste, FONDO, MARCA_POR_DEFECTO, temaDeMarca, TINTA, variablesDeMarca } from "./tema";

const tokens = readFileSync(join(import.meta.dirname, "tokens.css"), "utf8");

function token(nombre: string): string {
  const valor = new RegExp(`${nombre}:\\s*(#[0-9a-fA-F]{6});`).exec(tokens)?.[1];
  if (!valor) throw new Error(`Falta el token ${nombre}`);
  return valor.toUpperCase();
}

describe("temaDeMarca", () => {
  it.each(["#FFEB3B", "#7c3aed", "#000000", "#FFFFFF", "#808080", "#FF0000", "#00FF00"])("cumple AA con %s", (color) => {
    const tema = temaDeMarca(color);
    expect(contraste(tema.boton, tema.sobreBoton)).toBeGreaterThanOrEqual(4.5);
    expect(contraste(tema.marca, tema.sobreMarca)).toBeGreaterThanOrEqual(4.5);
    for (const fondo of [FONDO, "#FFFFFF", tema.tinte]) expect(contraste(tema.acento, fondo)).toBeGreaterThanOrEqual(4.5);
    for (const fondo of [tema.tinte, tema.tinteFuerte]) expect(contraste(TINTA, fondo)).toBeGreaterThanOrEqual(4.5);
    expect(contraste(tema.bordeBoton, FONDO)).toBeGreaterThanOrEqual(3);
  });

  it("con violeta usa el color tal cual y texto blanco", () => {
    expect(temaDeMarca("#7c3aed")).toMatchObject({ boton: "#7C3AED", sobreBoton: "#FFFFFF", acento: "#7C3AED" });
  });

  it("con amarillo usa texto de tinta y oscurece el acento", () => {
    const tema = temaDeMarca("#FFEB3B");
    expect(tema).toMatchObject({ boton: "#FFEB3B", sobreBoton: TINTA });
    expect(tema.acento).not.toBe("#FFEB3B");
  });

  it.each([null, undefined, "", "rojo", "#000000;position:fixed", "url(https://x)"])("con %s cae al color por defecto", (valor) => {
    expect(temaDeMarca(valor).marca).toBe(MARCA_POR_DEFECTO);
    for (const v of Object.values(variablesDeMarca(temaDeMarca(valor)))) expect(v).toMatch(/^#[0-9A-F]{6}$/);
  });
});

describe("tokens", () => {
  it("los valores de marca de tokens.css son los del color por defecto", () => {
    for (const [nombre, valor] of Object.entries(variablesDeMarca(temaDeMarca(null)))) expect(token(nombre), nombre).toBe(valor);
  });

  it.each([
    ["--ui-tinta", "--ui-fondo"],
    ["--ui-tinta-2", "--ui-fondo"],
    ["--ui-tinta-2", "--ui-relleno"],
    ["--ui-alerta", "--ui-alerta-fondo"],
    ["--ui-exito", "--ui-exito-fondo"],
    ["--ui-error", "--ui-error-fondo"],
  ])("%s sobre %s cumple AA", (texto, fondo) => {
    expect(contraste(token(texto), token(fondo))).toBeGreaterThanOrEqual(4.5);
  });

  it("el borde de los controles se distingue de la superficie (3:1)", () => {
    expect(contraste(token("--ui-borde-control"), token("--ui-superficie"))).toBeGreaterThanOrEqual(3);
  });

  it("sirve Figtree desde el propio sitio y respeta el movimiento reducido", () => {
    expect(tokens).toContain('url("./fuentes/figtree-latin-wght-normal.woff2")');
    expect(tokens).not.toMatch(/https?:/);
    const base = readFileSync(join(import.meta.dirname, "base.css"), "utf8");
    expect(base).toContain("@media (prefers-reduced-motion: reduce)");
    expect(base).toContain(":focus-visible");
  });
});
