import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, retenida, sesionDe } from "../../test/falsoBackend";
import { montarPantalla } from "../../test/montar";
import { PaginaProfesionales } from "../catalogo/PaginaProfesionales";

const { irAUrlExterna } = vi.hoisted(() => ({ irAUrlExterna: vi.fn() }));
vi.mock("../../compartido/navegacion", async (original) => ({
  ...(await original<typeof import("../../compartido/navegacion")>()),
  irAUrlExterna,
}));

afterEach(() => {
  vi.unstubAllGlobals();
  irAUrlExterna.mockReset();
});

const ANA = { id: "p-1", name: "Ana", is_active: true, tenant_user_id: null };
const OWNER = sesionDe({ is_owner: true, aal: "aal2" });
const SERVICIOS = { "GET /servicios": [{ cuerpo: [] }], "GET /profesionales/p-1/servicios": [{ cuerpo: [] }] };
const URL_GOOGLE = "https://accounts.google.com/o/oauth2/v2/auth?client_id=x";
const ESTADO = (conectado: boolean, configurado = true, puedeConectar = true) => ({
  cuerpo: {
    profesional_id: "p-1",
    conectado,
    conectado_desde: conectado ? "2026-03-01T15:00:00Z" : null,
    google_configurado: configurado,
    puede_conectar: puedeConectar,
  },
});

