import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { AMARILLO, contraste, FONDO, MARCA_POR_DEFECTO, temaDeMarca, TINTA, variablesDeMarca, VIOLETA_SUAVE } from "./tema";

const tokens = readFileSync(join(import.meta.dirname, "tokens.css"), "utf8");

/** El valor hex de un token, siguiendo las referencias `var(--otro)`. */
function token(nombre: string): string {
  const valor = new RegExp(`^\\s*${nombre}:\\s*([^;]+);`, "m").exec(tokens)?.[1];
  if (!valor) throw new Error(`Falta el token ${nombre}`);
  const referencia = /^var\((--[\w-]+)\)$/.exec(valor)?.[1];
  if (referencia) return token(referencia);
  if (!/^#[0-9a-fA-F]{6}$/.test(valor)) throw new Error(`El token ${nombre} no es un color: ${valor}`);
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
    expect(temaDeMarca("#6d28d9")).toMatchObject({ boton: "#6D28D9", sobreBoton: "#FFFFFF", acento: "#6D28D9" });
  });

  it("con amarillo usa texto de tinta y oscurece el acento", () => {
    const tema = temaDeMarca("#FFEB3B");
    expect(tema).toMatchObject({ boton: "#FFEB3B", sobreBoton: TINTA });
    expect(tema.acento).not.toBe("#FFEB3B");
  });

  it("el foco sobre la marca es amarillo, salvo que no se distinga", () => {
    expect(temaDeMarca(null).focoSobreMarca).toBe(AMARILLO);
    expect(temaDeMarca("#FFEB3B").focoSobreMarca).toBe(TINTA);
  });

  it("sobre cualquier color del negocio, el texto tiene 4,5:1 y el foco 3:1", () => {
    const pasos = ["00", "33", "66", "80", "99", "cc", "ff"];
    for (const r of pasos)
      for (const g of pasos)
        for (const b of pasos) {
          const tema = temaDeMarca(`#${r}${g}${b}`);
          expect(contraste(tema.marca, tema.sobreMarca), tema.marca).toBeGreaterThanOrEqual(4.5);
          expect(contraste(tema.marca, tema.focoSobreMarca), tema.marca).toBeGreaterThanOrEqual(3);
          expect(contraste(tema.acento, FONDO), tema.marca).toBeGreaterThanOrEqual(4.5);
        }
  });

  it.each([null, undefined, "", "rojo", "#000000;position:fixed", "url(https://x)"])("con %s cae al violeta", (valor) => {
    expect(temaDeMarca(valor).marca).toBe(MARCA_POR_DEFECTO);
    for (const v of Object.values(variablesDeMarca(temaDeMarca(valor)))) expect(v).toMatch(/^#[0-9A-F]{6}$/);
  });
});

