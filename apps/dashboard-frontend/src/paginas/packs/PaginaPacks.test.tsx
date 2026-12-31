import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, sesionDe, type RespuestaFalsa } from "../../test/falsoBackend";
import { montarConSesion } from "../../test/montar";
import { PaginaPacks } from "./PaginaPacks";

/* Más → Packs. Todos los datos son inventados. */

afterEach(() => vi.unstubAllGlobals());

const PACK = {
  id: "k-1",
  end_customer_id: "c-1",
  service_id: "s-1",
  total_sessions: 5,
  used_sessions: 2,
  origin: "manual_grant",
  expires_at: null,
};
const lista = (packs: unknown[]): RespuestaFalsa => ({ cuerpo: { packs } });

function backend(extra: Parameters<typeof instalarBackend>[0] = {}) {
  return instalarBackend({
    "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings"] })],
    "GET /packs": [lista([PACK])],
    "GET /clientes": [{ cuerpo: { clientes: [{ id: "c-1", name: "Lucía Inventada" }] } }],
    "GET /servicios": [{ cuerpo: [{ id: "s-1", name: "Corte", is_active: true }] }],
    ...extra,
  });
}

const filas = async () => within(await screen.findByRole("list")).getAllByRole("listitem");

describe("Más → Packs", () => {
  it("lista cliente, servicio, consumo y vencimiento, sin formulario", async () => {
    backend();
    montarConSesion(<PaginaPacks />);
    const [fila] = await filas();
    expect(fila).toHaveTextContent("Lucía Inventada");
    expect(fila).toHaveTextContent("Corte · 2 de 5");
    expect(fila).toHaveTextContent("sin vencimiento");
    expect(screen.queryByRole("form")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("los agotados y los vencidos van al final y lo dicen", async () => {
    backend({
      "GET /packs": [
        lista([
          { ...PACK, id: "k-a", used_sessions: 5 },
          { ...PACK, id: "k-v", expires_at: "2020-03-09T15:00:00+00:00" },
          { ...PACK, id: "k-ok", expires_at: "2099-12-09T15:00:00+00:00" },
        ]),
      ],
    });
    montarConSesion(<PaginaPacks />);
    const [primera, segunda, tercera] = await filas();
    expect(primera).toHaveTextContent("vence el 9 dic 2099");
    expect(segunda).toHaveTextContent("Agotado");
    expect(tercera).toHaveTextContent("Venció el 9 mar 2020");
  });

  it("cargando y vacía", async () => {
    let soltar: (r: RespuestaFalsa) => void = () => undefined;
    const pendiente = new Promise<RespuestaFalsa>((ok) => (soltar = ok));
    backend({ "GET /packs": () => pendiente });
    montarConSesion(<PaginaPacks />);
    expect(await screen.findByRole("status")).toHaveTextContent("Cargando");
    await act(async () => soltar(lista([])));
    expect(await screen.findByText("Todavía no hay packs.")).toBeInTheDocument();
  });

  it("si falla, lo dice y al reintentar el foco queda en el título", async () => {
    backend({ "GET /packs": [{ status: 503 }, lista([PACK])] });
    montarConSesion(<PaginaPacks />);
    const usuario = userEvent.setup();
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos cargar los packs.");
    await usuario.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByText("Lucía Inventada")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Packs" })).toHaveFocus();
  });

  it("sin permiso no muestra datos", async () => {
    backend({ "GET /packs": [{ status: 403, cuerpo: { detail: { codigo: "permiso_requerido", mensaje: "No." } } }] });
    montarConSesion(<PaginaPacks />);
    expect(await screen.findByText("Esta parte la maneja quien administra el negocio.")).toBeInTheDocument();
    expect(screen.queryByRole("list")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });
});
