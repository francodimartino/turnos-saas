import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, Route, Routes, useSearchParams } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { instalarBackend } from "../test/falsoBackend";
import { CalendarCallback } from "./CalendarCallback";

afterEach(() => vi.unstubAllGlobals());

function Destino() {
  const [q] = useSearchParams();
  return <p>Profesionales: {q.toString()}</p>;
}

function montar(ruta: string) {
  return render(
    <MemoryRouter initialEntries={[ruta]}>
      <Routes>
        <Route path="/calendar/callback" element={<CalendarCallback />} />
        <Route path="/profesionales" element={<Destino />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("CalendarCallback", () => {
  it("manda code y state al backend y vuelve a profesionales con el resultado", async () => {
    const backend = instalarBackend({
      "POST /calendar/callback": () => ({ cuerpo: { resultado: "ok", profesional_id: "p-1" } }),
    });
    montar("/calendar/callback?code=abc&state=xyz");
    expect(await screen.findByText("Profesionales: google_calendar=ok&profesional=p-1")).toBeInTheDocument();
    expect(backend.cuantas("POST /calendar/callback")).toBe(1);
    const llamada = backend.llamadas[0];
    expect(llamada?.cuerpo).toEqual({ code: "abc", state: "xyz", error: "" });
    expect(llamada?.credentials).toBe("include");
  });

  it("si el usuario canceló en Google reenvía el error al backend y muestra su resultado", async () => {
    const backend = instalarBackend({
      "POST /calendar/callback": () => ({
        status: 400,
        cuerpo: { detail: { codigo: "cancelado", mensaje: "No se concedió el acceso a Google Calendar." } },
      }),
    });
    montar("/calendar/callback?error=access_denied&state=xyz");
    expect(await screen.findByText("Profesionales: google_calendar=cancelado")).toBeInTheDocument();
    expect(backend.llamadas[0]?.cuerpo).toEqual({ code: "", state: "xyz", error: "access_denied" });
  });

  it("un state vencido vuelve con state_invalido", async () => {
    instalarBackend({
      "POST /calendar/callback": () => ({ status: 400, cuerpo: { detail: { codigo: "state_invalido", mensaje: "x" } } }),
    });
    montar("/calendar/callback?code=abc&state=viejo");
    expect(await screen.findByText("Profesionales: google_calendar=state_invalido")).toBeInTheDocument();
  });

  it("un rechazo sin código conocido vuelve con un resultado genérico", async () => {
    instalarBackend({ "POST /calendar/callback": () => ({ status: 403, cuerpo: { detail: "x" } }) });
    montar("/calendar/callback?code=abc&state=xyz");
    expect(await screen.findByText("Profesionales: google_calendar=error")).toBeInTheDocument();
  });

  it("sin saber si quedó conectado, no dice que falló: deja ver cómo quedó", async () => {
    const backend = instalarBackend({
      "POST /calendar/callback": () => ({ status: 500 }),
      "GET /profesionales": () => ({ cuerpo: [] }),
    });
    montar("/calendar/callback?code=abc&state=xyz");
    await userEvent.setup().click(await screen.findByRole("button", { name: "Ver cómo quedó" }));
    expect(await screen.findByText(/^Profesionales:/)).not.toHaveTextContent("error");
    expect(backend.cuantas("POST /calendar/callback")).toBe(1);
  });

  it("mientras espera lo dice, con su título y marcado como ocupado", () => {
    instalarBackend({ "POST /calendar/callback": () => new Promise<never>(() => {}) });
    montar("/calendar/callback?code=abc&state=xyz");
    expect(screen.getByRole("heading", { name: "Google Calendar" })).toBeInTheDocument();
    const espera = screen.getByRole("status");
    expect(espera).toHaveTextContent("Conectando con Google Calendar…");
    expect(espera).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("CalendarCallback: la persona ya salió de la pantalla", () => {
  it.each([
    ["sale bien", { cuerpo: { resultado: "ok", profesional_id: "p-1" } }],
    ["falla", { status: 500, cuerpo: {} }],
  ])("si el canje %s tarde, no la lleva a profesionales", async (_caso, respuesta) => {
    let soltar: (() => void) | undefined;
    const compuerta = new Promise<void>((ok) => (soltar = ok));
    const backend = instalarBackend({
      "POST /calendar/callback": async () => {
        await compuerta;
        return respuesta;
      },
    });
    render(
      <MemoryRouter initialEntries={["/calendar/callback?code=abc&state=xyz"]}>
        <Link to="/turnos">Ir a turnos</Link>
        <Routes>
          <Route path="/calendar/callback" element={<CalendarCallback />} />
          <Route path="/profesionales" element={<Destino />} />
          <Route path="/turnos" element={<p>Los turnos</p>} />
        </Routes>
      </MemoryRouter>,
    );
    await waitFor(() => expect(backend.cuantas("POST /calendar/callback")).toBe(1));
    await userEvent.setup().click(screen.getByRole("link", { name: "Ir a turnos" }));
    await act(async () => soltar?.());
    await act(async () => new Promise((ok) => setTimeout(ok, 0)));

    expect(screen.getByText("Los turnos")).toBeInTheDocument();
    expect(screen.queryByText(/^Profesionales:/)).not.toBeInTheDocument();
  });
});
