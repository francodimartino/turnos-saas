import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, retenida, sesionDe, type RespuestaFalsa } from "../../test/falsoBackend";
import { conAncho } from "../../test/medios";
import { montarConSesion } from "../../test/montar";
import { PaginaTurnos } from "./PaginaTurnos";

// Anular el enlace privado de un turno. Todos los datos son inventados.

beforeEach(() => window.localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

const OWNER = sesionDe({ is_owner: true, aal: "aal2" });
const SOLO_VER = sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings"] });
const DIA = "2099-10-08";
const DIA_PASADO = "2020-10-08";

const turno = (dia = DIA, status = "confirmed") => ({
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
  customer_name: "Lucía Inventada",
  service_name: "Corte",
  professional_name: "Ana",
  sin_cliente_identificable: false,
  start_at: `${dia}T13:00:00+00:00`,
  end_at: `${dia}T13:30:00+00:00`,
  status,
});

const detalle = (enUso: boolean): RespuestaFalsa => ({ cuerpo: { notas: null, enlace_en_uso: enUso } });
const ANULADO: RespuestaFalsa = { cuerpo: { enlace_en_uso: false } };
const BOTON = "Anular el enlace del cliente";
const HECHO = "Listo, anulaste el enlace. El próximo mensaje lleva uno nuevo.";

/** La agenda pide varios estados a la vez; los pedidos por aprobar (solo `pending`) y los cambios van aparte, vacíos. */
const soloLaAgenda = (t: ReturnType<typeof turno>) => (_cuerpo: unknown, url: string) => {
  const consulta = new URL(url, "http://x").searchParams;
  const aparte = consulta.has("cambio_pendiente") || consulta.getAll("estado").join() === "pending";
  return { cuerpo: { turnos: aparte ? [] : [t], limite: 200, offset: 0 } };
};

type Rutas = Parameters<typeof instalarBackend>[0];

async function montar({ rutas = {}, sesion = OWNER, dia = DIA, status = "confirmed" }: { rutas?: Rutas; sesion?: RespuestaFalsa; dia?: string; status?: string } = {}) {
  const backend = instalarBackend({
    "GET /auth/sesion": [sesion],
    "GET /profesionales": [{ cuerpo: [{ id: "p-1", name: "Ana", is_active: true, tenant_user_id: null }] }],
    "GET /servicios": [{ cuerpo: [] }],
    "GET /clientes": [{ cuerpo: { clientes: [] } }],
    "GET /profesionales/p-1/servicios": [{ cuerpo: [] }],
    "GET /turnos": soloLaAgenda(turno(dia, status)),
    "GET /turnos/t-1": [detalle(true)],
    "GET /reglas-disponibilidad": [{ cuerpo: [] }],
    "GET /bloqueos-disponibilidad": [{ cuerpo: [] }],
    "GET /packs": [{ cuerpo: { packs: [] } }],
    ...rutas,
  });
  const u = userEvent.setup();
  montarConSesion(<PaginaTurnos />);
  const agenda = await screen.findByRole("region", { name: "Agenda" });
  fireEvent.change(within(agenda).getByLabelText("Fecha"), { target: { value: dia } });
  await u.click(await within(agenda).findByRole("button", { name: /Lucía I\./ }));
  const hoja = await screen.findByRole("dialog", { name: /Turno de/ });
  return { backend, u, hoja };
}

const pregunta = () => screen.getByRole("alertdialog", { name: "¿Anular el enlace de Lucía Inventada?" });

describe("anular el enlace de un turno", () => {
  it("se ofrece debajo del talón, fuera de sus acciones, y pregunta antes con el foco en Volver", async () => {
    const { backend, u, hoja } = await montar();
    const boton = await within(hoja).findByRole("button", { name: BOTON });
    expect(boton.closest("article")).toBeNull();
    await u.click(boton);
    expect(pregunta()).toHaveAccessibleDescription("El enlace que tiene deja de funcionar. El próximo mensaje lleva uno nuevo. No le avisamos.");
    expect(within(pregunta()).getByRole("button", { name: "Volver" })).toHaveFocus();
    await u.click(within(pregunta()).getByRole("button", { name: "Volver" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(boton).toHaveFocus();
    expect(backend.cuantas("POST /turnos/t-1/enlace/anular")).toBe(0);
  });

  it("mientras anula no se repite; al terminar queda el aviso con el foco", async () => {
    const respuesta = retenida();
    const { backend, u, hoja } = await montar({ rutas: { "POST /turnos/t-1/enlace/anular": respuesta.manejador } });
    await u.click(await within(hoja).findByRole("button", { name: BOTON }));
    await u.dblClick(within(pregunta()).getByRole("button", { name: "Sí, anular" }));
    expect(within(pregunta()).getByRole("button", { name: "Anulando…" })).toBeDisabled();
    expect(pregunta()).toContainElement(document.activeElement as HTMLElement);
    await respuesta.responder(ANULADO);
    const aviso = await within(hoja).findByText(HECHO);
    expect(aviso).toHaveFocus();
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(within(hoja).queryByRole("button", { name: BOTON })).toBeNull();
    expect(backend.cuantas("POST /turnos/t-1/enlace/anular")).toBe(1);
  });

  it("si el servidor lo rechaza, dice que el enlace sigue y ofrece reintentar", async () => {
    const { u, hoja } = await montar({
      rutas: {
        "POST /turnos/t-1/enlace/anular": [{ status: 429, cuerpo: { detail: { codigo: "demasiados_pedidos", mensaje: "x" } } }, ANULADO],
      },
    });
    await u.click(await within(hoja).findByRole("button", { name: BOTON }));
    await u.click(within(pregunta()).getByRole("button", { name: "Sí, anular" }));
    expect(await within(pregunta()).findByRole("alert")).toHaveTextContent("No pudimos anularlo. El enlace sigue funcionando.");
    await u.click(within(pregunta()).getByRole("button", { name: "Reintentar" }));
    expect(await within(hoja).findByText(HECHO)).toBeInTheDocument();
  });

  it("si no se sabe qué pasó no ofrece repetir: muestra cómo quedó", async () => {
    const { u, hoja } = await montar({
      rutas: {
        "GET /turnos/t-1": [detalle(true), detalle(false)],
        "POST /turnos/t-1/enlace/anular": () => Promise.reject(new TypeError("sin red")),
      },
    });
    await u.click(await within(hoja).findByRole("button", { name: BOTON }));
    await u.click(within(pregunta()).getByRole("button", { name: "Sí, anular" }));
    const duda = await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." });
    await u.click(within(duda).getByRole("button", { name: "Ver cómo quedó" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(within(hoja).queryByRole("button", { name: BOTON })).toBeNull();
    expect(document.body).not.toHaveFocus();
  });

  it.each([
    ["sin un enlace en uso", { rutas: { "GET /turnos/t-1": [detalle(false)] } }],
    ["sin permiso para gestionar turnos", { sesion: SOLO_VER }],
    ["en un turno que ya empezó", { dia: DIA_PASADO }],
    ["en un turno cancelado", { status: "cancelled" }],
  ])("no se ofrece %s", async (_caso, opciones) => {
    const { backend, hoja } = await montar(opciones);
    await waitFor(() => expect(backend.cuantas("GET /turnos/t-1")).toBeGreaterThan(0));
    expect(within(hoja).queryByRole("button", { name: BOTON })).toBeNull();
  });

  it("al cerrar un mensaje preparado vuelve a mirar si hay un enlace en uso", async () => {
    const { backend, u, hoja } = await montar({
      rutas: {
        "GET /turnos/t-1": [detalle(false), detalle(true)],
        "POST /mensajes/borradores/recordatorio": [{ cuerpo: { customer_phone: "+5491155500101", texto: "Hola inventada." } }],
      },
    });
    await u.click(within(hoja).getByRole("button", { name: "Mandar recordatorio" }));
    await screen.findByRole("button", { name: "Abrir WhatsApp" });
    const mensajes = screen.getAllByRole("dialog").at(-1)!;
    await u.click(within(mensajes).getByRole("button", { name: "Cerrar" }));
    expect(await within(hoja).findByRole("button", { name: BOTON })).toBeInTheDocument();
    expect(backend.cuantas("GET /turnos/t-1")).toBe(2);
  });

  it("en computadora aparece en el panel del talón", async () => {
    conAncho(1366);
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [{ id: "p-1", name: "Ana", is_active: true, tenant_user_id: null }] }],
      "GET /servicios": [{ cuerpo: [] }],
      "GET /clientes": [{ cuerpo: { clientes: [] } }],
      "GET /profesionales/p-1/servicios": [{ cuerpo: [] }],
      "GET /turnos": soloLaAgenda(turno()),
      "GET /turnos/t-1": [detalle(true)],
      "GET /reglas-disponibilidad": [{ cuerpo: [] }],
      "GET /bloqueos-disponibilidad": [{ cuerpo: [] }],
      "GET /packs": [{ cuerpo: { packs: [] } }],
    });
    montarConSesion(<PaginaTurnos />);
    const agenda = await screen.findByRole("region", { name: "Agenda" });
    fireEvent.change(within(agenda).getByLabelText("Fecha"), { target: { value: DIA } });
    fireEvent.click(await within(agenda).findByRole("button", { name: /Lucía I\./ }));
    const panel = await within(agenda).findByRole("complementary", { name: "El talón que tocaste" });
    expect(await within(panel).findByRole("button", { name: BOTON })).toBeInTheDocument();
    expect(backend.cuantas("GET /turnos/t-1")).toBe(1);
  });
});
