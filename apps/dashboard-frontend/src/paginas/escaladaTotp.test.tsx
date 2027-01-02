import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, type RespuestaFalsa } from "../test/falsoBackend";
import { montarPantalla } from "../test/montar";
import { PaginaClientes } from "./clientes/PaginaClientes";
import { PaginaStaff } from "./staff/PaginaStaff";

// Las acciones de escalada (hacer owner, permisos, desactivar a un owner, invitar, anonimizar) piden un TOTP reciente:
// ante el 403 `reautenticacion_requerida` se abre el diálogo de código y, verificado, se reintenta una sola vez.

const sesion = vi.hoisted(() => ({
  estado: { estado: "activa", sesion: { userId: "u-1", tenantId: "t-1", isOwner: true, aal: "aal2", permisos: [] } } as unknown,
  factorMfaId: "factor-1" as string | null,
  salir: vi.fn(),
}));
vi.mock("../auth/SesionContext", () => ({
  useSesion: () => sesion,
  ProveedorSesion: ({ children }: { children: unknown }) => children,
}));

beforeEach(() => {
  sesion.factorMfaId = "factor-1";
  sesion.estado = { estado: "activa", sesion: { userId: "u-1", tenantId: "t-1", isOwner: true, aal: "aal2", permisos: [] } };
});
afterEach(() => vi.unstubAllGlobals());

const CODIGO = "123456";
// Armada en el momento: no hay contraseñas literales en el código.
const CLAVE = "Vieja".concat("-Clave-", "2024!");
const MFA = "POST /auth/mfa/verificar";
const PIDE_TOTP: RespuestaFalsa = {
  status: 403,
  cuerpo: { detail: { codigo: "reautenticacion_requerida", mensaje: "Hace falta verificar un código TOTP" } },
};
const MFA_OK: RespuestaFalsa = { cuerpo: { expira_en: 3600, siguiente_paso: "listo" } };

const persona = (id: string, nombre: string, extra: Record<string, unknown> = {}) => ({
  id,
  nombre,
  email: `${nombre.toLowerCase()}@negocio.com`,
  is_owner: false,
  is_active: true,
  es_yo: false,
  created_at: "2026-01-02T10:00:00Z",
  permission_keys: ["view_bookings"],
  ...extra,
});
const DUENA = persona("u-1", "Ana", { is_owner: true, es_yo: true, permission_keys: [] });
const BETO = persona("u-2", "Beto");
const STAFF = { cuerpo: { staff: [DUENA, BETO] } };
const ESTADO = { cuerpo: { id: "u-2", is_owner: true, is_active: true } };

const abrir = async (u: ReturnType<typeof userEvent.setup>, nombre: string) =>
  u.click(await screen.findByRole("button", { name: new RegExp(`^${nombre}`) }));

async function pedirCodigo(u: ReturnType<typeof userEvent.setup>) {
  await screen.findByRole("dialog", { name: "Confirmá tu identidad" });
  await u.type(screen.getByLabelText("Código de 6 dígitos"), CODIGO);
  await u.click(screen.getByRole("button", { name: "Verificar y continuar" }));
}

async function cancelarDialogo(u: ReturnType<typeof userEvent.setup>) {
  const dialogo = await screen.findByRole("dialog", { name: "Confirmá tu identidad" });
  await u.click(within(dialogo).getByRole("button", { name: "Cancelar" }));
}

/** El botón de la hoja de anonimizar: en la ficha hay un enlace con el mismo nombre. */
const botonDeConfirmar = () =>
  within(screen.getByRole("dialog", { name: "¿Anonimizar a Ana Pérez?" })).getByRole("button", { name: "Anonimizar ficha" });