describe("tokens", () => {
  it.each([
    ["--tinta", "#1B1235"],
    ["--tinta-suave", "#5B5378"],
    ["--violeta", "#3A1FC4"],
    ["--violeta-suave", "#B7ABF2"],
    ["--papel", "#F3EEE3"],
    ["--blanco", "#FFFFFF"],
    ["--linea", "#D9D1C0"],
    ["--amarillo", "#FFD84D"],
    ["--durazno", "#FFC4B0"],
    ["--menta", "#BFEAD3"],
    ["--lila", "#D9D2FF"],
  ])("%s vale %s, como en la guía", (nombre, valor) => {
    expect(token(nombre)).toBe(valor);
  });

  it("define radios, tipografías, espaciado y las animaciones", () => {
    for (const nombre of ["--f-titulo", "--f-voz", "--f-texto", "--r-chip", "--r-turno", "--r-talon", "--r-pill", "--e-margen-x", "--e-columnas"])
      expect(tokens).toContain(`${nombre}:`);
    expect(tokens).toContain("@keyframes sello");
    expect(tokens).toContain("@keyframes sale");
    expect(tokens).toMatch(/@media \(prefers-reduced-motion: reduce\) \{\s*\* \{\s*animation: none !important;/);
  });

  it("los valores que usa `tema.ts` son los de tokens.css", () => {
    const tema = temaDeMarca(null);
    expect(token("--violeta")).toBe(MARCA_POR_DEFECTO);
    expect(token("--violeta-suave")).toBe(VIOLETA_SUAVE);
    expect(token("--papel")).toBe(FONDO);
    expect(token("--tinta")).toBe(TINTA);
    expect(token("--amarillo")).toBe(AMARILLO);
    expect(token("--ui-tinte")).toBe(tema.tinte);
    expect(token("--ui-tinte-fuerte")).toBe(tema.tinteFuerte);
    expect(token("--ui-acento")).toBe(tema.acento);
  });

  it.each([
    ["--tinta", "--papel"],
    ["--tinta", "--blanco"],
    ["--tinta-suave", "--papel"],
    ["--tinta-suave", "--blanco"],
    ["--tinta-suave", "--ui-relleno"],
    ["--violeta", "--papel"],
    ["--violeta", "--blanco"],
    ["--blanco", "--violeta"],
    ["--blanco", "--tinta"],
    ["--tinta", "--amarillo"],
    ["--tinta", "--durazno"],
    ["--tinta", "--menta"],
    ["--tinta", "--lila"],
    ["--ui-tinta", "--ui-tinte-fuerte"],
    ["--ui-alerta", "--ui-alerta-fondo"],
    ["--ui-tinta-2", "--ui-alerta-fondo"],
    ["--ui-error", "--ui-alerta-fondo"],
    ["--ui-exito", "--ui-exito-fondo"],
    ["--ui-error", "--ui-error-fondo"],
    ["--ui-error", "--blanco"],
    ["--ui-error", "--papel"],
    ["--ui-sobre-boton", "--ui-boton"],
  ])("%s sobre %s cumple AA", (texto, fondo) => {
    expect(contraste(token(texto), token(fondo))).toBeGreaterThanOrEqual(4.5);
  });

  it.each([
    ["--ui-borde-control", "--blanco"],
    ["--ui-borde-control", "--papel"],
    ["--ui-foco", "--papel"],
    ["--foco-sobre-violeta", "--violeta"],
  ])("%s se distingue de %s (3:1)", (borde, fondo) => {
    expect(contraste(token(borde), token(fondo))).toBeGreaterThanOrEqual(3);
  });

  it("el foco es un contorno de 3 px: tinta sobre claro, amarillo sobre violeta", () => {
    const base = readFileSync(join(import.meta.dirname, "base.css"), "utf8");
    expect(base).toMatch(/:focus-visible \{\s*outline: 3px solid var\(--ui-foco\);/);
    expect(base).toMatch(/\.sobre-violeta \{\s*--ui-foco: var\(--foco-sobre-violeta\);/);
    expect(token("--ui-foco")).toBe(TINTA);
    expect(token("--foco-sobre-violeta")).toBe(AMARILLO);
  });

  it("sirve las tres familias en woff2 desde el propio sitio, con su licencia", () => {
    const caras = [...tokens.matchAll(/@font-face \{[^}]*\}/g)].map((m) => m[0]);
    const pedidas = [
      ["Bricolage Grotesque", "normal", "500"],
      ["Bricolage Grotesque", "normal", "700"],
      ["Bricolage Grotesque", "normal", "800"],
      ["Instrument Serif", "italic", "400"],
      ["DM Sans", "normal", "400"],
      ["DM Sans", "normal", "500"],
      ["DM Sans", "normal", "700"],
    ];
    expect(caras).toHaveLength(pedidas.length * 2); // latin y latin-ext
    const licencia = readFileSync(join(import.meta.dirname, "fuentes/LICENCIA-OFL.txt"), "utf8");
    expect(licencia).toContain("SIL OPEN FONT LICENSE Version 1.1");
    for (const [familia, estilo, peso] of pedidas) {
      const propias = caras.filter((c) => c.includes(`"${familia}"`) && c.includes(`font-weight: ${peso};`));
      expect(propias, `${familia} ${peso}`).toHaveLength(2);
      for (const cara of propias) {
        expect(cara).toContain(`font-style: ${estilo};`);
        const archivo = /url\("\.\/(fuentes\/[\w-]+\.woff2)"\)/.exec(cara)?.[1];
        expect(readFileSync(join(import.meta.dirname, archivo!)).subarray(0, 4).toString("ascii")).toBe("wOF2");
      }
      expect(licencia).toContain(`The ${familia} Project Authors`);
    }
    expect(tokens).not.toMatch(/https?:/);
  });
});
