import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, sesionDe } from "../../test/falsoBackend";
import { montarPantalla } from "../../test/montar";
import { PaginaClientes } from "./PaginaClientes";
import { iniciales } from "./presentacion";

afterEach(() => vi.unstubAllGlobals());

const ANA = {
  id: "c-1",
  channel: "telegram",
  phone: "+5491155551234",
  email: null,
  canales: [],
  name: "Ana Pérez",
  deleted_at: null,
  created_at: "2026-01-01T10:00:00Z",
  sin_cliente_identificable: false,
};

describe("iniciales del avatar", () => {
  it.each([
    ["Ana Pérez", "AP"],
    ["  ángela   maría de la Cruz ", "ÁM"],
    ["Beto", "B"],
    ["", "?"],
    [null, "?"],
    [undefined, "?"],
  ])("de %j salen %s", (nombre, esperado) => {
    expect(iniciales(nombre)).toBe(esperado);
  });
});

describe("apertura de la ficha y del alta", () => {
  function montar() {
    instalarBackend({
      "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2" })],
      "GET /local/settings": [{ cuerpo: { settings: { end_customer_extra_fields: [] } } }],
      "GET /clientes": [{ cuerpo: { clientes: [ANA], limite: 50, offset: 0 } }],
      "GET /clientes/c-1": [{ cuerpo: { ...ANA, extra_data: {} } }],
    });
    montarPantalla(<PaginaClientes />);
    return userEvent.setup();
  }

  it("al ver un cliente, el foco pasa a la ficha y la fila queda marcada", async () => {
    const u = montar();
    await u.click(await screen.findByRole("button", { name: "Ver Ana Pérez" }));
    const ficha = await screen.findByRole("region", { name: "Detalle del cliente" });
    await waitFor(() => expect(ficha).toHaveFocus());
    expect(screen.getByRole("row", { name: /Ver Ana Pérez/ })).toHaveAttribute("aria-current", "true");
  });

  it("al abrir el alta, el foco pasa al formulario", async () => {
    const u = montar();
    await u.click(await screen.findByRole("button", { name: "Nuevo cliente" }));
    const formulario = screen.getByRole("form", { name: "Nuevo cliente" });
    expect(formulario.parentElement).toHaveFocus();
  });
});