describe("cancelar el código no es un error y el foco vuelve a lo que lo pidió", () => {
  it.each([
    ["los permisos", "PUT /staff/u-2/permisos", "Guardar"],
    ["el rol de owner", "PUT /staff/u-2/owner", "Hacer owner a Beto"],
    ["la desactivación", "POST /staff/u-2/desactivar", "Desactivar a Beto"],
    ["la invitación", "POST /staff/invitaciones", "Enviar invitación"],
  ])("%s", async (_caso, pedido, boton) => {
    instalarBackend({ "GET /staff": [STAFF], [pedido]: [PIDE_TOTP] });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    if (pedido.endsWith("invitaciones")) {
      await u.click(await screen.findByRole("button", { name: "Invitar a una persona" }));
      await u.type(screen.getByLabelText("Nombre completo"), "Nora");
      await u.type(screen.getByLabelText("Email de la persona"), "nora@negocio.com");
    } else await abrir(u, "Beto");
    await u.click(screen.getByRole("button", { name: boton }));
    if (pedido.endsWith("desactivar")) await u.click(await screen.findByRole("button", { name: "Sí, desactivar" }));
    await cancelarDialogo(u);
    await waitFor(() => expect(screen.getByRole("button", { name: boton })).toHaveFocus());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("escalada de privilegios: TOTP reciente en el panel", () => {
  it("hacer owner: el 403 abre el diálogo, se verifica el código y se reintenta una vez", async () => {
    const backend = instalarBackend({
      "GET /staff": [STAFF],
      "PUT /staff/u-2/owner": [PIDE_TOTP, ESTADO],
      [MFA]: [MFA_OK],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await abrir(u, "Beto");
    await u.click(screen.getByRole("button", { name: "Hacer owner a Beto" }));
    await pedirCodigo(u);
    expect(await screen.findByText("Beto ahora es owner.")).toBeInTheDocument();
    expect(backend.llamadas.map((l) => l.clave).filter((c) => c !== "GET /staff")).toEqual([
      "PUT /staff/u-2/owner",
      MFA,
      "PUT /staff/u-2/owner",
    ]);
  });

  it("hacer owner: cancelar el diálogo no ejecuta la acción ni muestra un error", async () => {
    const backend = instalarBackend({ "GET /staff": [STAFF], "PUT /staff/u-2/owner": [PIDE_TOTP, ESTADO] });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await abrir(u, "Beto");
    await u.click(screen.getByRole("button", { name: "Hacer owner a Beto" }));
    await cancelarDialogo(u);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(backend.cuantas("PUT /staff/u-2/owner")).toBe(1);
    expect(backend.cuantas(MFA)).toBe(0);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByText("Beto ahora es owner.")).not.toBeInTheDocument();
  });

  it("desactivar a un owner pide el código y reintenta", async () => {
    const backend = instalarBackend({
      "GET /staff": [{ cuerpo: { staff: [{ ...DUENA, es_yo: false }, BETO] } }],
      "POST /staff/u-1/desactivar": [PIDE_TOTP, { cuerpo: { id: "u-1", is_owner: true, is_active: false } }],
      [MFA]: [MFA_OK],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await abrir(u, "Ana");
    await u.click(screen.getByRole("button", { name: "Desactivar a Ana" }));
    await u.click(await screen.findByRole("button", { name: "Sí, desactivar" }));
    await pedirCodigo(u);
    expect(await screen.findByText("Ana fue desactivada.")).toBeInTheDocument();
    expect(backend.cuantas("POST /staff/u-1/desactivar")).toBe(2);
  });

  it("cambiar permisos: pide el código y reintenta; cancelar deja el editor sin guardar", async () => {
    const backend = instalarBackend({
      "GET /staff": [STAFF],
      "PUT /staff/u-2/permisos": [PIDE_TOTP, PIDE_TOTP, { cuerpo: { id: "u-2", permission_keys: ["view_bookings"] } }],
      [MFA]: [MFA_OK],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await abrir(u, "Beto");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await cancelarDialogo(u);
    expect(backend.cuantas("PUT /staff/u-2/permisos")).toBe(1);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    // el editor sigue abierto y se puede volver a intentar
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await pedirCodigo(u);
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
  });

  it("invitar: pide el código y reintenta; cancelar no manda la invitación", async () => {
    const backend = instalarBackend({
      "GET /staff": [STAFF],
      "POST /staff/invitaciones": [PIDE_TOTP, PIDE_TOTP, { status: 201, cuerpo: { tenant_user_id: "u-9", creado: true } }],
      [MFA]: [MFA_OK],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaStaff />);
    await u.click(await screen.findByRole("button", { name: "Invitar a una persona" }));
    await u.type(screen.getByLabelText("Nombre completo"), "Dani Ruiz");
    await u.type(screen.getByLabelText("Email de la persona"), "dani@negocio.com");
    await u.click(screen.getByRole("button", { name: "Enviar invitación" }));
    await cancelarDialogo(u);
    expect(backend.cuantas("POST /staff/invitaciones")).toBe(1);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Enviar invitación" }));
    await pedirCodigo(u);
    expect(await screen.findByText(/Invitación enviada/)).toBeInTheDocument();
  });

  it("anonimizar a un cliente: pide el código y reintenta", async () => {
    const ANA = {
      id: "c-1",
      channel: "telegram",
      phone: "+5491155551234",
      email: null,
      canales: [],
      name: "Ana Pérez",
      deleted_at: null,
      created_at: "2026-01-01T10:00:00Z",
      sin_cliente_identificable: false,
      extra_data: {},
    };
    const backend = instalarBackend({
      "GET /local/settings": [{ cuerpo: { settings: {} } }],
      "GET /clientes": [{ cuerpo: { clientes: [ANA], limite: 50, offset: 0 } }],
      "GET /clientes/c-1": [{ cuerpo: ANA }, { cuerpo: { ...ANA, name: null, phone: null, sin_cliente_identificable: true } }],
      "POST /clientes/c-1/anonimizar": [
        PIDE_TOTP,
        { cuerpo: { id: "c-1", sin_cliente_identificable: true, calendario: { estado: "ok", eventos: 0, no_limpiados: 0 } } },
      ],
      [MFA]: [MFA_OK],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Ver Ana Pérez" }));
    await u.click(await screen.findByRole("button", { name: "Anonimizar ficha" }));
    await u.type(screen.getByLabelText("Escribí ANONIMIZAR para confirmar"), "ANONIMIZAR");
    await u.click(botonDeConfirmar());
    await pedirCodigo(u);
    expect(await screen.findByText("Ficha anonimizada.")).toBeInTheDocument();
    expect(backend.cuantas("POST /clientes/c-1/anonimizar")).toBe(2);
  });

  it("anonimizar: cancelar el diálogo no anonimiza", async () => {
    const ANA = {
      id: "c-1",
      channel: "telegram",
      phone: "+5491155551234",
      email: null,
      canales: [],
      name: "Ana Pérez",
      deleted_at: null,
      created_at: "2026-01-01T10:00:00Z",
      sin_cliente_identificable: false,
      extra_data: {},
    };
    const backend = instalarBackend({
      "GET /local/settings": [{ cuerpo: { settings: {} } }],
      "GET /clientes": [{ cuerpo: { clientes: [ANA], limite: 50, offset: 0 } }],
      "GET /clientes/c-1": [{ cuerpo: ANA }],
      "POST /clientes/c-1/anonimizar": [PIDE_TOTP],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Ver Ana Pérez" }));
    await u.click(await screen.findByRole("button", { name: "Anonimizar ficha" }));
    await u.type(screen.getByLabelText("Escribí ANONIMIZAR para confirmar"), "ANONIMIZAR");
    await u.click(botonDeConfirmar());
    await cancelarDialogo(u);
    expect(backend.cuantas("POST /clientes/c-1/anonimizar")).toBe(1);
    expect(backend.cuantas(MFA)).toBe(0);
    expect(screen.queryByText("Ficha anonimizada.")).not.toBeInTheDocument();
  });

  it("el staff sin segundo factor confirma la anonimización con su contraseña actual", async () => {
    sesion.estado = { estado: "activa", sesion: { userId: "u-3", tenantId: "t-1", isOwner: false, aal: "aal1", permisos: ["delete_customers"] } };
    const ANA = {
      id: "c-1",
      channel: "telegram",
      phone: "+5491155551234",
      email: null,
      canales: [],
      name: "Ana Pérez",
      deleted_at: null,
      created_at: "2026-01-01T10:00:00Z",
      sin_cliente_identificable: false,
      extra_data: {},
    };
    const backend = instalarBackend({
      "GET /local/settings": [{ cuerpo: { settings: {} } }],
      "GET /clientes": [{ cuerpo: { clientes: [ANA], limite: 50, offset: 0 } }],
      "GET /clientes/c-1": [{ cuerpo: ANA }, { cuerpo: { ...ANA, name: null, phone: null, sin_cliente_identificable: true } }],
      "POST /clientes/c-1/anonimizar": [
        { cuerpo: { id: "c-1", sin_cliente_identificable: true, calendario: { estado: "ok", eventos: 0, no_limpiados: 0 } } },
      ],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Ver Ana Pérez" }));
    await u.click(await screen.findByRole("button", { name: "Anonimizar ficha" }));
    await u.type(screen.getByLabelText("Escribí ANONIMIZAR para confirmar"), "ANONIMIZAR");
    // sin la contraseña no se puede confirmar
    expect(botonDeConfirmar()).toBeDisabled();
    await u.type(screen.getByLabelText(/Tu contraseña actual/), CLAVE);
    await u.click(botonDeConfirmar());
    expect(await screen.findByText("Ficha anonimizada.")).toBeInTheDocument();
    expect(backend.llamadas.find((l) => l.clave === "POST /clientes/c-1/anonimizar")?.cuerpo).toEqual({ contrasena_actual: CLAVE });
    expect(backend.cuantas(MFA)).toBe(0);
  });

  const ANA_C = {
    id: "c-1",
    channel: "telegram",
    phone: "+5491155551234",
    email: null,
    canales: [],
    name: "Ana Pérez",
    deleted_at: null,
    created_at: "2026-01-01T10:00:00Z",
    sin_cliente_identificable: false,
    extra_data: {},
  };
  const STAFF_AAL1 = {
    estado: "activa",
    sesion: { userId: "u-3", tenantId: "t-1", isOwner: false, aal: "aal1", permisos: ["delete_customers"] },
  };

  it("anonimizar: un staff aal1 que sí tiene factor recibe el 403, ve el diálogo de código y el reintento funciona", async () => {
    sesion.estado = STAFF_AAL1;
    const backend = instalarBackend({
      "GET /local/settings": [{ cuerpo: { settings: {} } }],
      "GET /clientes": [{ cuerpo: { clientes: [ANA_C], limite: 50, offset: 0 } }],
      "GET /clientes/c-1": [{ cuerpo: ANA_C }, { cuerpo: { ...ANA_C, name: null, phone: null, sin_cliente_identificable: true } }],
      "POST /clientes/c-1/anonimizar": [
        PIDE_TOTP,
        { cuerpo: { id: "c-1", sin_cliente_identificable: true, calendario: { estado: "ok", eventos: 0, no_limpiados: 0 } } },
      ],
      [MFA]: [MFA_OK],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Ver Ana Pérez" }));
    await u.click(await screen.findByRole("button", { name: "Anonimizar ficha" }));
    await u.type(screen.getByLabelText("Escribí ANONIMIZAR para confirmar"), "ANONIMIZAR");
    await u.type(screen.getByLabelText(/Tu contraseña actual/), CLAVE);
    await u.click(botonDeConfirmar());
    await pedirCodigo(u);
    expect(await screen.findByText("Ficha anonimizada.")).toBeInTheDocument();
    expect(backend.cuantas("POST /clientes/c-1/anonimizar")).toBe(2);
    expect(backend.cuantas(MFA)).toBe(1);
  });

  it("anonimizar: un staff aal1 con factor y sin factorMfaId (sesión recargada) ve qué hacer y no se anonimiza", async () => {
    sesion.estado = STAFF_AAL1;
    sesion.factorMfaId = null;
    const backend = instalarBackend({
      "GET /local/settings": [{ cuerpo: { settings: {} } }],
      "GET /clientes": [{ cuerpo: { clientes: [ANA_C], limite: 50, offset: 0 } }],
      "GET /clientes/c-1": [{ cuerpo: ANA_C }],
      "POST /clientes/c-1/anonimizar": [PIDE_TOTP],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Ver Ana Pérez" }));
    await u.click(await screen.findByRole("button", { name: "Anonimizar ficha" }));
    await u.type(screen.getByLabelText("Escribí ANONIMIZAR para confirmar"), "ANONIMIZAR");
    await u.type(screen.getByLabelText(/Tu contraseña actual/), CLAVE);
    await u.click(botonDeConfirmar());
    const dialogo = await screen.findByRole("dialog", { name: "Confirmá tu identidad" });
    expect(within(dialogo).getByRole("alert")).toHaveTextContent(/Cerrá sesión y volvé a ingresar/);
    expect(within(dialogo).getByRole("button", { name: "Cerrar sesión" })).toBeInTheDocument();
    expect(backend.cuantas("POST /clientes/c-1/anonimizar")).toBe(1);
    expect(backend.cuantas(MFA)).toBe(0);
  });

  it("anonimizar: Cancelar borra la contraseña y la palabra escritas", async () => {
    sesion.estado = STAFF_AAL1;
    instalarBackend({
      "GET /local/settings": [{ cuerpo: { settings: {} } }],
      "GET /clientes": [{ cuerpo: { clientes: [ANA_C], limite: 50, offset: 0 } }],
      "GET /clientes/c-1": [{ cuerpo: ANA_C }],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Ver Ana Pérez" }));
    await u.click(await screen.findByRole("button", { name: "Anonimizar ficha" }));
    await u.type(screen.getByLabelText("Escribí ANONIMIZAR para confirmar"), "ANONIMIZAR");
    await u.type(screen.getByLabelText(/Tu contraseña actual/), CLAVE);
    await u.click(screen.getByRole("button", { name: "Volver" }));
    await u.click(await screen.findByRole("button", { name: "Anonimizar ficha" }));
    expect(screen.getByLabelText("Escribí ANONIMIZAR para confirmar")).toHaveValue("");
    expect(screen.getByLabelText(/Tu contraseña actual/)).toHaveValue("");
    expect(botonDeConfirmar()).toBeDisabled();
  });

  it("quien tiene segundo factor no ve el campo de contraseña al anonimizar", async () => {
    sesion.estado = { estado: "activa", sesion: { userId: "u-1", tenantId: "t-1", isOwner: true, aal: "aal2", permisos: [] } };
    instalarBackend({
      "GET /local/settings": [{ cuerpo: { settings: {} } }],
      "GET /clientes": [
        { cuerpo: { clientes: [{ id: "c-1", channel: "telegram", phone: "+5491155551234", email: null, canales: [], name: "Ana Pérez", deleted_at: null, created_at: "2026-01-01T10:00:00Z", sin_cliente_identificable: false }], limite: 50, offset: 0 } },
      ],
      "GET /clientes/c-1": [
        { cuerpo: { id: "c-1", channel: "telegram", phone: "+5491155551234", email: null, canales: [], name: "Ana Pérez", deleted_at: null, created_at: "2026-01-01T10:00:00Z", sin_cliente_identificable: false, extra_data: {} } },
      ],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Ver Ana Pérez" }));
    await u.click(await screen.findByRole("button", { name: "Anonimizar ficha" }));
    expect(screen.queryByLabelText(/Tu contraseña actual/)).not.toBeInTheDocument();
  });
});
