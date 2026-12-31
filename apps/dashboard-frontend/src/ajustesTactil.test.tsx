import { readFileSync } from "node:fs";
import { join } from "node:path";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { PaginaApariencia } from "./paginas/apariencia/PaginaApariencia";
import { PaginaProfesionales } from "./paginas/catalogo/PaginaProfesionales";
import { PaginaServicios } from "./paginas/catalogo/PaginaServicios";
import { PaginaStaff } from "./paginas/staff/PaginaStaff";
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
  "compartido/listas.css",
  "compartido/interruptor.css",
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

/** Lo que se toca: la casilla, el radio y el interruptor se tocan por su etiqueta. */
function medir() {
  const controles = [...document.querySelectorAll("section button, section a[href], section input, div[role=dialog] button")].map((e) =>
    e.matches('input[type="checkbox"]') ? (e.closest("label") as Element) : e,
  );
  expect(controles.length).toBeGreaterThan(1);
  expect(chicos("minHeight", controles)).toEqual([]);
  expect(chicos("minWidth", [...document.querySelectorAll("section .ajustes-enlace, .lista-opcion, section .ui-boton")])).toEqual([]);
}

describe("área táctil de las secciones con lista y formulario", () => {
  const SERVICIO = { id: "s-1", name: "Corte", duration_minutes: 30, price: "1000.00", is_active: true };
  const PERSONA = { id: "u-2", nombre: "Beto", email: "b@n.com", is_owner: false, is_active: true, es_yo: false, invitacion_pendiente: false, created_at: "2026-01-02T10:00:00Z", permission_keys: [] };

  it.each([
    ["Servicios", <PaginaServicios key="s" />, /^Corte/, "Eliminar servicio", "Sí, eliminar"],
    ["Profesionales", <PaginaProfesionales key="p" />, /^Ana/, "Desconectar", "Sí, desconectar"],
    ["Equipo", <PaginaStaff key="e" />, /^Beto/, "Desactivar a Beto", "Sí, desactivar"],
  ])("%s: lista, formulario y hoja", async (_titulo, pantalla, fila, abre, confirma) => {
    instalarBackend({
      "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2" })],
      "GET /servicios": [{ cuerpo: [SERVICIO] }],
      "GET /profesionales": [{ cuerpo: [{ id: "p-1", name: "Ana", is_active: true, tenant_user_id: null }] }],
      "GET /profesionales/p-1/servicios": [{ cuerpo: [{ professional_id: "p-1", service_id: "s-1", confirmation_mode: "auto" }] }],
      "GET /profesionales/p-1/calendar": [{ cuerpo: { profesional_id: "p-1", conectado: true, conectado_desde: null, google_configurado: true, puede_conectar: true } }],
      "GET /staff": [{ cuerpo: { staff: [PERSONA] } }],
    });
    const u = userEvent.setup();
    montarPantalla(pantalla);
    const boton = await screen.findByRole("button", { name: fila });
    // El alta aparece cuando ya se sabe qué puede hacer la persona.
    await screen.findByRole("button", { name: /^(Nuevo|Invitar)/ });
    medir();
    await u.click(boton);
    const accion = await screen.findByRole("button", { name: abre });
    medir();
    await u.click(accion);
    await screen.findByRole("button", { name: confirma });
    medir();
  });
});