describe("Google Calendar de un profesional", () => {
  it("conectar pide la URL al backend y lleva al navegador a Google", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      ...SERVICIOS,
      "GET /profesionales/p-1/calendar": [ESTADO(false)],
      "POST /profesionales/p-1/calendar/conexion": () => ({ cuerpo: { url: URL_GOOGLE } }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: /^Ana/ }));
    expect(await screen.findByText("No está conectado.")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Conectar" }));
    expect(screen.getByRole("dialog", { name: "Vas a ir a Google para dar el permiso." })).toBeInTheDocument();
    expect(backend.cuantas("POST /profesionales/p-1/calendar/conexion")).toBe(0);
    await u.click(screen.getByRole("button", { name: "Seguir" }));
    await waitFor(() => expect(irAUrlExterna).toHaveBeenCalledWith(URL_GOOGLE));
    expect(backend.cuantas("POST /profesionales/p-1/calendar/conexion")).toBe(1);
  });

  it("no sigue una URL que no sea https", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      ...SERVICIOS,
      "GET /profesionales/p-1/calendar": [ESTADO(false)],
      "POST /profesionales/p-1/calendar/conexion": () => ({ cuerpo: { url: "javascript:alert(1)" } }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: /^Ana/ }));
    await u.click(await screen.findByRole("button", { name: "Conectar" }));
    await u.click(screen.getByRole("button", { name: "Seguir" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/inválida/);
    expect(irAUrlExterna).not.toHaveBeenCalled();
  });

  it("conectado muestra desde cuándo y desconectar pide confirmación", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      ...SERVICIOS,
      "GET /profesionales/p-1/calendar": [ESTADO(true), ESTADO(false)],
      "DELETE /profesionales/p-1/calendar": () => ({ cuerpo: { conectado: false, habia_conexion: true } }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: /^Ana/ }));
    expect(await screen.findByText("Conectado desde el 1 de marzo.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Conectar" })).not.toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Desconectar" }));
    expect(backend.cuantas("DELETE /profesionales/p-1/calendar")).toBe(0);
    const hoja = screen.getByRole("dialog", { name: "¿Desconectar el calendario de Ana?" });
    expect(hoja).toHaveTextContent("Se deja de sincronizar. Los turnos de Agendemos no se borran.");
    await u.click(screen.getByRole("button", { name: "Sí, desconectar" }));
    expect(await screen.findByText("No está conectado.")).toBeInTheDocument();
    expect(backend.cuantas("DELETE /profesionales/p-1/calendar")).toBe(1);
  });

  it("si Google no está configurado, avisa y no deja conectar", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      ...SERVICIOS,
      "GET /profesionales/p-1/calendar": [ESTADO(false, false)],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: /^Ana/ }));
    expect(await screen.findByText(/todavía no está disponible/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Conectar" })).toBeDisabled();
  });

  it("quien no es owner ni el propio profesional no ve el botón de conectar y se le explica", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      ...SERVICIOS,
      "GET /profesionales/p-1/calendar": [ESTADO(false, true, false)],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: /^Ana/ }));
    expect(await screen.findByText("Solo puede conectarlo quien tenga permiso. Pedíselo a quien administra el negocio.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Conectar" })).not.toBeInTheDocument();
  });

  it("un 403 del backend se muestra como mensaje", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      ...SERVICIOS,
      "GET /profesionales/p-1/calendar": [ESTADO(false)],
      "POST /profesionales/p-1/calendar/conexion": () => ({
        status: 403,
        cuerpo: { detail: { codigo: "permiso_insuficiente", mensaje: "Falta permiso" } },
      }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: /^Ana/ }));
    await u.click(await screen.findByRole("button", { name: "Conectar" }));
    await u.click(screen.getByRole("button", { name: "Seguir" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Falta permiso");
  });

  it("la vuelta de Google con éxito abre el panel del profesional y confirma la conexión", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      ...SERVICIOS,
      "GET /profesionales/p-1/calendar": [ESTADO(true)],
    });
    montarPantalla(<PaginaProfesionales />, "/profesionales?google_calendar=ok&profesional=p-1");
    expect(await screen.findByText("Listo, quedó conectado.")).toBeInTheDocument();
    const panel = await screen.findByRole("region", { name: "Google Calendar de Ana" });
    expect(await within(panel).findByText(/Conectado desde/)).toBeInTheDocument();
  });

  it("la vuelta de Google con error muestra un mensaje claro y se puede cerrar", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA] }],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />, "/profesionales?google_calendar=cancelado");
    expect(await screen.findByRole("alert")).toHaveTextContent("No se conectó. Probá de nuevo.");
    await u.click(screen.getByRole("button", { name: "Cerrar aviso" }));
    expect(screen.queryByText("No se conectó. Probá de nuevo.")).not.toBeInTheDocument();
  });

  it("un resultado desconocido cae en un mensaje genérico", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /profesionales": [{ cuerpo: [ANA] }] });
    montarPantalla(<PaginaProfesionales />, "/profesionales?google_calendar=rarisimo");
    expect(await screen.findByRole("alert")).toHaveTextContent("No se conectó. Probá de nuevo.");
  });

  it("con cambios sin guardar pregunta antes de ir a Google y, al salir igual, los descarta", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      ...SERVICIOS,
      "GET /profesionales/p-1/calendar": [ESTADO(false)],
      "POST /profesionales/p-1/calendar/conexion": () => ({ cuerpo: { url: URL_GOOGLE } }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: /^Ana/ }));
    await waitFor(() => expect(screen.getByLabelText("Nombre")).toBeEnabled());
    await u.type(screen.getByLabelText("Nombre"), " María");
    await u.click(await screen.findByRole("button", { name: "Conectar" }));
    await u.click(screen.getByRole("button", { name: "Seguir" }));
    expect(screen.getByRole("alertdialog", { name: "Tenés cambios sin guardar." })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Seguir editando" })).toHaveFocus();
    expect(irAUrlExterna).not.toHaveBeenCalled();
    await u.click(screen.getByRole("button", { name: "Salir igual" }));
    await waitFor(() => expect(irAUrlExterna).toHaveBeenCalledWith(URL_GOOGLE));
    expect(screen.getByLabelText("Nombre")).toHaveValue("Ana");
  });

  it("el aviso de la vuelta no se ve en otro profesional", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA, { ...ANA, id: "p-2", name: "Beto" }] }],
      ...SERVICIOS,
      "GET /profesionales/p-2/servicios": [{ cuerpo: [] }],
      "GET /profesionales/p-1/calendar": [ESTADO(true)],
      "GET /profesionales/p-2/calendar": [ESTADO(false)],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />, "/profesionales?google_calendar=ok&profesional=p-1");
    expect(await screen.findByText("Listo, quedó conectado.")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Volver a Profesionales" }));
    expect(screen.getByRole("button", { name: /^Ana/ })).toHaveFocus();
    expect(screen.queryByText("Listo, quedó conectado.")).not.toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: /^Beto/ }));
    expect(await screen.findByText("No está conectado.")).toBeInTheDocument();
    expect(screen.queryByText("Listo, quedó conectado.")).not.toBeInTheDocument();
  });

  it.each([
    ["sin conexión", () => Promise.reject(new TypeError("red"))],
    ["un 500", () => ({ status: 500 })],
  ])("conectar falla por %s: no se conectó, con el foco en el aviso", async (_caso, respuesta) => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      ...SERVICIOS,
      "GET /profesionales/p-1/calendar": [ESTADO(false)],
      "POST /profesionales/p-1/calendar/conexion": respuesta,
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: /^Ana/ }));
    await u.click(await screen.findByRole("button", { name: "Conectar" }));
    await u.click(screen.getByRole("button", { name: "Seguir" }));
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("No se conectó. Probá de nuevo.");
    expect(alerta).toHaveFocus();
  });

  it("si el estado no carga, lo dice y se puede reintentar", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      ...SERVICIOS,
      "GET /profesionales/p-1/calendar": [{ status: 500 }, ESTADO(false)],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: /^Ana/ }));
    expect(await screen.findByText("No pudimos cargar el calendario. Tus turnos siguen guardados.")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByText("No está conectado.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Google Calendar" })).toHaveFocus();
  });

  it("si se sale de la ficha antes de que llegue la dirección, no lleva a Google", async () => {
    const lenta = retenida();
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      ...SERVICIOS,
      "GET /profesionales/p-1/calendar": [ESTADO(false)],
      "POST /profesionales/p-1/calendar/conexion": lenta.manejador,
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: /^Ana/ }));
    await u.click(await screen.findByRole("button", { name: "Conectar" }));
    await u.click(screen.getByRole("button", { name: "Seguir" }));
    await u.click(screen.getByRole("button", { name: "Volver a Profesionales" }));
    await lenta.responder({ cuerpo: { url: URL_GOOGLE } });
    expect(irAUrlExterna).not.toHaveBeenCalled();
  });

  it("mientras pide la dirección el botón dice Confirmando… y no se puede tocar", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      ...SERVICIOS,
      "GET /profesionales/p-1/calendar": [ESTADO(false)],
      "POST /profesionales/p-1/calendar/conexion": () => new Promise<never>(() => {}),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: /^Ana/ }));
    await u.click(await screen.findByRole("button", { name: "Conectar" }));
    expect(screen.getByRole("button", { name: "Volver" })).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Seguir" }));
    expect(screen.getByRole("button", { name: "Confirmando…" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Conectar" })).not.toBeInTheDocument();
  });

  it.each([
    ["ok", "status", "Listo, quedó conectado."],
    ["state_invalido", "alert", "No se conectó. Probá de nuevo."],
    ["cancelado", "alert", "No se conectó. Probá de nuevo."],
    ["google_rechazo", "alert", "No se conectó. Probá de nuevo."],
    ["google_no_disponible", "alert", "No se conectó. Probá de nuevo."],
    ["sin_permiso", "alert", "No tenés permiso para conectar el calendario de ese profesional."],
    ["profesional_invalido", "alert", "Ese profesional no existe o está inactivo."],
    ["calendar_no_configurado", "alert", "La conexión con Google Calendar todavía no está disponible. Avisá a soporte."],
  ])("la vuelta con %s se anuncia como %s con su texto", async (resultado, rol, texto) => {
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /profesionales": [{ cuerpo: [] }] });
    montarPantalla(<PaginaProfesionales />, `/profesionales?google_calendar=${resultado}`);
    expect(await screen.findByText(texto)).toHaveAttribute("role", rol);
  });

  it("los textos completos de dirección inválida, no disponible y conectado sin fecha", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      ...SERVICIOS,
      "GET /profesionales/p-1/calendar": [ESTADO(false)],
      "POST /profesionales/p-1/calendar/conexion": () => ({ cuerpo: { url: "http://google.example" } }),
    });
    const u = userEvent.setup();
    const primera = montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: /^Ana/ }));
    await u.click(await screen.findByRole("button", { name: "Conectar" }));
    await u.click(screen.getByRole("button", { name: "Seguir" }));
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("El servidor devolvió una dirección de conexión inválida. Avisá a soporte.");
    await waitFor(() => expect(alerta).toHaveFocus());
    expect(screen.getByRole("button", { name: "Conectar" })).toBeEnabled();
    primera.unmount();

    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      ...SERVICIOS,
      "GET /profesionales/p-1/calendar": [ESTADO(false, false)],
    });
    const segunda = montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: /^Ana/ }));
    expect(
      await screen.findByText(
        "La conexión con Google Calendar todavía no está disponible para este local. Avisá a soporte para que la active.",
      ),
    ).toBeInTheDocument();
    segunda.unmount();

    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      ...SERVICIOS,
      "GET /profesionales/p-1/calendar": [{ cuerpo: { ...ESTADO(true).cuerpo, conectado_desde: null } }],
    });
    montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: /^Ana/ }));
    expect(await screen.findByText("Conectado.")).toBeInTheDocument();
  });
});

