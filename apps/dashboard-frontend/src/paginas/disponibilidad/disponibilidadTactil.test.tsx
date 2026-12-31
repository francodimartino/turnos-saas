import { readFileSync } from "node:fs";
import { join } from "node:path";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { instalarBackend, sesionDe } from "../../test/falsoBackend";
import { montarPantalla } from "../../test/montar";
import { PaginaDisponibilidad } from "./PaginaDisponibilidad";

// Con las hojas de estilo reales, todo lo que se toca en Disponibilidad mide al menos 44 px.

const HOJAS = [
  "compartido/ui/base.css",
  "compartido/ui/componentes.css",
  "estilos.css",
  "compartido/ajustes.css",
  "compartido/avisoDeCambios.css",
  "paginas/disponibilidad/disponibilidad.css",
];
const estilo = document.createElement("style");
beforeAll(() => {
  estilo.textContent = HOJAS.map((h) => readFileSync(join(import.meta.dirname, "../..", h), "utf8").replace(/\/\*[\s\S]*?\*\//g, "")).join("\n");
  document.head.append(estilo);
});
afterAll(() => estilo.remove());
afterEach(() => vi.unstubAllGlobals());

/** Las medidas de `tokens.css` que usan las hojas, en píxeles. */
const PIXELES: Record<string, number> = { "var(--ui-alto)": 44, "var(--ui-alto-boton)": 48, "2.75rem": 44, "4rem": 64 };
const mide = (e: Element, propiedad: "minHeight" | "minWidth") => (PIXELES[getComputedStyle(e)[propiedad]] ?? 0) >= 44;

/** Los botones miden 44 de alto y de ancho (o son a lo ancho); los campos, de alto. */
function chicos() {
  const controles = [...document.querySelectorAll("section button, section a[href], section input, section select, [role=dialog] :is(button, input, select), [role=alertdialog] button")];
  expect(controles.length).toBeGreaterThan(1);
  return controles
    .filter((e) => {
      const aLoAncho = getComputedStyle(e).width === "100%";
      const angosto = e.matches("button, a") && !aLoAncho && !mide(e, "minWidth");
      return !mide(e, "minHeight") || angosto;
    })
    .map((e) => `${e.tagName} ${e.className} ${e.textContent}`);
}

describe("área táctil de Disponibilidad", () => {
  it("semana, hoja de franja, pregunta, bloqueos y su formulario", async () => {
    instalarBackend({
      "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2" })],
      "GET /profesionales": [{ cuerpo: [{ id: "p-1", name: "A", is_active: true }] }],
      "GET /reglas-disponibilidad": [{ cuerpo: [{ id: "r-1", day_of_week: 1, start_time: "09:00:00", end_time: "13:00:00" }] }],
      "GET /bloqueos-disponibilidad": [{ cuerpo: [{ id: "b-1", professional_id: null, start_at: "2027-01-01T03:00:00Z", end_at: "2027-01-02T03:00:00Z", reason: null }] }],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaDisponibilidad />);
    await u.click(await screen.findByRole("button", { name: "9:00 a 13:00, lunes" }));
    expect(chicos()).toEqual([]);
    await u.type(screen.getByLabelText("Hasta"), "14:00");
    await u.selectOptions(screen.getByLabelText("Día"), "2");
    await u.keyboard("{Escape}");
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    expect(chicos()).toEqual([]);
    await u.click(screen.getByRole("button", { name: "Salir igual" }));
    await u.click(screen.getByRole("button", { name: "Bloqueos" }));
    await u.click(await screen.findByRole("button", { name: /Vie 1 de enero/ }));
    expect(chicos()).toEqual([]);
    await u.click(screen.getByRole("button", { name: "‹ Disponibilidad" }));
    expect(chicos()).toEqual([]);
  });
});
