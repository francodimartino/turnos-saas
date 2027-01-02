import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mirarComoQuedo } from "../../test/sinSaber";
import { instalarBackend, retenida, sesionDe } from "../../test/falsoBackend";
import { montarPantalla } from "../../test/montar";
import { CATALOGO_PERMISOS } from "./catalogoPermisos";
import { PaginaStaff } from "./PaginaStaff";

afterEach(() => vi.unstubAllGlobals());

const OWNER = sesionDe({ is_owner: true, aal: "aal2" });
const GESTOR = sesionDe({ is_owner: false, aal: "aal1", permisos: ["manage_staff"] });
const YO = {
  id: "u-1",
  nombre: "Ana Pérez",
  email: "ana@negocio.com",
  is_owner: true,
  is_active: true,
  es_yo: true,
  created_at: "2026-01-01T10:00:00Z",
  permission_keys: [],
};
const BETO = {
  id: "u-2",
  nombre: "Beto Gómez",
  email: "beto@negocio.com",
  is_owner: false,
  is_active: true,
  es_yo: false,
  created_at: "2026-01-02T10:00:00Z",
  permission_keys: ["view_bookings"],
};
const CARLA = { ...BETO, id: "u-3", nombre: "Carla Ruiz", email: "carla@negocio.com", is_active: false, permission_keys: [] };
const STAFF = (...staff: unknown[]) => ({ cuerpo: { staff } });

describe("catálogo de permisos", () => {
  it("tiene los 7 permisos de ARCHITECTURE §2.4, cada uno con descripción en español", () => {
    expect(CATALOGO_PERMISOS.map((p) => p.clave).sort()).toEqual(
      [
        "approve_bookings",
        "delete_customers",
        "edit_prices",
        "manage_customers",
        "manage_schedule",
        "manage_staff",
        "view_bookings",
      ].sort(),
    );
    // Lista fija = seed vigente de permission_catalog (migraciones 20260101000100 + 20260103000600, menos view_reports,
    // retirado en 20260103001900). Si el catálogo real cambia, actualizar acá y en catalogoPermisos.ts a la vez.
    expect(CATALOGO_PERMISOS.map((p) => p.clave)).not.toContain("view_reports");
    expect(CATALOGO_PERMISOS.every((p) => p.descripcion.length > 10 && p.etiqueta.length > 0)).toBe(true);
  });
});

const abrir = async (u: ReturnType<typeof userEvent.setup>, nombre: RegExp | string) =>
  u.click(await screen.findByRole("button", { name: typeof nombre === "string" ? new RegExp(`^${nombre}`) : nombre }));
const volver = (u: ReturnType<typeof userEvent.setup>) => u.click(screen.getByRole("button", { name: "Volver a Equipo" }));