describe("cambiar la cuenta de Google de un profesional conectado", () => {
  const CONEXION = "POST /profesionales/p-1/calendar/conexion";
  const DESCONECTAR = "DELETE /profesionales/p-1/calendar";

  async function abrir(
    estado = ESTADO(true),
    ruta?: string,
    conexion: () => Promise<{ cuerpo: unknown }> = async () => ({ cuerpo: { url: URL_GOOGLE } }),
  ) {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      ...SERVICIOS,
      "GET /profesionales/p-1/calendar": [estado],
      [CONEXION]: conexion,
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />, ruta);
    if (!ruta) await u.click(await screen.findByRole("button", { name: /^Ana/ }));
    const panel = await screen.findByRole("region", { name: "Google Calendar de Ana" });
    await within(panel).findByText("Conectado desde el 1 de marzo.");
    return { u, backend, panel };
  }

  it("lleva a Google sin desconectar antes", async () => {
    const { u, backend } = await abrir();
    await u.click(screen.getByRole("button", { name: "Cambiar de cuenta" }));
    expect(screen.getByRole("dialog", { name: "Vas a ir a Google para dar el permiso." })).toBeInTheDocument();
    expect(backend.cuantas(CONEXION)).toBe(0);
    await u.click(screen.getByRole("button", { name: "Seguir" }));
    await waitFor(() => expect(irAUrlExterna).toHaveBeenCalledWith(URL_GOOGLE));
    expect(backend.cuantas(DESCONECTAR)).toBe(0);
  });

  it("mientras pide la dirección de Google no deja desconectar", async () => {
    const { u, panel } = await abrir(ESTADO(true), undefined, () => new Promise<never>(() => {}));
    await u.click(screen.getByRole("button", { name: "Cambiar de cuenta" }));
    await u.click(screen.getByRole("button", { name: "Seguir" }));
    expect(within(panel).getByRole("button", { name: "Confirmando…" })).toBeDisabled();
    expect(within(panel).getByRole("button", { name: "Desconectar" })).toBeDisabled();
  });

  it("'Volver' no pide nada y la conexión sigue", async () => {
    const { u, backend, panel } = await abrir();
    await u.click(screen.getByRole("button", { name: "Cambiar de cuenta" }));
    await u.click(screen.getByRole("button", { name: "Volver" }));
    expect(backend.cuantas(CONEXION)).toBe(0);
    expect(panel).toHaveTextContent("Conectado desde el 1 de marzo.");
  });

  it("si no se puede pedir la dirección lo dice y la conexión sigue", async () => {
    const { u, backend, panel } = await abrir();
    instalarBackend({ "GET /auth/sesion": [OWNER], [CONEXION]: () => ({ status: 500 }) });
    await u.click(screen.getByRole("button", { name: "Cambiar de cuenta" }));
    await u.click(screen.getByRole("button", { name: "Seguir" }));
    expect(await within(panel).findByRole("alert")).toHaveTextContent("No se conectó. Probá de nuevo.");
    expect(panel).toHaveTextContent("Conectado desde el 1 de marzo.");
    expect(within(panel).getByRole("button", { name: "Cambiar de cuenta" })).toBeEnabled();
    expect(backend.cuantas(DESCONECTAR)).toBe(0);
  });

  it("al volver de Google confirma la conexión sin decir que cambió la cuenta, y se puede cambiar otra vez", async () => {
    const { panel } = await abrir(ESTADO(true), "/profesionales?google_calendar=ok&profesional=p-1");
    expect(within(panel).getByRole("status")).toHaveTextContent("Listo, quedó conectado.");
    expect(panel).not.toHaveTextContent(/cambi(ó|aste|ada)/i);
    expect(within(panel).getByRole("button", { name: "Cambiar de cuenta" })).toBeEnabled();
  });

  it("quien no puede conectar ese perfil no lo ve y conserva 'Desconectar'", async () => {
    const { panel } = await abrir(ESTADO(true, true, false));
    expect(within(panel).queryByRole("button", { name: "Cambiar de cuenta" })).not.toBeInTheDocument();
    expect(within(panel).getByRole("button", { name: "Desconectar" })).toBeEnabled();
  });

  it("si Google no está configurado, avisa y no deja cambiar", async () => {
    const { panel } = await abrir(ESTADO(true, false));
    expect(panel).toHaveTextContent("todavía no está disponible para este local");
    expect(within(panel).getByRole("button", { name: "Cambiar de cuenta" })).toBeDisabled();
    expect(within(panel).getByRole("button", { name: "Desconectar" })).toBeEnabled();
  });
});
