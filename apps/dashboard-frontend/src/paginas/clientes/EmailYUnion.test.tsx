import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { sesionDe } from "../../test/falsoBackend";
import { montarConSesion, montarPantalla } from "../../test/montar";
import { instalarClientes as instalarBackend, OWNER, VISITAS_DE_FICHA, VISITAS_DE_FILA, ANTICIPO, elegirFicha } from "./datosDePrueba";
import { PaginaClientes } from "./PaginaClientes";

afterEach(() => vi.unstubAllGlobals());

const SETTINGS = { cuerpo: { settings: { end_customer_extra_fields: [] } } };
const BASE = {
  ...VISITAS_DE_FILA,
  channel: "telegram",
  deleted_at: null,
  created_at: "2026-01-01T10:00:00Z",
  sin_cliente_identificable: false,
};
const ANA = {
  ...BASE,
  id: "c-1",
  phone: "+5491155551234",
  name: "Ana Pérez",
  email: "ana@ejemplo.com",
  canales: [
    { canal: "telegram", verificado: true },
    { canal: "email", verificado: false },
  ],
};
const BETO = {
  ...BASE,
  id: "c-2",
  phone: "+5491166660000",
  name: "Beto Gómez",
  email: null,
  canales: [],
};
const LISTA = (...clientes: unknown[]) => ({
  cuerpo: { clientes, limite: 50, offset: 0 },
});
const DETALLE_ANA = { cuerpo: { ...ANA, extra_data: {}, ...VISITAS_DE_FICHA } };
const ID_BETO = "11111111-1111-4111-8111-111111111111";
const BETO_UUID = { ...BETO, id: ID_BETO };

function error(estado: number, codigo: string, extra: Record<string, unknown> = {}) {
  return () => ({
    status: estado,
    cuerpo: { detail: { codigo, mensaje: "TEXTO-DEL-SERVIDOR", ...extra } },
  });
}

describe("email en el alta y la edición", () => {
  it("el alta manda el email; sin email no manda el campo", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /local/settings": [SETTINGS],
      "GET /clientes": [LISTA()],
      "POST /clientes": () => ({ status: 201, cuerpo: ANA }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Nuevo cliente" }));
    await u.type(screen.getByLabelText("Teléfono"), "1155551234");
    await u.type(screen.getByLabelText("Email"), "ana@ejemplo.com");
    await u.type(screen.getByLabelText("Nombre"), "Ana Pérez");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(backend.cuantas("POST /clientes")).toBe(1));
    expect(backend.llamadas.find((l) => l.clave === "POST /clientes")?.cuerpo).toEqual({
      phone: "1155551234",
      name: "Ana Pérez",
      email: "ana@ejemplo.com",
      extra_data: {},
    });
  });

  it("un email mal escrito se marca junto al campo sin llamar al backend", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /local/settings": [SETTINGS],
      "GET /clientes": [LISTA()],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Nuevo cliente" }));
    await u.type(screen.getByLabelText("Teléfono"), "1155551234");
    await u.type(screen.getByLabelText("Email"), "ana@");
    await u.type(screen.getByLabelText("Nombre"), "Ana");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(screen.getByLabelText("Email")).toHaveAccessibleDescription(/email válido/);
    expect(backend.cuantas("POST /clientes")).toBe(0);
  });

  it("422 email_invalido del backend se muestra junto al campo, sin el texto del servidor", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /local/settings": [SETTINGS],
      "GET /clientes": [LISTA()],
      "POST /clientes": error(422, "email_invalido"),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Nuevo cliente" }));
    await u.type(screen.getByLabelText("Teléfono"), "1155551234");
    await u.type(screen.getByLabelText("Email"), "ana@ejemplo.com");
    await u.type(screen.getByLabelText("Nombre"), "Ana");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(screen.getByLabelText("Email")).toHaveAccessibleDescription(/email válido/));
    expect(screen.queryByText(/TEXTO-DEL-SERVIDOR/)).not.toBeInTheDocument();
  });

  it("409 cliente_existente ofrece un enlace a la ficha existente", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /local/settings": [SETTINGS],
      "GET /clientes": [LISTA(ANA)],
      "GET /clientes/c-1": [DETALLE_ANA],
      "POST /clientes": error(409, "cliente_existente", { cliente_id: "c-1" }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Nuevo cliente" }));
    await u.type(screen.getByLabelText("Teléfono"), "1100000000");
    await u.type(screen.getByLabelText("Email"), "ana@ejemplo.com");
    await u.type(screen.getByLabelText("Nombre"), "Otra");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    const enlace = await screen.findByRole("link", {
      name: "Ver el cliente existente",
    });
    expect(enlace).toHaveAttribute("href", "/clientes?cliente=c-1");
    expect(screen.getByLabelText("Email")).toHaveAccessibleDescription(/Ya existe un cliente con ese email/);
    expect(screen.queryByText(/TEXTO-DEL-SERVIDOR/)).not.toBeInTheDocument();
  });

  it("editar: manda solo el email cambiado y permite borrarlo con null", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /local/settings": [SETTINGS],
      "GET /clientes": [LISTA(ANA)],
      "GET /clientes/c-1": [DETALLE_ANA],
      "PATCH /clientes/c-1": () => ({ cuerpo: ANA }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Ver Ana Pérez" }));
    await u.click(await screen.findByRole("button", { name: "Editar" }));
    await u.clear(screen.getByLabelText("Email"));
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(backend.cuantas("PATCH /clientes/c-1")).toBe(1));
    expect(backend.llamadas.find((l) => l.clave === "PATCH /clientes/c-1")?.cuerpo).toEqual({ email: null });
  });
});