describe("PaginaStaff", () => {
  it("el último owner no se puede desactivar: se muestra el 409", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /staff": [STAFF(YO, BETO)],
      "POST /staff/u-1/desactivar": () => ({
        status: 409,
        cuerpo: {
          detail: {
            codigo: "ultimo_owner",
            mensaje: "No se puede desactivar al último owner activo del local. Antes hacé owner a otra persona.",
          },
        },
      }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await abrir(u, "Ana Pérez");
    await u.click(screen.getByRole("button", { name: "Desactivar a Ana Pérez" }));
    await u.click(await screen.findByRole("button", { name: "Sí, desactivar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/último owner/);
    expect(backend.cuantas("POST /staff/u-1/desactivar")).toBe(1);
    expect(backend.cuantas("GET /staff")).toBe(1);
  });

  it("marca la invitación pendiente por el dato del servidor, aunque ya tenga nombre, y no ofrece hacerla owner", async () => {
    const pendiente = { ...BETO, invitacion_pendiente: true };
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /staff": [STAFF(YO, pendiente)] });
    montarPantalla(<PaginaStaff />);
    expect(await screen.findByText("Staff · invitación pendiente")).toBeInTheDocument();
    expect(screen.getAllByText(/invitación pendiente/)).toHaveLength(1);
    await abrir(userEvent.setup(), "Beto Gómez");
    expect(screen.queryByRole("button", { name: "Hacer owner a Beto Gómez" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Desactivar a Beto Gómez" })).toBeInTheDocument();
  });

  it("sin nombre pero sin invitación pendiente no muestra la etiqueta", async () => {
    const sinNombre = { ...BETO, nombre: null, invitacion_pendiente: false };
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /staff": [STAFF(YO, sinNombre)] });
    montarPantalla(<PaginaStaff />);
    await screen.findByText("beto@negocio.com");
    expect(screen.queryByText(/invitación pendiente/)).not.toBeInTheDocument();
  });

  it("desactiva con confirmación y reactiva, y recarga la lista", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /staff": [
        STAFF(YO, BETO, CARLA),
        STAFF(YO, { ...BETO, is_active: false }, CARLA),
        STAFF(YO, { ...BETO, is_active: false }, { ...CARLA, is_active: true, invitacion_pendiente: true }),
      ],
      "POST /staff/u-2/desactivar": () => ({ cuerpo: { id: "u-2", is_owner: false, is_active: false } }),
      "POST /staff/u-3/reactivar": () => ({ cuerpo: { id: "u-3", is_owner: false, is_active: true } }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await abrir(u, "Beto Gómez");
    await u.click(screen.getByRole("button", { name: "Desactivar a Beto Gómez" }));
    expect(screen.getByRole("dialog", { name: "¿Desactivar a Beto Gómez?" })).toHaveTextContent(
      "No va a poder entrar al panel. Lo que hizo queda guardado.",
    );
    expect(backend.cuantas("POST /staff/u-2/desactivar")).toBe(0);
    await u.click(await screen.findByRole("button", { name: "Sí, desactivar" }));
    expect(await screen.findByText("Beto Gómez fue desactivada.")).toHaveFocus();
    await volver(u);
    await abrir(u, "Carla Ruiz");
    expect(screen.queryByText("Beto Gómez fue desactivada.")).not.toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Reactivar a Carla Ruiz" }));
    await waitFor(() => expect(backend.cuantas("POST /staff/u-3/reactivar")).toBe(1));
    // No vuelve de una: queda como invitación pendiente hasta que acepte.
    expect(await screen.findByText("Invitación enviada.")).toHaveFocus();
    expect(screen.getByText("Invitación pendiente.")).toBeInTheDocument();
    expect(screen.queryByText(/fue reactivada/)).not.toBeInTheDocument();
  });

  it("invitar: manda email y permisos elegidos, y avisa", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /staff": [STAFF(YO)],
      "POST /staff/invitaciones": () => ({ status: 201, cuerpo: { tenant_user_id: "u-9", creado: true } }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await u.click(await screen.findByRole("button", { name: "Invitar a una persona" }));
    await u.type(screen.getByLabelText("Nombre completo"), "  Nora Díaz ");
    await u.type(screen.getByLabelText("Email de la persona"), "nuevo@negocio.com");
    await u.click(screen.getByRole("switch", { name: "Gestionar clientes" }));
    await u.click(screen.getByRole("button", { name: "Enviar invitación" }));
    expect(await screen.findByText(/Invitación enviada/)).toBeInTheDocument();
    expect(backend.llamadas.find((l) => l.clave === "POST /staff/invitaciones")?.cuerpo).toEqual({
      email: "nuevo@negocio.com",
      nombre: "Nora Díaz",
      permission_keys: ["view_bookings", "manage_customers"],
    });
  });

  it("invitar valida el email sin llamar al backend", async () => {
    const backend = instalarBackend({ "GET /auth/sesion": [OWNER], "GET /staff": [STAFF(YO)] });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await u.click(await screen.findByRole("button", { name: "Invitar a una persona" }));
    await u.type(screen.getByLabelText("Nombre completo"), "Nora Díaz");
    await u.type(screen.getByLabelText("Email de la persona"), "no-es-email");
    await u.click(screen.getByRole("button", { name: "Enviar invitación" }));
    expect(screen.getByLabelText("Email de la persona")).toHaveAccessibleDescription(/email válido/);
    expect(backend.cuantas("POST /staff/invitaciones")).toBe(0);
  });

  it("invitar exige el nombre completo sin llamar al backend", async () => {
    const backend = instalarBackend({ "GET /auth/sesion": [OWNER], "GET /staff": [STAFF(YO)] });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await u.click(await screen.findByRole("button", { name: "Invitar a una persona" }));
    await u.type(screen.getByLabelText("Nombre completo"), "   ");
    await u.type(screen.getByLabelText("Email de la persona"), "nuevo@negocio.com");
    await u.click(screen.getByRole("button", { name: "Enviar invitación" }));
    expect(screen.getByLabelText("Nombre completo")).toHaveAccessibleDescription(/nombre completo/);
    expect(backend.cuantas("POST /staff/invitaciones")).toBe(0);
  });

  it("un 422 nombre_invalido se muestra junto al campo del nombre", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /staff": [STAFF(YO)],
      "POST /staff/invitaciones": () => ({
        status: 422,
        cuerpo: { detail: { codigo: "nombre_invalido", mensaje: "Nombre inválido: máximo 120 caracteres" } },
      }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await u.click(await screen.findByRole("button", { name: "Invitar a una persona" }));
    await u.type(screen.getByLabelText("Nombre completo"), "Nora");
    await u.type(screen.getByLabelText("Email de la persona"), "nuevo@negocio.com");
    await u.click(screen.getByRole("button", { name: "Enviar invitación" }));
    await waitFor(() => expect(screen.getByLabelText("Nombre completo")).toHaveAccessibleDescription(/máximo 120/));
  });

  it("la fila muestra nombre y rol, las desactivadas van al final y la ficha, el email", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /staff": [STAFF(CARLA, YO, { ...BETO, nombre: null, email: "pendiente@negocio.com", invitacion_pendiente: true })],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await screen.findByText("Ana Pérez (vos)");
    expect([...document.querySelectorAll(".lista-fila")].map((f) => f.textContent)).toEqual([
      "Ana Pérez (vos)Owner›",
      "pendiente@negocio.comStaff · invitación pendiente›",
      "Carla RuizStaff · desactivada›",
    ]);
    await abrir(u, "Ana Pérez");
    expect(screen.getByRole("heading", { name: "Ana Pérez" })).toHaveFocus();
    expect(screen.getByText("ana@negocio.com")).toBeInTheDocument();
    expect(screen.getByText("Todos (es owner)")).toBeInTheDocument();
  });

  it("invitaciones no configuradas (503) se explican en el formulario", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /staff": [STAFF(YO)],
      "POST /staff/invitaciones": () => ({
        status: 503,
        cuerpo: {
          detail: {
            codigo: "invitaciones_no_configuradas",
            mensaje: "No se pueden enviar invitaciones por ahora. Avisá a soporte.",
          },
        },
      }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await u.click(await screen.findByRole("button", { name: "Invitar a una persona" }));
    await u.type(screen.getByLabelText("Nombre completo"), "Nora Díaz");
    await u.type(screen.getByLabelText("Email de la persona"), "nuevo@negocio.com");
    await u.click(screen.getByRole("button", { name: "Enviar invitación" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Avisá a soporte/);
  });

  it("el owner edita los permisos de otra persona (reemplaza el set)", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /staff": [STAFF(YO, BETO), STAFF(YO, { ...BETO, permission_keys: ["view_bookings", "edit_prices"] })],
      "PUT /staff/u-2/permisos": () => ({ cuerpo: { id: "u-2", permission_keys: [] } }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await abrir(u, "Beto Gómez");
    expect(screen.getByRole("switch", { name: "Ver turnos" })).toBeChecked();
    await u.click(screen.getByRole("switch", { name: "Editar precios" }));
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByText("Guardado")).toHaveFocus();
    expect(backend.llamadas.find((l) => l.clave === "PUT /staff/u-2/permisos")?.cuerpo).toEqual({
      permission_keys: ["view_bookings", "edit_prices"],
    });
    await volver(u);
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Beto Gómez/ })).toHaveFocus();
  });

  it("un permiso retirado que aún llega del backend no rompe la pantalla ni se reenvía al guardar", async () => {
    const viejo = { ...BETO, permission_keys: ["view_bookings", "view_reports"] };
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /staff": [STAFF(YO, viejo), STAFF(YO, BETO)],
      "PUT /staff/u-2/permisos": () => ({ cuerpo: { id: "u-2", permission_keys: ["view_bookings"] } }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await abrir(u, "Beto Gómez");
    expect(screen.getByText(/view_reports \(retirado\)/)).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Ver turnos" })).toBeChecked();
    expect(screen.getAllByRole("switch")).toHaveLength(CATALOGO_PERMISOS.length);
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
    expect(backend.llamadas.find((l) => l.clave === "PUT /staff/u-2/permisos")?.cuerpo).toEqual({
      permission_keys: ["view_bookings"],
    });
  });

  it("el owner da el rol de owner a otra persona", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /staff": [STAFF(YO, BETO)],
      "PUT /staff/u-2/owner": () => ({ cuerpo: { id: "u-2", is_owner: true, is_active: true } }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await abrir(u, "Beto Gómez");
    await u.click(screen.getByRole("button", { name: "Hacer owner a Beto Gómez" }));
    await waitFor(() => expect(backend.cuantas("PUT /staff/u-2/owner")).toBe(1));
    expect(backend.llamadas.find((l) => l.clave === "PUT /staff/u-2/owner")?.cuerpo).toEqual({ is_owner: true });
  });

  it("con manage_staff pero sin ser owner no hay invitar, permisos ni owner, ni acciones sobre owners", async () => {
    instalarBackend({
      "GET /auth/sesion": [GESTOR],
      "GET /staff": [STAFF(YO, BETO)],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await abrir(u, "Beto Gómez");
    expect(screen.getByRole("button", { name: "Desactivar a Beto Gómez" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Guardar" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /owner a/ })).not.toBeInTheDocument();
    for (const interruptor of screen.getAllByRole("switch")) expect(interruptor).toBeDisabled();
    await volver(u);
    expect(screen.queryByRole("button", { name: "Invitar a una persona" })).not.toBeInTheDocument();
    await abrir(u, "Ana Pérez");
    expect(screen.queryByRole("button", { name: "Desactivar a Ana Pérez" })).not.toBeInTheDocument();
  });

  it("solo yo: lo dice y ofrece invitar", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /staff": [STAFF(YO)] });
    montarPantalla(<PaginaStaff />);
    expect(await screen.findByText("Por ahora estás solo vos.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Invitar a una persona" })).toBeInTheDocument();
  });

  it("sin manage_staff no pide la lista y explica de quién es la parte", async () => {
    const backend = instalarBackend({ "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: [] })] });
    montarPantalla(<PaginaStaff />);
    expect(await screen.findByText("Esta parte la maneja quien administra el negocio.")).toBeInTheDocument();
    expect(backend.cuantas("GET /staff")).toBe(0);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("si no carga, el texto del diseño", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /staff": [{ status: 500 }] });
    montarPantalla(<PaginaStaff />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Algo se trabó.No pudimos cargar el equipo. Tus turnos siguen guardados.");
  });

  it.each([
    ["sin conexión", () => Promise.reject(new TypeError("red")), "No se guardó. Probá de nuevo."],
    ["un 500", () => ({ status: 500 }), "No se guardó. Probá de nuevo."],
    ["un 429", () => ({ status: 429, cuerpo: { detail: { codigo: "d", mensaje: "Demasiados pedidos." } } }), "Demasiados pedidos."],
    ["un 403", () => ({ status: 403 }), "No tenés permiso para hacer este cambio"],
  ])("guardar permisos falla por %s: conserva lo marcado y el error no pasa a otra persona", async (_caso, respuesta, texto) => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /staff": [STAFF(YO, BETO, CARLA)],
      "PUT /staff/u-2/permisos": respuesta,
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await abrir(u, "Beto Gómez");
    await u.click(screen.getByRole("switch", { name: "Editar precios" }));
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    if (texto === "No se guardó. Probá de nuevo.") {
      await mirarComoQuedo(u);
      expect(screen.getByRole("switch", { name: "Editar precios" })).not.toBeChecked();
      return;
    }
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(texto);
    expect(alerta).toHaveFocus();
    expect(screen.getByRole("switch", { name: "Editar precios" })).toBeChecked();
    await volver(u);
    await u.click(screen.getByRole("button", { name: "Salir igual" }));
    await abrir(u, "Carla Ruiz");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("guardando y mandando lo dicen y no se pueden repetir", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /staff": [STAFF(YO, BETO)],
      "PUT /staff/u-2/permisos": () => new Promise<never>(() => {}),
      "POST /staff/invitaciones": () => new Promise<never>(() => {}),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await abrir(u, "Beto Gómez");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(screen.getByRole("button", { name: "Guardando…" })).toBeDisabled();
    await volver(u);
    await u.click(screen.getByRole("button", { name: "Invitar a una persona" }));
    await u.type(screen.getByLabelText("Nombre completo"), "Nora");
    await u.type(screen.getByLabelText("Email de la persona"), "nora@negocio.com");
    await u.click(screen.getByRole("button", { name: "Enviar invitación" }));
    expect(screen.getByRole("button", { name: "Mandando…" })).toBeDisabled();
  });

  it("la invitación con algo escrito pregunta antes de volver, y con error el foco va al campo", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /staff": [STAFF(YO)] });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await u.click(await screen.findByRole("button", { name: "Invitar a una persona" }));
    await u.type(screen.getByLabelText("Nombre completo"), "Nora");
    await u.click(screen.getByRole("button", { name: "Enviar invitación" }));
    expect(screen.getByLabelText("Email de la persona")).toHaveFocus();
    await volver(u);
    expect(screen.getByRole("alertdialog", { name: "Tenés cambios sin guardar." })).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Salir igual" }));
    expect(screen.getByRole("button", { name: "Invitar a una persona" })).toHaveFocus();
  });

  const FALLAS = [
    ["sin conexión", () => Promise.reject(new TypeError("red")), "No se guardó. Probá de nuevo."],
    ["un 500", () => ({ status: 500 }), "No se guardó. Probá de nuevo."],
    ["un 429", () => ({ status: 429, cuerpo: { detail: { codigo: "d", mensaje: "Demasiados pedidos." } } }), "Demasiados pedidos."],
    ["un 403", () => ({ status: 403 }), "No tenés permiso para hacer este cambio"],
  ] as const;

  const invitar = async (u: ReturnType<typeof userEvent.setup>) => {
    await u.click(await screen.findByRole("button", { name: "Invitar a una persona" }));
    await u.type(screen.getByLabelText("Nombre completo"), "Nora Díaz");
    await u.type(screen.getByLabelText("Email de la persona"), "nora@negocio.com");
    await u.click(screen.getByRole("button", { name: "Enviar invitación" }));
  };
  const NORA = { ...BETO, id: "u-9", nombre: "Nora Díaz", email: "nora@negocio.com", invitacion_pendiente: true };

  it.each([
    [true, "Invitación enviada. La persona va a recibir un email para crear su cuenta."],
    [false, "Esa persona ya estaba en el equipo: no se cambiaron sus permisos."],
  ])("una invitación que responde cuando ya se salió (creado: %s) recarga la lista y avisa", async (creado, aviso) => {
    const lenta = retenida();
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /staff": [STAFF(YO, BETO), STAFF(YO, BETO, NORA)],
      "POST /staff/invitaciones": lenta.manejador,
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await invitar(u);
    await volver(u);
    await u.click(screen.getByRole("button", { name: "Salir igual" }));
    expect(screen.getByRole("button", { name: "Invitar a una persona" })).toHaveFocus();
    await lenta.responder({ status: 201, cuerpo: { tenant_user_id: "u-9", creado } });
    expect(await screen.findByRole("button", { name: /^Nora Díaz/ })).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(aviso);
    expect(screen.getByRole("button", { name: "Invitar a una persona" })).toHaveFocus();
    expect(backend.cuantas("GET /staff")).toBe(2);
  });

  it("una invitación que responde con otra ficha abierta no saca de ella", async () => {
    const lenta = retenida();
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /staff": [STAFF(YO, BETO), STAFF(YO, BETO, NORA)],
      "POST /staff/invitaciones": lenta.manejador,
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await invitar(u);
    await volver(u);
    await u.click(screen.getByRole("button", { name: "Salir igual" }));
    await abrir(u, "Beto Gómez");
    await lenta.responder({ status: 201, cuerpo: { tenant_user_id: "u-9", creado: true } });
    await waitFor(() => expect(backend.cuantas("GET /staff")).toBe(2));
    expect(screen.getByRole("heading", { name: "Beto Gómez" })).toHaveFocus();
    expect(screen.queryByText(/Invitación enviada/)).not.toBeInTheDocument();
  });

  it.each([
    ["permisos", "PUT /staff/u-2/permisos", "Guardar", { permission_keys: ["view_bookings", "edit_prices"] }, "Staff"],
    ["el rol de owner", "PUT /staff/u-2/owner", "Hacer owner a Beto Gómez", { is_owner: true }, "Owner"],
    ["la reactivación", "POST /staff/u-3/reactivar", "Reactivar a Carla Ruiz", { is_active: true }, "Staff"],
  ])("%s que responde cuando ya se salió actualiza la lista, sin mensajes en otra pantalla", async (_caso, pedido, boton, cambio, rol) => {
    const persona = pedido.includes("u-3") ? CARLA : BETO;
    const lenta = retenida();
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /staff": [STAFF(YO, BETO, CARLA), STAFF(YO, { ...persona, ...cambio })],
      [pedido]: lenta.manejador,
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await abrir(u, persona.nombre);
    if (pedido.endsWith("permisos")) await u.click(screen.getByRole("switch", { name: "Editar precios" }));
    await u.click(screen.getByRole("button", { name: boton }));
    await volver(u);
    if (pedido.endsWith("permisos")) await u.click(screen.getByRole("button", { name: "Salir igual" }));
    await lenta.responder({ cuerpo: {} });
    await waitFor(() => expect(backend.cuantas("GET /staff")).toBe(2));
    expect(await screen.findByRole("button", { name: new RegExp(`^${persona.nombre}\\s*${rol}$`) })).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("si la recarga falla después de una acción, la ficha y el mensaje siguen, con lo que cambió", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /staff": [STAFF(YO, BETO), { status: 500 }],
      "PUT /staff/u-2/owner": () => ({ cuerpo: { id: "u-2", is_owner: true, is_active: true } }),
      "PUT /staff/u-2/permisos": () => ({ cuerpo: {} }),
      "POST /staff/u-2/desactivar": () => ({ cuerpo: {} }),
      "POST /staff/u-2/reactivar": () => ({ cuerpo: {} }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await abrir(u, "Beto Gómez");
    await u.click(screen.getByRole("switch", { name: "Editar precios" }));
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByText("Guardado")).toHaveFocus();
    expect(screen.getByRole("switch", { name: "Editar precios" })).toBeChecked();
    await u.click(screen.getByRole("button", { name: "Hacer owner a Beto Gómez" }));
    expect(await screen.findByText("Beto Gómez ahora es owner.")).toHaveFocus();
    expect(screen.getByRole("heading", { name: "Beto Gómez" })).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Quitar owner a Beto Gómez" }));
    expect(await screen.findByText("Beto Gómez ya no es owner.")).toHaveFocus();
    await u.click(screen.getByRole("button", { name: "Desactivar a Beto Gómez" }));
    await u.click(await screen.findByRole("button", { name: "Sí, desactivar" }));
    expect(await screen.findByText("Beto Gómez fue desactivada.")).toHaveFocus();
    await u.click(screen.getByRole("button", { name: "Reactivar a Beto Gómez" }));
    expect(await screen.findByText("Invitación enviada.")).toHaveFocus();
    expect(screen.getByText("Invitación pendiente.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Hacer owner a Beto Gómez" })).not.toBeInTheDocument();
    await volver(u);
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos cargar el equipo.");
  });

  it.each(FALLAS)("invitar falla por %s: aviso con foco y queda lo escrito", async (_caso, respuesta, texto) => {
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /staff": [STAFF(YO)], "POST /staff/invitaciones": respuesta });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await invitar(u);
    if (texto === "No se guardó. Probá de nuevo.") {
      await mirarComoQuedo(u);
      expect(screen.getByRole("heading", { name: "Equipo" })).toBeInTheDocument();
      return;
    }
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(texto);
    await waitFor(() => expect(alerta).toHaveFocus());
    expect(screen.getByLabelText("Nombre completo")).toHaveValue("Nora Díaz");
    expect(screen.getByLabelText("Email de la persona")).toHaveValue("nora@negocio.com");
  });

  it.each([
    ["dar el rol de owner", "PUT /staff/u-2/owner", "Beto Gómez", "Hacer owner a Beto Gómez"],
    ["reactivar", "POST /staff/u-3/reactivar", "Carla Ruiz", "Reactivar a Carla Ruiz"],
  ])("%s: mientras va no se puede tocar nada, y si no se sabe cómo salió se mira", async (_caso, pedido, persona, boton) => {
    const lenta = retenida();
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /staff": [STAFF(YO, BETO, CARLA)],
      [pedido]: lenta.manejador,
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await abrir(u, persona);
    await u.click(screen.getByRole("button", { name: boton }));
    expect(screen.getByRole("button", { name: boton })).toBeDisabled();
    for (const interruptor of screen.getAllByRole("switch")) expect(interruptor).toBeDisabled();
    await lenta.responder({ status: 500 });
    await mirarComoQuedo(u);
    expect(screen.getByRole("button", { name: boton })).toBeEnabled();
  });

  it("mientras manda la invitación no se puede cambiar lo escrito", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /staff": [STAFF(YO)],
      "POST /staff/invitaciones": () => new Promise<never>(() => {}),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await invitar(u);
    expect(screen.getByLabelText("Nombre completo")).toBeDisabled();
    expect(screen.getByLabelText("Email de la persona")).toBeDisabled();
    for (const interruptor of screen.getAllByRole("switch")) expect(interruptor).toBeDisabled();
  });

  it("los errores de campo de la invitación: texto, aria-invalid y nombres del formulario", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /staff": [STAFF(YO)] });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await u.click(await screen.findByRole("button", { name: "Invitar a una persona" }));
    expect(screen.getByRole("heading", { name: "Invitar a una persona" })).toHaveFocus();
    expect(screen.getByRole("form", { name: "Invitar a una persona" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Permisos" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Volver a Equipo" })).toHaveTextContent("‹ Equipo");
    await u.click(screen.getByRole("button", { name: "Enviar invitación" }));
    const nombre = screen.getByLabelText("Nombre completo");
    await waitFor(() => expect(nombre).toHaveFocus());
    expect(nombre).toHaveAttribute("aria-invalid", "true");
    expect(nombre).toHaveAccessibleDescription("Ingresá el nombre completo de la persona");
    expect(screen.getByLabelText("Email de la persona")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText("Email de la persona")).toHaveAccessibleDescription("Ingresá un email válido");
  });

  it("la ficha dice quién es, sus datos y cada interruptor, con nombre, explicación y Sí o No", async () => {
    const pendiente = { ...BETO, invitacion_pendiente: true };
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /staff": [STAFF(YO, pendiente)] });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await abrir(u, "Beto Gómez");
    expect(screen.getByRole("form", { name: "Permisos de Beto Gómez" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Datos" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Permisos" })).toBeInTheDocument();
    expect(screen.getByText("Invitación pendiente.")).toBeInTheDocument();
    const datos = [...document.querySelectorAll(".lista-datos > div")].map((d) => d.textContent);
    expect(datos.slice(0, 3)).toEqual(["Emailbeto@negocio.com", "RolStaff", "EstadoActivo"]);
    expect(datos[3]).toMatch(/^Desde02\/01\/2026/);
    for (const p of CATALOGO_PERMISOS) {
      const interruptor = screen.getByRole("switch", { name: p.etiqueta });
      expect(interruptor).toHaveAccessibleDescription(p.descripcion);
      expect(interruptor.parentElement).toHaveTextContent(p.clave === "view_bookings" ? /Sí$/ : /No$/);
    }
    await volver(u);
    await abrir(u, "Ana Pérez");
    expect(screen.getByText("Sos vos.")).toBeInTheDocument();
  });

  it("la nota de quien no es owner, y la ficha de una desactivada", async () => {
    instalarBackend({ "GET /auth/sesion": [GESTOR], "GET /staff": [STAFF(YO, CARLA)] });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    expect(
      await screen.findByText(
        "Podés activar y desactivar a las personas del equipo. Invitar, cambiar permisos y dar el rol de owner es solo del owner del local.",
      ),
    ).toBeInTheDocument();
    await abrir(u, "Carla Ruiz");
    expect(screen.getByText("Desactivado")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reactivar a Carla Ruiz" })).toBeInTheDocument();
  });
});
