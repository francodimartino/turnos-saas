import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, sesionDe } from "../../test/falsoBackend";
import { conAncho } from "../../test/medios";
import { montarConSesion } from "../../test/montar";
import { PaginaTurnos } from "./PaginaTurnos";

// Todos los datos son inventados.

beforeEach(() => window.localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

const DIA = "2099-10-08";
const JUANITA = { id: "p-1", name: "Juanita", is_active: false, tenant_user_id: null };
const PEDRO = { id: "p-2", name: "Pedro", is_active: true, tenant_user_id: null };
const turno = (datos: Record<string, unknown>, hora = "13") => ({
  id: "t-1",
  end_customer_id: "c-1",
  service_id: "s-1",
  professional_id: "p-1",
  deposit_status: "none",
  booking_pack_id: null,
  pending_expires_at: null,
  starts_at_propuesto: null,
  ends_at_propuesto: null,
  cambio_pendiente_expira_at: null,
  created_at: "2026-10-01T12:00:00+00:00",
  customer_name: "Marina López",
  service_name: "Corte",
  professional_name: "Juanita",
  sin_cliente_identificable: false,
  cliente_confirmo: false,
  recordatorio_enviado: false,
  status: "confirmed",
  start_at: `${DIA}T${hora}:00:00+00:00`,
  end_at: `${DIA}T${hora}:30:00+00:00`,
  ...datos,
});
const PENDIENTE = turno({ id: "t-2", customer_name: "Tomás Vera", status: "pending", pending_expires_at: "2099-10-07T12:00:00+00:00" }, "15");

function Destino() {
  const u = useLocation();
  return <p data-testid="destino">{u.pathname + u.search}</p>;
}

async function montar(turnos = [turno({}), PENDIENTE]) {
  instalarBackend({
    "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2" })],
    "GET /profesionales": [{ cuerpo: [JUANITA, PEDRO] }],
    "GET /servicios": [{ cuerpo: [] }],
    "GET /clientes": [{ cuerpo: { clientes: [] } }],
    "GET /profesionales/p-2/servicios": [{ cuerpo: [] }],
    "GET /turnos": (_c, url) => ({
      cuerpo: { turnos: url.includes("cambio_pendiente=true") || new URL(url, "http://x").searchParams.getAll("estado").join() === "pending" ? [] : turnos, limite: 200, offset: 0 },
    }),
    "GET /reglas-disponibilidad": [{ cuerpo: [] }],
    "GET /bloqueos-disponibilidad": [{ cuerpo: [] }],
  });
  const u = userEvent.setup();
  montarConSesion(
    <Routes>
      <Route path="/turnos" element={<PaginaTurnos />} />
      <Route path="*" element={<Destino />} />
    </Routes>,
    "/turnos",
  );
  const agenda = await screen.findByRole("region", { name: "Agenda" });
  fireEvent.change(within(agenda).getByLabelText("Fecha"), { target: { value: DIA } });
  return { u, agenda };
}

describe("agenda de quien ya no atiende", () => {
  it("la columna lo dice y cada turno queda sin quién lo atienda", async () => {
    conAncho(1366);
    const { agenda } = await montar();
    const columna = await within(agenda).findByRole("group", { name: "Juanita" });
    expect(within(columna).getByRole("heading")).toHaveTextContent("Juanita · ya no atiende");
    const bloque = within(columna).getByRole("button", { name: /Marina L\./ });
    expect(bloque).toHaveTextContent("Sin quién lo atienda · Corte");
    expect(bloque).toHaveClass("bloque-sin-atencion");
  });

  it("en la semana también", async () => {
    conAncho(1366);
    const { u, agenda } = await montar();
    await u.click(await within(agenda).findByRole("button", { name: "Semana" }));
    const bloque = await within(agenda).findByRole("button", { name: /Marina/ });
    expect(bloque).toHaveTextContent("Sin quién lo atienda · Corte");
    expect(bloque).toHaveClass("bloque-sin-atencion");
  });

  it("el detalle ofrece pasarlo o cancelarlo, sin mover ni recordar", async () => {
    const { u, agenda } = await montar([turno({})]);
    await u.click(await within(agenda).findByRole("button", { name: /Marina L\./ }));
    const hoja = await screen.findByRole("dialog");
    expect(hoja).toHaveTextContent("Juanita ya no atiende.");
    expect(within(hoja).getByRole("button", { name: "Cancelar turno" })).toBeInTheDocument();
    expect(within(hoja).queryByRole("button", { name: "Mover" })).toBeNull();
    expect(within(hoja).queryByRole("button", { name: "Mandar recordatorio" })).toBeNull();
    await u.click(within(hoja).getByRole("button", { name: "Pasar a otra persona" }));
    expect(screen.getByTestId("destino")).toHaveTextContent("/profesionales/p-1/turnos?turno=t-1");
  });

  it("uno por aprobar se pasa o se rechaza, no se aprueba", async () => {
    const { u, agenda } = await montar([PENDIENTE]);
    await u.click(await within(agenda).findByRole("button", { name: /Tomás V\./ }));
    const hoja = await screen.findByRole("dialog");
    expect(within(hoja).getByRole("button", { name: "Rechazar" })).toBeInTheDocument();
    expect(within(hoja).getByRole("button", { name: "Pasar a otra persona" })).toBeInTheDocument();
    expect(within(hoja).queryByRole("button", { name: "Aprobar" })).toBeNull();
  });
});
