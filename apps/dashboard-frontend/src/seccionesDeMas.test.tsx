import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PaginaProfesionales } from "./paginas/catalogo/PaginaProfesionales";
import { PaginaServicios } from "./paginas/catalogo/PaginaServicios";
import { PaginaStaff } from "./paginas/staff/PaginaStaff";
import { instalarBackend, sesionDe, type RespuestaFalsa } from "./test/falsoBackend";
import { montarPantalla } from "./test/montar";
import { mirarComoQuedo } from "./test/sinSaber";

// Todas las hojas de Servicios, Profesionales, Google Calendar y Equipo se portan igual.

afterEach(() => vi.unstubAllGlobals());

const CORTE = { id: "s-1", name: "Corte", duration_minutes: 30, price: "15000.00", deposit_amount: null, is_active: true };
const ANA = { id: "p-1", name: "Ana", is_active: true, tenant_user_id: null };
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
const calendario = (conectado: boolean): RespuestaFalsa => ({
  cuerpo: { profesional_id: "p-1", conectado, conectado_desde: null, google_configurado: true, puede_conectar: true },
});

interface Caso {
  hoja: string;
  pantalla: ReactElement;
  fila: RegExp;
  abre: string;
  titulo: string;
  confirma: string;
  pedido: string;
  conectado?: boolean;
  /** Dónde queda el foco al salir bien: el nombre del título. */
  destino: string;
}

const CASOS: Caso[] = [
  { hoja: "eliminar servicio", pantalla: <PaginaServicios />, fila: /^Corte/, abre: "Eliminar servicio", titulo: "¿Eliminar Corte?", confirma: "Sí, eliminar", pedido: "DELETE /servicios/s-1", destino: "Servicios" },
  { hoja: "eliminar profesional", pantalla: <PaginaProfesionales />, fila: /^Ana/, abre: "Eliminar profesional", titulo: "¿Eliminar Ana?", confirma: "Sí, eliminar", pedido: "DELETE /profesionales/p-1", destino: "Profesionales" },
  { hoja: "desconectar calendario", pantalla: <PaginaProfesionales />, fila: /^Ana/, abre: "Desconectar", titulo: "¿Desconectar el calendario de Ana?", confirma: "Sí, desconectar", pedido: "DELETE /profesionales/p-1/calendar", conectado: true, destino: "Google Calendar" },
  { hoja: "desactivar persona", pantalla: <PaginaStaff />, fila: /^Beto/, abre: "Desactivar a Beto", titulo: "¿Desactivar a Beto?", confirma: "Sí, desactivar", pedido: "POST /staff/u-2/desactivar", destino: "" },
];

async function montar(caso: Caso, respuestas: RespuestaFalsa[]) {
  const backend = instalarBackend({
    "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2" })],
    "GET /servicios": [{ cuerpo: [CORTE] }],
    "GET /profesionales": [{ cuerpo: [ANA] }],
    "GET /profesionales/p-1/servicios": [{ cuerpo: [] }],
    "GET /profesionales/p-1/turnos-futuros": [{ cuerpo: { total: 0, tope: 20, turnos: [] } }],
    "GET /profesionales/p-1/calendar": [calendario(caso.conectado ?? false), calendario(false)],
    "GET /staff": [{ cuerpo: { staff: [BETO] } }],
    [caso.pedido]: respuestas,
  });
  const u = userEvent.setup();
  montarPantalla(caso.pantalla);
  await u.click(await screen.findByRole("button", { name: caso.fila }));
  const abre = await screen.findByRole("button", { name: caso.abre });
  await u.click(abre);
  // Algunas hojas buscan datos antes de ofrecer la acción.
  await screen.findByRole("button", { name: caso.confirma });
  return { u, abre, backend };
}

const hoja = (caso: Caso) => screen.queryByRole("dialog", { name: caso.titulo });

describe.each(CASOS)("hoja de $hoja", (caso) => {
  it.each(["Escape", "Volver", "el velo"])("se cierra con %s sin pedir nada y el foco vuelve a lo que la abrió", async (salida) => {
    const { u, abre, backend } = await montar(caso, [{ status: 500 }]);
    expect(hoja(caso)).toHaveFocus();
    if (salida === "Escape") await u.keyboard("{Escape}");
    else if (salida === "Volver") await u.click(screen.getByRole("button", { name: "Volver" }));
    else fireEvent.mouseDown(document.querySelector(".ui-velo") as Element);
    expect(hoja(caso)).not.toBeInTheDocument();
    expect(abre).toHaveFocus();
    expect(backend.cuantas(caso.pedido)).toBe(0);
  });

  it("un rechazo se ve en la hoja, con el foco, y no queda al volver a abrirla", async () => {
    const { u, abre } = await montar(caso, [{ status: 403, cuerpo: { detail: "sin_permiso" } }]);
    await u.click(screen.getByRole("button", { name: caso.confirma }));
    const alerta = await screen.findByRole("alert");
    expect(alerta).not.toHaveTextContent("No sabemos");
    expect(alerta).toHaveFocus();
    await u.click(screen.getByRole("button", { name: "Volver" }));
    await u.click(abre);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("sin saber si se hizo, no ofrece repetirlo: deja ver cómo quedó", async () => {
    const { u, backend } = await montar(caso, [{ status: 500 }]);
    await u.click(screen.getByRole("button", { name: caso.confirma }));
    await mirarComoQuedo(u);
    expect(backend.cuantas(caso.pedido)).toBe(1);
  });

  it("mientras confirma lo dice y no se cierra", async () => {
    const { u } = await montar(caso, []);
    vi.mocked(fetch).mockImplementationOnce(() => new Promise<Response>(() => {}));
    await u.click(screen.getByRole("button", { name: caso.confirma }));
    expect(screen.getByRole("button", { name: "Confirmando…" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Volver" })).toBeDisabled();
    await u.keyboard("{Escape}");
    await u.click(screen.getByRole("button", { name: "Volver" }));
    expect(hoja(caso)).toBeInTheDocument();
    expect(document.body).not.toHaveFocus();
  });

  it("al salir bien se cierra y el foco va a un lugar estable", async () => {
    const { u } = await montar(caso, [{ status: caso.pedido.startsWith("DELETE /s") || caso.pedido === "DELETE /profesionales/p-1" ? 204 : 200, cuerpo: {} }]);
    await u.click(screen.getByRole("button", { name: caso.confirma }));
    await waitFor(() => expect(hoja(caso)).not.toBeInTheDocument());
    await waitFor(() =>
      expect(caso.destino === "" ? screen.getByRole("status") : screen.getByRole("heading", { name: caso.destino })).toHaveFocus(),
    );
  });
});
