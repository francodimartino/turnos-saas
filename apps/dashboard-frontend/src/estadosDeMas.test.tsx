import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PaginaProfesionales } from "./paginas/catalogo/PaginaProfesionales";
import { PaginaServicios } from "./paginas/catalogo/PaginaServicios";
import { PaginaStaff } from "./paginas/staff/PaginaStaff";
import { instalarBackend, sesionDe, type ManejadorFalso, type RespuestaFalsa } from "./test/falsoBackend";
import { montarPantalla } from "./test/montar";

// Cargando, sin permiso, error de carga y reintento de cada cosa que se pide en Servicios, Profesionales, "Qué hace",
// Google Calendar y Equipo.

afterEach(() => vi.unstubAllGlobals());

const ANA = { id: "p-1", name: "Ana", is_active: true, tenant_user_id: null };
const SIN_PERMISO = "Esta parte la maneja quien administra el negocio.";

interface Caso {
  parte: string;
  pantalla: ReactElement;
  /** El pedido cuya respuesta se prueba. */
  pedido: string;
  que: string;
  /** Título al que va el foco al reintentar. */
  titulo: string;
  /** La parte está dentro de la ficha de Ana. */
  enFicha: boolean;
  bien: RespuestaFalsa;
  cargado: string;
}

const CASOS: Caso[] = [
  { parte: "Servicios", pantalla: <PaginaServicios />, pedido: "GET /servicios", que: "los servicios", titulo: "Servicios", enFicha: false, bien: { cuerpo: [] }, cargado: "Cargá tu primer servicio." },
  { parte: "Profesionales", pantalla: <PaginaProfesionales />, pedido: "GET /profesionales", que: "los profesionales", titulo: "Profesionales", enFicha: false, bien: { cuerpo: [] }, cargado: "Sumá a quien atiende." },
  { parte: "Equipo", pantalla: <PaginaStaff />, pedido: "GET /staff", que: "el equipo", titulo: "Equipo", enFicha: false, bien: { cuerpo: { staff: [] } }, cargado: "Por ahora estás solo vos." },
  { parte: "Qué hace", pantalla: <PaginaProfesionales />, pedido: "GET /profesionales/p-1/servicios", que: "los servicios", titulo: "Qué hace", enFicha: true, bien: { cuerpo: [] }, cargado: "Primero cargá servicios en la sección Servicios." },
  { parte: "Google Calendar", pantalla: <PaginaProfesionales />, pedido: "GET /profesionales/p-1/calendar", que: "el calendario", titulo: "Google Calendar", enFicha: true, bien: { cuerpo: { profesional_id: "p-1", conectado: false, conectado_desde: null, google_configurado: true, puede_conectar: true } }, cargado: "No está conectado." },
];

async function montar(caso: Caso, respuesta: ManejadorFalso | RespuestaFalsa[]) {
  const backend = instalarBackend({
    "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2" })],
    "GET /profesionales": [{ cuerpo: [ANA] }],
    "GET /servicios": [{ cuerpo: [] }],
    "GET /profesionales/p-1/servicios": [{ cuerpo: [] }],
    "GET /profesionales/p-1/calendar": [{ cuerpo: { profesional_id: "p-1", conectado: true, conectado_desde: null, google_configurado: true, puede_conectar: true } }],
    [caso.pedido]: respuesta,
  });
  const u = userEvent.setup();
  montarPantalla(caso.pantalla);
  if (caso.enFicha) await u.click(await screen.findByRole("button", { name: /^Ana/ }));
  // La parte de la ficha se mira sola: las otras tarjetas tienen sus propios estados.
  const parte = async () => {
    if (!caso.enFicha) return within(document.body);
    const titulo = await screen.findByRole("heading", { name: caso.titulo });
    return within(titulo.parentElement as HTMLElement);
  };
  return { u, backend, parte: await parte() };
}

describe.each(CASOS)("$parte", (caso) => {
  it("cargando: aria-busy, texto para lectores y bloques a los 300 ms, sin anunciar errores", async () => {
    const { parte } = await montar(caso, () => new Promise<never>(() => {}));
    const cargando = await parte.findByRole("status");
    expect(cargando).toHaveAttribute("aria-busy", "true");
    expect(cargando).toHaveTextContent("Cargando…");
    await waitFor(() => expect(cargando.querySelectorAll('.lista-bloque[aria-hidden="true"]')).toHaveLength(3));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("un 403 no es un error: la parte es de quien administra", async () => {
    const { backend, parte } = await montar(caso, [{ status: 403 }]);
    // Primero la sesión (antes de ella nada tiene permiso) y recién después el rechazo.
    await waitFor(() => expect(backend.cuantas(caso.pedido)).toBe(1));
    expect(await parte.findByText(SIN_PERMISO)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reintentar" })).not.toBeInTheDocument();
  });

  it.each([
    ["sin conexión", () => Promise.reject(new TypeError("red"))],
    ["un 500", () => ({ status: 500 })],
    ["un 429", () => ({ status: 429 })],
  ])("error de carga por %s: el texto del diseño y Reintentar, que deja el foco en el título", async (_caso, falla) => {
    let veces = 0;
    const { u, parte } = await montar(caso, () => (veces++ === 0 ? falla() : caso.bien));
    const alerta = await parte.findByRole("alert");
    expect(alerta).toHaveTextContent(`Algo se trabó.No pudimos cargar ${caso.que}. Tus turnos siguen guardados.`);
    await u.click(parte.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByText(caso.cargado)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: caso.titulo })).toHaveFocus();
  });
});