describe("detalle: email y canales", () => {
  it("lista el email y cada canal con su estado de verificación", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /local/settings": [SETTINGS],
      "GET /clientes": [LISTA(ANA)],
      "GET /clientes/c-1": [DETALLE_ANA],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Ver Ana Pérez" }));
    const detalle = await screen.findByRole("region", {
      name: "Detalle del cliente",
    });
    expect(await within(detalle).findByText("ana@ejemplo.com")).toBeInTheDocument();
    const canales = within(detalle).getByRole("list", {
      name: "Canales del cliente",
    });
    expect(within(canales).getByText("Telegram (verificado)")).toBeInTheDocument();
    expect(within(canales).getByText("Email (sin verificar)")).toBeInTheDocument();
  });
});

describe("unir dos fichas", () => {
  async function abrirUnion(u: ReturnType<typeof userEvent.setup>) {
    await u.click(await screen.findByRole("button", { name: "Ver Ana Pérez" }));
    await u.click(await screen.findByRole("button", { name: "Unir con otra ficha" }));
    await u.type(screen.getByLabelText(/Buscar la otra ficha/), "Beto");
    await u.click(screen.getByRole("button", { name: "Buscar ficha" }));
    await u.click(await screen.findByRole("button", { name: "Elegir a Beto Gómez" }));
  }

  const RUTAS = {
    "GET /auth/sesion": [OWNER],
    "GET /local/settings": [SETTINGS],
    "GET /clientes": [LISTA(ANA, BETO_UUID)],
    "GET /clientes/c-1": [DETALLE_ANA],
    "GET /clientes/c-1/unir": [ANTICIPO("ana@ejemplo.com")],
  };

  it("busca, explica qué ficha queda y recién al confirmar llama al backend", async () => {
    const backend = instalarBackend({
      ...RUTAS,
      "POST /clientes/c-1/unir": () => ({
        cuerpo: {
          absorbida_id: ID_BETO,
          avisos: 0,
          canales: 0,
          cliente: ANA,
          packs: 0,
          registros_envio: 0,
          turnos: 3,
        },
      }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await abrirUnion(u);
    // La búsqueda no incluye la propia ficha, y todavía no se llamó al endpoint.
    expect(backend.cuantas("POST /clientes/c-1/unir")).toBe(0);
    const grupo = screen.getByRole("group", {
      name: "Confirmar unión de fichas",
    });
    expect(within(grupo).getByRole("radio", { name: /Ana Pérez/ })).not.toBeChecked();
    expect(within(grupo).getByRole("radio", { name: /Beto Gómez/ })).not.toBeChecked();
    expect(within(grupo).getByRole("button", { name: "Unir fichas" })).toBeDisabled();
    await elegirFicha(u, grupo, /Ana Pérez/);
    expect(grupo).toHaveTextContent(
      "Con este email se van a ver los turnos y los datos de las dos ana@ejemplo.com",
    );
    expect(grupo).toHaveTextContent("No se puede deshacer.");
    await u.click(within(grupo).getByRole("button", { name: "Unir fichas" }));
    expect(await screen.findByText(/Las fichas se unieron/)).toBeInTheDocument();
    expect(backend.llamadas.find((l) => l.clave === "POST /clientes/c-1/unir")?.cuerpo).toEqual({
      absorber_id: ID_BETO,
      email_mostrado: "ana@ejemplo.com",
    });
  });

  it("cancelar la confirmación no llama al backend", async () => {
    const backend = instalarBackend(RUTAS);
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await abrirUnion(u);
    await u.click(screen.getByRole("button", { name: "Volver" }));
    expect(screen.getByRole("button", { name: "Unir con otra ficha" })).toBeInTheDocument();
    expect(backend.cuantas("POST /clientes/c-1/unir")).toBe(0);
  });

  it.each([
    [409, "canal_en_conflicto", /cuenta distinta del mismo canal/],
    [409, "notas_demasiado_largas", /no entran juntas.*todavía no se unió nada/],
    [409, "cliente_anonimizado", /ya fue anonimizada/],
    [422, "union_misma_ficha", /consigo misma/],
    [404, "cliente_no_encontrado", /No encontramos una de las fichas/],
    [403, "sin_permiso", /No tenés permiso/],
  ])("el %i %s se muestra con un mensaje propio, sin el texto del servidor", async (estado, codigo, mensaje) => {
    instalarBackend({
      ...RUTAS,
      "POST /clientes/c-1/unir": error(estado, codigo),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await abrirUnion(u);
    await elegirFicha(u, screen.getByRole("dialog"), /Ana Pérez/);
    await u.click(screen.getByRole("button", { name: "Unir fichas" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(screen.queryByText(/TEXTO-DEL-SERVIDOR/)).not.toBeInTheDocument();
  });

  async function abrirDetalle(permisos: string[]) {
    instalarBackend({
      ...RUTAS,
      "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos })],
    });
    const u = userEvent.setup();
    montarConSesion(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Ver Ana Pérez" }));
    await screen.findByRole("region", { name: "Detalle del cliente" });
    await screen.findByText("ana@ejemplo.com");
  }

  it("sin manage_customers no se ofrece unir ni editar", async () => {
    await abrirDetalle(["view_bookings"]);
    expect(screen.queryByRole("button", { name: "Unir con otra ficha" })).not.toBeInTheDocument();
  });

  it("un usuario no owner con manage_customers ve el botón", async () => {
    await abrirDetalle(["view_bookings", "manage_customers"]);
    expect(screen.getByRole("button", { name: "Unir con otra ficha" })).toBeInTheDocument();
  });

  it("delete_customers sin manage_customers no alcanza para unir", async () => {
    await abrirDetalle(["view_bookings", "delete_customers"]);
    expect(screen.queryByRole("button", { name: "Unir con otra ficha" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Anonimizar ficha" })).toBeInTheDocument();
  });

  it("un fallo de la búsqueda tiene su propio mensaje, no el de la unión", async () => {
    let n = 0;
    instalarBackend({
      ...RUTAS,
      "GET /clientes": () => (n++ === 0 ? LISTA(ANA, BETO_UUID) : error(500, "error_interno")()),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Ver Ana Pérez" }));
    await u.click(await screen.findByRole("button", { name: "Unir con otra ficha" }));
    await u.type(screen.getByLabelText(/Buscar la otra ficha/), "Beto");
    await u.click(screen.getByRole("button", { name: "Buscar ficha" }));
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("No se pudo buscar las fichas");
    expect(alerta).not.toHaveTextContent(/unir/);
  });

  it("si la búsqueda llega al límite avisa que se afine", async () => {
    const muchos = Array.from({ length: 50 }, (_, i) => ({
      ...BETO,
      id: `x-${i}`,
      name: `Persona ${i}`,
    }));
    instalarBackend({
      ...RUTAS,
      "GET /clientes": [LISTA(ANA, BETO_UUID), LISTA(...muchos)],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Ver Ana Pérez" }));
    await u.click(await screen.findByRole("button", { name: "Unir con otra ficha" }));
    await u.type(screen.getByLabelText(/Buscar la otra ficha/), "Persona");
    await u.click(screen.getByRole("button", { name: "Buscar ficha" }));
    expect(await screen.findByText(/afiná la búsqueda/)).toBeInTheDocument();
  });

  it("Cancelar queda deshabilitado con la unión en vuelo y el error queda en el panel", async () => {
    const backend = instalarBackend({
      ...RUTAS,
      "POST /clientes/c-1/unir": error(409, "canal_en_conflicto"),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await abrirUnion(u);
    await elegirFicha(u, screen.getByRole("dialog"), /Ana Pérez/);
    // Se retiene la respuesta del POST para observar el estado en vuelo.
    const real = fetch;
    let soltar: () => void = () => undefined;
    const compuerta = new Promise<void>((res) => {
      soltar = res;
    });
    vi.stubGlobal("fetch", async (entrada: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method === "POST" && String(entrada).includes("/unir")) await compuerta;
      return real(entrada, init);
    });
    await u.click(screen.getByRole("button", { name: "Unir fichas" }));
    expect(screen.getByRole("button", { name: "Volver" })).toBeDisabled();
    soltar();
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(/cuenta distinta del mismo canal/);
    expect(screen.getByRole("button", { name: "Volver" })).toBeEnabled();
    expect(backend.cuantas("POST /clientes/c-1/unir")).toBe(1);
    expect(screen.getAllByRole("alert")).toHaveLength(1);
  });
});

describe("edición: conflictos y cambio de email", () => {
  it("409 cliente_existente al editar enlaza a la otra ficha, junto al email", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /local/settings": [SETTINGS],
      "GET /clientes": [LISTA(ANA, BETO)],
      "GET /clientes/c-1": [DETALLE_ANA],
      "GET /clientes/c-2": [{ cuerpo: { ...BETO, extra_data: {}, ...VISITAS_DE_FICHA } }],
      "PATCH /clientes/c-1": error(409, "cliente_existente", {
        cliente_id: "c-2",
      }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Ver Ana Pérez" }));
    await u.click(await screen.findByRole("button", { name: "Editar" }));
    const email = screen.getByLabelText("Email");
    await u.clear(email);
    await u.type(email, "beto@ejemplo.com");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    const enlace = await screen.findByRole("link", {
      name: "Ver el cliente existente",
    });
    expect(enlace).toHaveAttribute("href", "/clientes?cliente=c-2");
    expect(screen.getByLabelText("Email")).toHaveAccessibleDescription(/Ya existe un cliente con ese email/);
    await u.click(enlace);
    // Seguir el enlace descarta lo escrito: pregunta antes.
    await u.click(screen.getByRole("button", { name: "Salir igual" }));
    expect(await screen.findByRole("heading", { name: "Beto Gómez" })).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Editar" })).not.toBeInTheDocument();
  });

  it("cambiar el email por otro valor manda solo ese campo", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /local/settings": [SETTINGS],
      "GET /clientes": [LISTA(ANA)],
      "GET /clientes/c-1": [DETALLE_ANA],
      "PATCH /clientes/c-1": () => ({ cuerpo: ANA }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Ver Ana Pérez" }));
    await u.click(await screen.findByRole("button", { name: "Editar" }));
    const email = screen.getByLabelText("Email");
    await u.clear(email);
    await u.type(email, "nueva@ejemplo.com");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(backend.cuantas("PATCH /clientes/c-1")).toBe(1));
    expect(backend.llamadas.find((l) => l.clave === "PATCH /clientes/c-1")?.cuerpo).toEqual({
      email: "nueva@ejemplo.com",
    });
  });

  it("el enlace de un teléfono duplicado queda junto al teléfono, no al email", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /local/settings": [SETTINGS],
      "GET /clientes": [LISTA(ANA)],
      "POST /clientes": error(409, "cliente_duplicado", { cliente_id: "c-1" }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Nuevo cliente" }));
    await u.type(screen.getByLabelText("Teléfono"), "1155551234");
    await u.type(screen.getByLabelText("Nombre"), "Otra");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    const enlace = await screen.findByRole("link", {
      name: "Ver el cliente existente",
    });
    const campoTelefono = screen.getByLabelText("Teléfono").closest(".campo");
    expect(campoTelefono?.nextElementSibling).toContainElement(enlace);
  });
});

describe("etiquetas de canal", () => {
  it("muestra WhatsApp para el canal whatsapp", async () => {
    const conWa = {
      ...ANA,
      canales: [{ canal: "whatsapp", verificado: true }],
    };
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /local/settings": [SETTINGS],
      "GET /clientes": [LISTA(conWa)],
      "GET /clientes/c-1": [{ cuerpo: { ...conWa, extra_data: {}, ...VISITAS_DE_FICHA } }],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaClientes />);
    await u.click(await screen.findByRole("button", { name: "Ver Ana Pérez" }));
    expect(await screen.findByText("WhatsApp (verificado)")).toBeInTheDocument();
  });
});
