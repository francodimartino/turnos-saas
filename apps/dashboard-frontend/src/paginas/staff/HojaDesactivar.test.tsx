import { cleanup, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, sesionDe, type ManejadorFalso, type RespuestaFalsa } from "../../test/falsoBackend";
import { montarConSesion } from "../../test/montar";
import { PaginaStaff } from "./PaginaStaff";

// Todos los datos son inventados.

afterEach(() => vi.unstubAllGlobals());

const OWNER = sesionDe({ is_owner: true, aal: "aal2" });
const GESTOR = sesionDe({ is_owner: false, aal: "aal1", permisos: ["manage_staff"] });
const BETO = {
  id: "u-2",
  nombre: "Beto",
  email: "beto@negocio.com",
  is_owner: false,
  is_active: true,
  es_yo: false,
  invitacion_pendiente: false,
  created_at: "2026-01-02T10:00:00Z",
  permission_keys: [],
};
const PROFESIONAL = { id: "p-1", name: "Juanita", is_active: true, tenant_user_id: "u-2" };
const RECORDATORIO = "Revisá si quedan invitaciones pendientes en Equipo.";
const DESACTIVAR = "POST /staff/u-2/desactivar";
const FUTUROS = "GET /profesionales/p-1/turnos-futuros";
const total = (n: number): RespuestaFalsa => ({ cuerpo: { total: n, tope: 20, turnos: [] } });

function Destino() {
  return <p data-testid="destino">{useLocation().pathname}</p>;
}

async function abrir(rutas: Record<string, ManejadorFalso | RespuestaFalsa[]> = {}, { sesion = OWNER, profesional = PROFESIONAL as object } = {}) {
  const backend = instalarBackend({
    "GET /auth/sesion": [sesion],
    "GET /staff": [{ cuerpo: { staff: [BETO] } }],
    "GET /profesionales": [{ cuerpo: [profesional] }],
    [FUTUROS]: [total(12)],
    "GET /profesionales/p-1/calendar": [{ cuerpo: { conectado: true, retiro: null } }],
    [DESACTIVAR]: [{ cuerpo: {} }],
    ...rutas,
  });
  const u = userEvent.setup();
  montarConSesion(
    <Routes>
      <Route path="/equipo" element={<PaginaStaff />} />
      <Route path="*" element={<Destino />} />
    </Routes>,
    "/equipo",
  );
  await u.click(await screen.findByRole("button", { name: /^Beto/ }));
  await u.click(screen.getByRole("button", { name: "Desactivar a Beto" }));
  return { u, backend };
}

