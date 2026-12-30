import { readFileSync } from "node:fs";
import { join } from "node:path";
import { screen } from "@testing-library/react";
import type { ReactElement } from "react";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { PaginaApariencia } from "./paginas/apariencia/PaginaApariencia";
import { PaginaCuenta } from "./paginas/cuenta/PaginaCuenta";
import { PaginaLocal } from "./paginas/local/PaginaLocal";
import { instalarBackend, sesionDe } from "./test/falsoBackend";
import { montarPantalla } from "./test/montar";

// Con las hojas de las pantallas puestas sobre la base, todo lo que se toca mide al menos 44 px.

const HOJAS = [
  "compartido/ui/base.css",
  "compartido/ui/componentes.css",
  "estilos.css",
  "compartido/ajustes.css",
  "paginas/apariencia/apariencia.css",
  "paginas/local/local.css",
];
const estilo = document.createElement("style");
beforeAll(() => {
  estilo.textContent = HOJAS.map((h) => readFileSync(join(import.meta.dirname, h), "utf8").replace(/\/\*[\s\S]*?\*\//g, "")).join("\n");
  document.head.append(estilo);
});
afterAll(() => estilo.remove());
afterEach(() => vi.unstubAllGlobals());

/** Las medidas de `tokens.css` que usan las hojas, en píxeles. */
const PIXELES: Record<string, number> = { "var(--ui-alto)": 44, "var(--ui-alto-boton)": 48, "2.75rem": 44, "3rem": 48, "4rem": 64, "6rem": 96 };

const chicos = (propiedad: "minHeight" | "minWidth", elementos: Element[]) =>
  elementos
    .filter((e) => !((PIXELES[getComputedStyle(e)[propiedad]] ?? 0) >= 44))
    .map((e) => `${e.tagName} ${e.className} ${e.textContent} → ${getComputedStyle(e)[propiedad]}`);

function montar(pantalla: ReactElement) {
  instalarBackend({
    "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2" })],
    "GET /local/settings": [
      { cuerpo: { settings: { logo_ruta: "t/logo.png", end_customer_extra_fields: ["obra_social"] }, logo_url: "https://ejemplo.test/logo.png" } },
    ],
  });
  montarPantalla(pantalla);
}

describe("área táctil de las pantallas de ajustes", () => {
  it.each([
    ["Datos del local", <PaginaLocal key="l" />, "Guardar"],
    ["Apariencia", <PaginaApariencia key="a" />, "Cambiar logo"],
    ["Mi cuenta", <PaginaCuenta key="c" />, "Cambiar email"],
  ])("%s: botones, enlaces, campos y selector de color", async (_titulo, pantalla, boton) => {
    montar(pantalla);
    await screen.findByRole("button", { name: boton });
    const controles = [...document.querySelectorAll('section button, section a[href], section textarea, section input:not([type="file"])')];
    expect(controles.length).toBeGreaterThan(2);
    expect(chicos("minHeight", controles)).toEqual([]);
    expect(chicos("minWidth", [...document.querySelectorAll("section a[href], section .ajustes-enlace")])).toEqual([]);
  });
});
