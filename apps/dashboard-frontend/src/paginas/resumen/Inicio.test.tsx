import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, sesionDe } from "../../test/falsoBackend";
import { montarPantalla } from "../../test/montar";
import { Inicio } from "../Inicio";

// 2026-10-08 12:00 en Buenos Aires.
const AHORA = new Date("2026-10-08T15:00:00Z");

beforeEach(() => vi.useFakeTimers({ toFake: ["Date"], now: AHORA }));
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const OWNER = sesionDe({ is_owner: true, aal: "aal2" });
const SOLO_VER = sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings"] });
const SIN_TURNOS = sesionDe({ is_owner: false, aal: "aal1", permisos: ["manage_staff"] });

function turno(id: string, hora: string, status: string, cliente: string, extra: Record<string, unknown> = {}) {
  return {
    id,
    status,
    customer_name: cliente,
    service_name: "Corte",
    professional_name: "Ana",
    professional_id: "p-1",
    sin_cliente_identificable: false,
    start_at: `2026-10-08T${hora}:00-03:00`,
    end_at: `2026-10-08T${hora.slice(0, 2)}:30:00-03:00`,
    starts_at_propuesto: null,
    ends_at_propuesto: null,
    cambio_pendiente_expira_at: null,
    pending_expires_at: null,
    ...extra,
  };
}

const DE_HOY = [
  turno("t-1", "09:00", "completed", "Carla"),
  turno("t-4", "17:00", "pending", "Diego"),
  turno("t-2", "12:00", "confirmed", "Bruno"),
  turno("t-3", "15:00", "cancelled", "Elena"),
  turno("t-5", "16:00", "confirmed", "Fabián"),
];
const PENDIENTES = [
  turno("p-1", "17:00", "pending", "Hugo", { pending_expires_at: "2026-10-09T08:00:00-03:00" }),
  turno("p-2", "16:30", "pending", "Irene", { pending_expires_at: "2026-10-08T15:40:00-03:00" }),
];
const CAMBIOS = [
  turno("c-1", "18:00", "confirmed", "Gina", {
    starts_at_propuesto: "2026-10-09T11:00:00-03:00",
    ends_at_propuesto: "2026-10-09T11:30:00-03:00",
    cambio_pendiente_expira_at: "2026-10-08T17:00:00-03:00",
  }),
];

function backend({ sesion = OWNER, hoy = DE_HOY, pendientes = PENDIENTES, cambios = CAMBIOS } = {}) {
  return instalarBackend({
    "GET /auth/sesion": [sesion],
    "GET /turnos": (_cuerpo, url) => ({
      cuerpo: {
        turnos: url.includes("cambio_pendiente=true") ? cambios : url.includes("estado=pending") ? pendientes : hoy,
        limite: 200,
        offset: 0,
      },
    }),
    "POST /turnos/p-2/aprobar": [
      { cuerpo: { ...turno("p-2", "16:30", "confirmed", "Irene"), aviso: "programado", calendario: { estado: "no_aplica" } } },
    ],
  });
}

const bloque = (nombre: string) => screen.findByRole("region", { name: nombre });
const nombres = (lista: HTMLElement[]) => lista.map((li) => li.querySelector("strong")?.textContent);

describe("resumen del Inicio", () => {
  it("cuenta los turnos de hoy por estado y lista en orden los que faltan", async () => {
    const { llamadas } = backend();
    montarPantalla(<Inicio />);

    const conteos = await screen.findByRole("list", { name: "Turnos de hoy por estado" });
    expect(within(conteos).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "Por aprobar: 1",
      "Confirmados: 2",
      "Cancelados: 1",
      "Completados: 1",
    ]);
    expect(screen.getByText("5 turnos hoy · 3 para resolver")).toBeInTheDocument();

    const proximos = await bloque("Próximos turnos");
    const filas = within(proximos).getAllByRole("listitem");
    expect(nombres(filas)).toEqual(["Bruno", "Fabián", "Diego"]);
    expect(filas[0]).toHaveTextContent("En curso");
    expect(within(proximos).getByRole("link", { name: "Ver agenda" })).toHaveAttribute("href", "/turnos");

    const deHoy = llamadas.find((l) => l.clave === "GET /turnos" && !/estado=|cambio_pendiente/.test(l.url));
    const q = new URL(deHoy!.url, "http://localhost").searchParams;
    expect([q.get("desde"), q.get("hasta")]).toEqual(["2026-10-08T00:00:00-03:00", "2026-10-09T00:00:00-03:00"]);
  });

  it("junta solicitudes y cambios, lo que vence antes primero, con acceso a Turnos", async () => {
    backend();
    montarPantalla(<Inicio />);

    const resolver = await bloque("Para resolver");
    const tarjetas = within(resolver).getAllByRole("listitem");
    expect(nombres(tarjetas)).toEqual(["Irene", "Gina", "Hugo"]);
    expect(tarjetas[0]).toHaveTextContent("Vence en 3 h 40 min");
    expect(tarjetas[1]).toHaveTextContent("Pide pasar de hoy 18:00 a mañana 11:00");
    // En un cambio de horario solo se ofrece resolverlo, no gestionar el turno.
    expect(within(tarjetas[1]!).getAllByRole("button").map((b) => b.textContent)).toEqual([
      "Aprobar cambio de horario",
      "Rechazar cambio de horario",
    ]);
    expect(within(resolver).getByRole("link", { name: "Ver pendientes en Turnos" })).toHaveAttribute("href", "/turnos");
  });

  it("aprueba una solicitud desde el Inicio, lo confirma y vuelve a pedir el resumen", async () => {
    const { cuantas } = backend();
    montarPantalla(<Inicio />);

    const tarjetas = within(await bloque("Para resolver")).getAllByRole("listitem");
    await userEvent.click(within(tarjetas[0]!).getByRole("button", { name: "Aprobar" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Turno aprobado.");
    expect(cuantas("POST /turnos/p-2/aprobar")).toBe(1);
    await waitFor(() => expect(cuantas("GET /turnos")).toBe(6));
  });

  it("sin turnos lo dice en cada bloque", async () => {
    backend({ hoy: [], pendientes: [], cambios: [] });
    montarPantalla(<Inicio />);

    expect(await screen.findByText("No hay turnos para hoy.")).toBeInTheDocument();
    expect(screen.getByText("No tenés nada pendiente.")).toBeInTheDocument();
    expect(screen.getByText("0 turnos hoy · 0 para resolver")).toBeInTheDocument();
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
  });

  it("sin permiso para ver turnos no los muestra ni los pide", async () => {
    const { cuantas } = backend({ sesion: SIN_TURNOS });
    montarPantalla(<Inicio />);

    expect(await screen.findByText(/no tiene permiso para ver los turnos/)).toBeInTheDocument();
    expect(screen.queryByRole("region")).not.toBeInTheDocument();
    expect(cuantas("GET /turnos")).toBe(0);
  });

  it("sin permiso para aprobar no ofrece acciones ni pide los cambios de horario", async () => {
    const { llamadas } = backend({ sesion: SOLO_VER });
    montarPantalla(<Inicio />);

    const resolver = await bloque("Para resolver");
    expect(nombres(within(resolver).getAllByRole("listitem"))).toEqual(["Irene", "Hugo"]);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Nuevo turno" })).not.toBeInTheDocument();
    expect(llamadas.some((l) => l.url.includes("cambio_pendiente"))).toBe(false);
  });
});
