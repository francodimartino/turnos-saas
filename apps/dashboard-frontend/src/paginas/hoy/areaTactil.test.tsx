import { readFileSync } from "node:fs";
import { join } from "node:path";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { instalarBackend, sesionDe } from "../../test/falsoBackend";
import { montarConSesion } from "../../test/montar";
import { PaginaHoy } from "./PaginaHoy";

// Con las hojas de estilo de verdad, todo lo que se toca en Hoy y en sus hojas mide al menos 44 px.

const HOJAS = ["compartido/ui/base.css", "compartido/ui/componentes.css", "compartido/turnos/turnos.css", "paginas/hoy/hoy.css", "compartido/mensajes/mensajes.css"];
const estilo = document.createElement("style");
beforeAll(() => {
  estilo.textContent = HOJAS.map((h) => readFileSync(join(import.meta.dirname, "../..", h), "utf8").replace(/\/\*[\s\S]*?\*\//g, "")).join("\n");
  document.head.append(estilo);
});
afterAll(() => estilo.remove());
afterEach(() => vi.unstubAllGlobals());

const PIXELES: Record<string, number> = { "var(--ui-alto)": 44, "var(--ui-alto-boton)": 48, "2.75rem": 44, "3rem": 48, "3.5rem": 56, "4rem": 64, "6rem": 96 };
const chicos = (propiedad: "minHeight" | "minWidth", elementos: Element[]) =>
  elementos
    .filter((e) => !((PIXELES[getComputedStyle(e)[propiedad]] ?? 0) >= 44))
    .map((e) => `${e.tagName} ${e.className} ${e.textContent} → ${getComputedStyle(e)[propiedad]}`);

const resumen = {
  dia: "2030-03-06",
  ahora: "2030-03-06T09:10:00-03:00",
  cerrado: false,
  titular: { linea1: "Día tranqui.", linea2: "Hay lugar para llenar." },
  onda: [],
  hueco: null,
  tareas: [
    { tipo: "aprobar", cantidad: 1, turnos_nuevos: 1, cambios: 0, vence_at: "2030-03-06T20:00:00-03:00" },
    {
      tipo: "confirmar",
      cantidad: 1,
      destinatarios: [{ booking_id: "t-1", end_customer_id: "c-1", customer_name: "Juana Inventada", service_name: "Corte", professional_name: "Ana", start_at: "2030-03-06T11:00:00-03:00", enviado: false }],
    },
    { tipo: "recuperar", cantidad: 1, destinatarios: [{ end_customer_id: "c-9", customer_name: "Julia Inventada", dias_desde_ultima: 56, intervalo_dias: 35, enviado: true }] },
  ],
};

describe("área táctil de Hoy", () => {
  it("talones, filas de personas, campo y botones de la hoja", async () => {
    instalarBackend({
      "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2" })],
      "GET /hoy": [{ cuerpo: resumen }],
      "POST /mensajes/borradores/recordatorio": [{ cuerpo: { customer_phone: "+5491155500101", texto: "Hola." } }],
    });
    vi.spyOn(window, "open").mockReturnValue(null);
    const usuario = userEvent.setup();
    montarConSesion(<PaginaHoy />);
    await usuario.click(await screen.findByRole("button", { name: "Recordarles" }));
    const dialogo = screen.getByRole("dialog");
    await usuario.click(await within(dialogo).findByRole("button", { name: "Abrir WhatsApp" }));
    const controles = [...document.querySelectorAll("button, textarea, a[href]")];
    expect(controles.length).toBeGreaterThanOrEqual(8);
    expect(chicos("minHeight", controles)).toEqual([]);
    expect(chicos("minWidth", [...document.querySelectorAll("button")])).toEqual([]);
  });

  it("'Reintentar'", async () => {
    instalarBackend({ "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2" })], "GET /hoy": [{ status: 503 }] });
    montarConSesion(<PaginaHoy />);
    const boton = await screen.findByRole("button", { name: "Reintentar" });
    expect(chicos("minHeight", [boton])).toEqual([]);
  });
});
