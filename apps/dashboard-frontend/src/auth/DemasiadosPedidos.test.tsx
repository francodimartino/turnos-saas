import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { instalarBackend, sesionDe, type RespuestaFalsa } from "../test/falsoBackend";
import { ProveedorSesion } from "./SesionContext";

const SESION = sesionDe({ is_owner: false, aal: "aal1" });
const NEGOCIOS = [
  { id: "t-1", nombre: "Norte", is_owner: false },
  { id: "t-2", nombre: "Sur", is_owner: false },
];

const limite = (retryAfter?: string): RespuestaFalsa => ({
  status: 429,
  cuerpo: { detail: { codigo: "demasiados_pedidos", mensaje: "Hiciste demasiados pedidos seguidos." } },
  ...(retryAfter === undefined ? {} : { headers: { "Retry-After": retryAfter } }),
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function montar(ruta = "/") {
  return render(
    <MemoryRouter initialEntries={[ruta]}>
      <ProveedorSesion>
        <App />
      </ProveedorSesion>
    </MemoryRouter>,
  );
}

const reintentar = () => screen.getByRole("button", { name: /Reintentar|Reintentando/ });

async function esperaElAviso() {
  expect(await screen.findByRole("alert")).toHaveTextContent("Hubo demasiados pedidos seguidos. Esperá un momento y volvé a probar.");
  expect(screen.queryByRole("heading", { name: "Iniciar sesión" })).not.toBeInTheDocument();
}

describe("429 al cargar la sesión", () => {
  it("no manda al ingreso: avisa y deja reintentar ya si no viene Retry-After", async () => {
    const usuario = userEvent.setup();
    const backend = instalarBackend({
      "GET /auth/sesion": [limite(), SESION],
      "GET /auth/negocios": [{ cuerpo: { negocios: [NEGOCIOS[0]] } }],
    });
    montar();

    await esperaElAviso();
    expect(reintentar()).toHaveAttribute("aria-disabled", "false");
    await usuario.click(reintentar());

    expect(await screen.findByRole("heading", { name: "Panel" })).toBeInTheDocument();
    expect(backend.cuantas("GET /auth/sesion")).toBe(2);
  });

  it("respeta Retry-After con cuenta regresiva, sin pedir antes y sin perder el foco", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const usuario = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const backend = instalarBackend({ "GET /auth/sesion": [limite("30"), limite("10")] });
    montar();

    await esperaElAviso();
    expect(reintentar()).toHaveAccessibleName("Reintentar en 30 s");
    expect(reintentar()).toHaveAttribute("aria-disabled", "true");
    await usuario.click(reintentar());
    expect(backend.cuantas("GET /auth/sesion")).toBe(1);
    expect(reintentar()).toHaveFocus();

    await act(() => vi.advanceTimersByTimeAsync(31_000));
    expect(reintentar()).toHaveAccessibleName("Reintentar");
    await usuario.click(reintentar());

    // Un segundo 429 vuelve a contar desde lo que diga esa respuesta.
    expect(await screen.findByRole("button", { name: /Reintentar en (10|9) s/ })).toHaveFocus();
    expect(backend.cuantas("GET /auth/sesion")).toBe(2);
  });

  it("también en la lista de negocios, cuando todavía no hay uno elegido", async () => {
    instalarBackend({
      "GET /auth/sesion": [{ cuerpo: { user_id: "u-1", tenant_id: "", is_owner: false, aal: "aal1" } }],
      "GET /auth/negocios": [limite("5")],
    });
    montar("/elegir-negocio");

    await esperaElAviso();
    expect(screen.getByRole("button", { name: /Reintentar en 5 s/ })).toBeInTheDocument();
  });

  it("mientras reintenta, el botón lo dice y no pide dos veces", async () => {
    const usuario = userEvent.setup();
    let pedidos = 0;
    instalarBackend({
      "GET /auth/sesion": () => (pedidos++ === 0 ? limite() : new Promise<RespuestaFalsa>(() => undefined)),
    });
    montar();
    await esperaElAviso();
    await usuario.click(reintentar());
    await usuario.click(reintentar());

    expect(reintentar()).toHaveAccessibleName("Reintentando…");
    expect(reintentar()).toHaveAttribute("aria-disabled", "true");
    expect(pedidos).toBe(2);
  });

  it.each([
    ["30", "Reintentar en 30 s"],
    [undefined, "Reintentar"],
  ])("con el token vencido y el refresco frenado (Retry-After %s) no va al ingreso", async (retryAfter, nombre) => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const usuario = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const backend = instalarBackend({
      "GET /auth/sesion": [{ status: 401 }, { status: 401 }, SESION],
      "POST /auth/refrescar": [limite(retryAfter), {}],
      "GET /auth/negocios": [{ cuerpo: { negocios: [NEGOCIOS[0]] } }],
    });
    montar();

    await esperaElAviso();
    expect(reintentar()).toHaveAccessibleName(nombre);
    if (retryAfter !== undefined) {
      await usuario.click(reintentar());
      expect(backend.cuantas("GET /auth/sesion")).toBe(1);
      await act(() => vi.advanceTimersByTimeAsync(31_000));
    }
    await usuario.click(reintentar());

    expect(await screen.findByRole("heading", { name: "Panel" })).toBeInTheDocument();
    expect(backend.cuantas("POST /auth/refrescar")).toBe(2);
  });

  it("con un 401 sigue mandando al ingreso", async () => {
    instalarBackend({ "GET /auth/sesion": [{ status: 401 }] });
    montar();

    expect(await screen.findByRole("heading", { name: "Iniciar sesión" })).toBeInTheDocument();
  });
});