describe("desactivar a quien además atiende", () => {
  it("sin ver turnos, dar de baja dice quién los resuelve, antes y al terminar", async () => {
    const FRASE = "Si tenía turnos, los resuelve quien maneja la agenda.";
    const { u, backend } = await abrir({}, { sesion: GESTOR });
    await u.click(await screen.findByRole("radio", { name: /No, deja de atender/ }));
    expect(screen.getByRole("dialog")).toHaveTextContent(FRASE);
    await u.click(screen.getByRole("button", { name: "Desactivar y dar de baja" }));
    expect(await screen.findByRole("dialog", { name: "Listo. Juanita ya no atiende." })).toHaveTextContent(FRASE);
    expect(backend.cuantas(FUTUROS)).toBe(0);
  });

  it("pregunta si sigue atendiendo, sin nada marcado y con el botón apagado", async () => {
    await abrir();
    const grupo = await screen.findByRole("group", { name: "¿Sigue atendiendo?" });
    for (const radio of within(grupo).getAllByRole("radio")) expect(radio).not.toBeChecked();
    expect(within(grupo).getByRole("radio", { name: /^Sí, sigue atendiendo\s*Sus turnos no cambian\.$/ })).toBeInTheDocument();
    expect(within(grupo).getByRole("radio", { name: /^No, deja de atender\s*Tiene 12 turnos futuros\.$/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Desactivar" })).toBeDisabled();
    expect(screen.queryByText(/Ningún turno se cancela/)).toBeNull();
  });

  it("si sigue atendiendo solo quita el acceso", async () => {
    const { u, backend } = await abrir();
    await u.click(await screen.findByRole("radio", { name: /Sí, sigue atendiendo/ }));
    await u.click(screen.getByRole("button", { name: "Desactivar" }));
    expect(await screen.findByText("Beto fue desactivada.")).toHaveFocus();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(backend.llamadas.find((l) => l.clave === DESACTIVAR)?.cuerpo).toBeUndefined();
  });

  it("si deja de atender hace las dos cosas juntas y ofrece pasar los turnos", async () => {
    const { u, backend } = await abrir();
    await u.click(await screen.findByRole("radio", { name: /No, deja de atender/ }));
    expect(screen.getByText("Ningún turno se cancela. Se desconecta su Google Calendar y se borran de ahí los turnos futuros.")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Desactivar y dar de baja" }));
    const hoja = await screen.findByRole("dialog", { name: "Listo. Juanita ya no atiende." });
    expect(hoja).toHaveTextContent("12 turnos siguen a su nombre.");
    expect(backend.llamadas.find((l) => l.clave === DESACTIVAR)?.cuerpo).toEqual({ deja_de_atender: true });
    await u.click(within(hoja).getByRole("button", { name: "Pasar los turnos" }));
    expect(screen.getByTestId("destino")).toHaveTextContent("/profesionales/p-1/turnos");
  });

  it("'Más tarde' vuelve a la lista del equipo", async () => {
    const { u } = await abrir();
    await u.click(await screen.findByRole("radio", { name: /No, deja de atender/ }));
    await u.click(screen.getByRole("button", { name: "Desactivar y dar de baja" }));
    await u.click(await screen.findByRole("button", { name: "Más tarde" }));
    expect(screen.getByRole("heading", { name: "Equipo" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("quien no puede ver turnos no ve la cantidad ni 'Pasar los turnos'", async () => {
    const { u, backend } = await abrir({}, { sesion: GESTOR });
    const opcion = await screen.findByRole("radio", { name: "No, deja de atender" });
    await u.click(opcion);
    await u.click(screen.getByRole("button", { name: "Desactivar y dar de baja" }));
    const hoja = await screen.findByRole("dialog", { name: "Listo. Juanita ya no atiende." });
    expect(within(hoja).queryByRole("button", { name: /Pasar/ })).toBeNull();
    expect(backend.cuantas(FUTUROS)).toBe(0);
  });

  it("con un profesional inactivo es la pregunta de siempre", async () => {
    await abrir({}, { profesional: { ...PROFESIONAL, is_active: false } });
    expect(await screen.findByRole("button", { name: "Sí, desactivar" })).toBeInTheDocument();
    expect(screen.queryByRole("radio")).toBeNull();
  });

  it("si no carga se puede reintentar y no desactiva sin preguntar", async () => {
    const { u, backend } = await abrir({ "GET /profesionales": [{ status: 500 }, { cuerpo: [PROFESIONAL] }] });
    expect(await screen.findByText("No pudimos cargar los turnos.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^(Sí, desactivar|Desactivar)$/ })).toBeNull();
    await u.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("group", { name: "¿Sigue atendiendo?" })).toBeInTheDocument();
    expect(backend.cuantas(DESACTIVAR)).toBe(0);
  });
});

describe("recordatorio de las invitaciones al quitar el acceso", () => {
  it("está antes de confirmar, siga o no atendiendo", async () => {
    const { u } = await abrir();
    const hoja = screen.getByRole("dialog", { name: "¿Desactivar a Beto?" });
    for (const opcion of [/Sí, sigue atendiendo/, /No, deja de atender/]) {
      await u.click(await screen.findByRole("radio", { name: opcion }));
      expect(within(hoja).getByText(RECORDATORIO)).toBeInTheDocument();
    }
  });

  it("es idéntico haya o no invitaciones pendientes, sin consultar nada más", async () => {
    const verHoja = async (otras: object[]) => {
      const { backend } = await abrir({ "GET /staff": [{ cuerpo: { staff: [BETO, ...otras] } }] });
      await screen.findByRole("group", { name: "¿Sigue atendiendo?" });
      const hoja = screen.getByRole("dialog");
      // Los `id` de React cambian entre montajes: se compara lo que se lee.
      return { texto: hoja.textContent, consultas: backend.llamadas.map((l) => l.clave).sort() };
    };
    const sin = await verHoja([]);
    cleanup();
    const con = await verHoja([{ ...BETO, id: "u-3", nombre: null, email: "otro@negocio.com", invitacion_pendiente: true }]);
    expect(sin.texto).toContain(RECORDATORIO);
    expect(con).toEqual(sin);
  });
});
