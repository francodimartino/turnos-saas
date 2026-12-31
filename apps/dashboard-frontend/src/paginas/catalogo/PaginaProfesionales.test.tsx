import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mirarComoQuedo } from "../../test/sinSaber";
import { instalarBackend, retenida, sesionDe } from "../../test/falsoBackend";
import { montarPantalla } from "../../test/montar";
import { PaginaProfesionales } from "./PaginaProfesionales";

afterEach(() => vi.unstubAllGlobals());

const ANA = { id: "p-1", name: "Ana", is_active: true, tenant_user_id: null };
const CORTE = { id: "s-1", name: "Corte", duration_minutes: 30, price: "15000.00", deposit_amount: null, is_active: true };
const TINTURA = { ...CORTE, id: "s-2", name: "Tintura" };
const OWNER = sesionDe({ is_owner: true, aal: "aal2" });
const USUARIO = "0b0f2c3e-1a2b-4c3d-8e9f-1234567890ab";
const SIN_CONECTAR = {
  cuerpo: { profesional_id: "p-1", conectado: false, conectado_desde: null, google_configurado: true, puede_conectar: true },
};
const ASIGNACION = (service_id: string, confirmation_mode: string) => ({
  professional_id: "p-1",
  service_id,
  confirmation_mode,
});

describe("PaginaProfesionales", () => {
  it("crea un profesional con usuario vinculado opcional", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [
        { cuerpo: [ANA] },
        { cuerpo: [ANA, { ...ANA, id: "p-2", name: "Beto", tenant_user_id: USUARIO }] },
      ],
      "POST /profesionales": () => ({ status: 201, cuerpo: {} }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: "Nuevo profesional" }));
    await u.type(screen.getByLabelText("Nombre"), "Beto");
    await u.type(screen.getByLabelText("Usuario vinculado (opcional)"), USUARIO);
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Volver a Profesionales" }));
    expect(await screen.findByText("Beto")).toBeInTheDocument();
    expect(backend.llamadas.find((l) => l.clave === "POST /profesionales")?.cuerpo).toEqual({
      name: "Beto",
      tenant_user_id: USUARIO,
      is_active: true,
    });
  });

  it("el usuario vinculado se puede omitir y se valida su formato", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [] }],
      "POST /profesionales": () => ({ status: 201, cuerpo: {} }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: "Nuevo profesional" }));
    await u.type(screen.getByLabelText("Nombre"), "Carla");
    await u.type(screen.getByLabelText("Usuario vinculado (opcional)"), "no-es-un-uuid");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(screen.getByLabelText("Usuario vinculado (opcional)")).toHaveAccessibleDescription(/formato válido/);
    await u.clear(screen.getByLabelText("Usuario vinculado (opcional)"));
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(backend.cuantas("POST /profesionales")).toBe(1));
    expect(backend.llamadas.find((l) => l.clave === "POST /profesionales")?.cuerpo).toMatchObject({
      tenant_user_id: null,
    });
  });

  it("un error del backend sobre la cuenta vinculada se muestra junto a ese campo", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [] }],
      "POST /profesionales": () => ({
        status: 422,
        cuerpo: {
          detail: { codigo: "valor_invalido", mensaje: "Esa cuenta de staff ya está vinculada a otro profesional." },
        },
      }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: "Nuevo profesional" }));
    await u.type(screen.getByLabelText("Nombre"), "Beto");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    const campo = await screen.findByLabelText("Usuario vinculado (opcional)");
    await waitFor(() => expect(campo).toHaveAccessibleDescription(/ya está vinculada/));
  });

  async function abrirAna(u: ReturnType<typeof userEvent.setup>) {
    await u.click(await screen.findByRole("button", { name: /^Ana/ }));
  }
  /** La casilla se habilita recién cuando se sabe qué hace (y que se puede editar). */
  async function corteListo() {
    const casilla = await screen.findByRole("checkbox", { name: "Corte" });
    await waitFor(() => expect(casilla).toBeEnabled());
    return casilla;
  }
  const modos = (servicio: string) => screen.getByRole("radiogroup", { name: `Cómo se confirma ${servicio}` });

  it("marca lo que hace y cómo se confirma, sin ofrecer seña, y lo manda recién al guardar", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales/p-1/calendar": [SIN_CONECTAR],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      "GET /servicios": [{ cuerpo: [CORTE, TINTURA] }],
      "GET /profesionales/p-1/servicios": [{ cuerpo: [ASIGNACION("s-2", "auto")] }],
      "PUT /profesionales/p-1/servicios/s-1": () => ({ cuerpo: {} }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await abrirAna(u);
    const corte = await corteListo();
    expect(corte).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Tintura" })).toBeChecked();
    expect(within(modos("Tintura")).getByRole("radio", { name: "Se confirma solo" })).toBeChecked();
    await u.click(corte);
    expect(within(modos("Corte")).getAllByRole("radio")).toHaveLength(2);
    await u.click(within(modos("Corte")).getByRole("radio", { name: "Lo apruebo yo" }));
    expect(backend.cuantas("PUT /profesionales/p-1/servicios/s-1")).toBe(0);
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
    expect(backend.llamadas.find((l) => l.clave === "PUT /profesionales/p-1/servicios/s-1")?.cuerpo).toEqual({
      confirmation_mode: "approval",
    });
    // Solo cambió la asignación: la ficha no se vuelve a mandar y lo guardado ya no cuenta como cambio.
    expect(backend.cuantas("PATCH /profesionales/p-1")).toBe(0);
    await u.click(screen.getByRole("button", { name: "Volver a Profesionales" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("quitar un servicio lo desasigna; si no se sabe cómo salió, se mira antes de repetir", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales/p-1/calendar": [SIN_CONECTAR],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      "GET /servicios": [{ cuerpo: [CORTE] }],
      "GET /profesionales/p-1/servicios": [{ cuerpo: [ASIGNACION("s-1", "auto")] }],
      "DELETE /profesionales/p-1/servicios/s-1": [{ status: 500 }, { status: 204 }],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await abrirAna(u);
    await u.click(await corteListo());
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await mirarComoQuedo(u);
    expect(screen.getByRole("heading", { name: "Profesionales" })).toHaveFocus();
    expect(backend.cuantas("DELETE /profesionales/p-1/servicios/s-1")).toBe(1);
  });

  it("marcar un servicio es un cambio sin guardar", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales/p-1/calendar": [SIN_CONECTAR],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      "GET /servicios": [{ cuerpo: [CORTE] }],
      "GET /profesionales/p-1/servicios": [{ cuerpo: [] }],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await abrirAna(u);
    await u.click(await corteListo());
    await u.click(screen.getByRole("button", { name: "Volver a Profesionales" }));
    expect(screen.getByRole("alertdialog", { name: "Tenés cambios sin guardar." })).toBeInTheDocument();
  });

  it("borrar con 409 en_uso explica que hay que desactivarlo", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales/p-1/calendar": [SIN_CONECTAR],
      "GET /servicios": [{ cuerpo: [] }],
      "GET /profesionales/p-1/servicios": [{ cuerpo: [] }],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      "DELETE /profesionales/p-1": () => ({ status: 409, cuerpo: { detail: { codigo: "en_uso", mensaje: "en uso" } } }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await abrirAna(u);
    await u.click(await screen.findByRole("button", { name: "Eliminar profesional" }));
    await u.click(screen.getByRole("button", { name: "Sí, eliminar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/desactivalo/);
  });

  it("vacío: invita a sumar; carga fallida: el texto del diseño", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /profesionales": [{ cuerpo: [] }] });
    const { unmount } = montarPantalla(<PaginaProfesionales />);
    expect(await screen.findByText("Sumá a quien atiende.")).toBeInTheDocument();
    unmount();
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /profesionales": [{ status: 500 }] });
    montarPantalla(<PaginaProfesionales />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Algo se trabó.No pudimos cargar los profesionales. Tus turnos siguen guardados.");
  });

  it("sin manage_staff no hay altas, guardado ni borrado y nada se puede cambiar", async () => {
    instalarBackend({
      "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["edit_prices"] })],
      "GET /profesionales": [{ cuerpo: [ANA] }],
      "GET /servicios": [{ cuerpo: [CORTE] }],
      "GET /profesionales/p-1/servicios": [{ cuerpo: [] }],
      "GET /profesionales/p-1/calendar": [{ status: 403 }],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    expect(await screen.findByText("Esta parte la maneja quien administra el negocio.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Nuevo profesional" })).not.toBeInTheDocument();
    await abrirAna(u);
    expect(await screen.findByRole("checkbox", { name: "Corte" })).toBeDisabled();
    expect(screen.getByLabelText("Nombre")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Guardar" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Eliminar profesional" })).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("para un staff no owner el formulario no ofrece la cuenta vinculada ni la envía, y la fila la sigue mostrando", async () => {
    const VINCULADA = { ...ANA, id: "p-2", name: "Beto", tenant_user_id: USUARIO };
    const backend = instalarBackend({
      "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["manage_staff"] })],
      "GET /profesionales": [{ cuerpo: [ANA, VINCULADA] }, { cuerpo: [ANA, VINCULADA] }, { cuerpo: [ANA, { ...VINCULADA, name: "Beto B" }] }],
      "POST /profesionales": () => ({ status: 201, cuerpo: { ...ANA, id: "p-3", name: "Carla" } }),
      "PATCH /profesionales/p-2": () => ({ status: 200, cuerpo: {} }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    expect(await screen.findByText("Usuario vinculado")).toBeInTheDocument();
    expect(screen.getByText("Sin usuario")).toBeInTheDocument();
    await u.click(await screen.findByRole("button", { name: "Nuevo profesional" }));
    expect(screen.queryByLabelText("Usuario vinculado (opcional)")).not.toBeInTheDocument();
    await u.type(screen.getByLabelText("Nombre"), "Carla");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(backend.cuantas("POST /profesionales")).toBe(1));
    expect(backend.llamadas.find((l) => l.clave === "POST /profesionales")?.cuerpo).toEqual({
      name: "Carla",
      is_active: true,
    });
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Volver a Profesionales" }));
    await u.click(await screen.findByRole("button", { name: /^Beto/ }));
    expect(screen.queryByLabelText("Usuario vinculado (opcional)")).not.toBeInTheDocument();
    await u.type(screen.getByLabelText("Nombre"), " B");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(backend.cuantas("PATCH /profesionales/p-2")).toBe(1));
    const cuerpo = backend.llamadas.find((l) => l.clave === "PATCH /profesionales/p-2")?.cuerpo as Record<string, unknown>;
    expect(cuerpo).toEqual({ name: "Beto B", is_active: true });
    expect(cuerpo).not.toHaveProperty("tenant_user_id");
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Volver a Profesionales" }));
    expect(await screen.findByText("Beto B")).toBeInTheDocument();
  });

  const FALLAS = [
    ["sin conexión", () => Promise.reject(new TypeError("red")), "No se guardó. Probá de nuevo."],
    ["un 500", () => ({ status: 500 }), "No se guardó. Probá de nuevo."],
    ["un 429", () => ({ status: 429, cuerpo: { detail: { codigo: "d", mensaje: "Demasiados pedidos." } } }), "Demasiados pedidos."],
    ["un 403", () => ({ status: 403 }), "No tenés permiso para hacer este cambio"],
  ] as const;
  const FICHA = {
    "GET /auth/sesion": [OWNER],
    "GET /profesionales": [{ cuerpo: [ANA] }],
    "GET /profesionales/p-1/calendar": [SIN_CONECTAR],
    "GET /servicios": [{ cuerpo: [CORTE] }],
    "GET /profesionales/p-1/servicios": [{ cuerpo: [ASIGNACION("s-1", "auto")] }],
  };

  it.each(FALLAS)("guardar la ficha falla por %s: aviso con foco y queda lo escrito", async (_caso, respuesta, texto) => {
    instalarBackend({ ...FICHA, "PATCH /profesionales/p-1": respuesta });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await abrirAna(u);
    await corteListo();
    await u.type(screen.getByLabelText("Nombre"), " María");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    if (texto === "No se guardó. Probá de nuevo.") {
      await mirarComoQuedo(u);
      expect(screen.getByRole("heading", { name: "Profesionales" })).toHaveFocus();
      return;
    }
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(texto);
    await waitFor(() => expect(alerta).toHaveFocus());
    expect(screen.getByLabelText("Nombre")).toHaveValue("Ana María");
    expect(screen.queryByText("Guardado")).not.toBeInTheDocument();
  });

  it.each(FALLAS)("un alta que falla por %s: aviso con foco y queda lo escrito", async (_caso, respuesta, texto) => {
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /profesionales": [{ cuerpo: [] }], "POST /profesionales": respuesta });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: "Nuevo profesional" }));
    await u.type(screen.getByLabelText("Nombre"), "Carla");
    await u.type(screen.getByLabelText("Usuario vinculado (opcional)"), USUARIO);
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    if (texto === "No se guardó. Probá de nuevo.") {
      await mirarComoQuedo(u);
      expect(screen.getByRole("heading", { name: "Profesionales" })).toHaveFocus();
      return;
    }
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(texto);
    await waitFor(() => expect(alerta).toHaveFocus());
    expect(screen.getByLabelText("Nombre")).toHaveValue("Carla");
    expect(screen.getByLabelText("Usuario vinculado (opcional)")).toHaveValue(USUARIO);
    expect(screen.getByRole("heading", { name: "Nuevo profesional" })).toBeInTheDocument();
  });

  it("los errores de campo marcan el campo y le dan el foco", async () => {
    const backend = instalarBackend({ "GET /auth/sesion": [OWNER], "GET /profesionales": [{ cuerpo: [] }] });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: "Nuevo profesional" }));
    expect(screen.getByRole("heading", { name: "Nuevo profesional" })).toHaveFocus();
    expect(screen.getByRole("heading", { name: "Datos" })).toBeInTheDocument();
    expect(screen.getByRole("form", { name: "Nuevo profesional" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Volver a Profesionales" })).toHaveTextContent("‹ Profesionales");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    const nombre = screen.getByLabelText("Nombre");
    await waitFor(() => expect(nombre).toHaveFocus());
    expect(nombre).toHaveAttribute("aria-invalid", "true");
    expect(nombre).toHaveAccessibleDescription("Ingresá el nombre del profesional");
    const usuario = screen.getByLabelText("Usuario vinculado (opcional)");
    expect(usuario).toHaveAccessibleDescription(
      "Identificador de la cuenta de staff que atiende con este perfil. Dejalo vacío si no tiene cuenta.",
    );
    await u.type(nombre, "Carla");
    await u.type(usuario, "x");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(usuario).toHaveFocus());
    expect(usuario).toHaveAttribute("aria-invalid", "true");
    expect(usuario).toHaveAccessibleDescription(/El identificador de usuario no tiene un formato válido$/);
    expect(backend.cuantas("POST /profesionales")).toBe(0);
  });

  it("guardando los datos: lo dice y no se puede tocar Datos, Qué hace ni eliminar", async () => {
    instalarBackend({ ...FICHA, "PATCH /profesionales/p-1": () => new Promise<never>(() => {}) });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await abrirAna(u);
    await corteListo();
    expect(screen.getByRole("form", { name: "Editar profesional" })).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(screen.getByRole("button", { name: "Guardando…" })).toBeDisabled();
    expect(screen.getByLabelText("Nombre")).toBeDisabled();
    expect(screen.getByLabelText("Usuario vinculado (opcional)")).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: "Activo (recibe turnos)" })).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: "Corte" })).toBeDisabled();
    for (const radio of within(modos("Corte")).getAllByRole("radio")) expect(radio).toBeDisabled();
    expect(screen.getByRole("button", { name: "Eliminar profesional" })).toBeDisabled();
  });

  it("guardando Qué hace: lo dice y no se puede cambiar mientras tanto", async () => {
    instalarBackend({ ...FICHA, "PUT /profesionales/p-1/servicios/s-1": () => new Promise<never>(() => {}) });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await abrirAna(u);
    await corteListo();
    await u.click(within(modos("Corte")).getByRole("radio", { name: "Lo apruebo yo" }));
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(screen.getByRole("button", { name: "Guardando…" })).toBeDisabled();
    expect(screen.getByRole("group", { name: "Qué hace" })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Corte" })).toBeDisabled();
    for (const radio of within(modos("Corte")).getAllByRole("radio")) expect(radio).toBeDisabled();
  });

  it("un servicio con seña lo dice y esa opción no se puede elegir", async () => {
    instalarBackend({ ...FICHA, "GET /profesionales/p-1/servicios": [{ cuerpo: [ASIGNACION("s-1", "deposit")] }] });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await abrirAna(u);
    expect(await screen.findByRole("radio", { name: "Con seña (no disponible)" })).toBeDisabled();
  });

  it("la fila de un profesional inactivo lo dice", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /profesionales": [{ cuerpo: [{ ...ANA, is_active: false }] }] });
    montarPantalla(<PaginaProfesionales />);
    expect(await screen.findByText("Sin usuario · inactivo")).toBeInTheDocument();
  });

  it("un alta que responde cuando ya se salió aparece igual en la lista y no mueve la pantalla", async () => {
    const lenta = retenida();
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /profesionales": [{ cuerpo: [ANA] }, { cuerpo: [ANA, { ...ANA, id: "p-2", name: "Carla" }] }],
      "POST /profesionales": lenta.manejador,
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await u.click(await screen.findByRole("button", { name: "Nuevo profesional" }));
    await u.type(screen.getByLabelText("Nombre"), "Carla");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await u.click(screen.getByRole("button", { name: "Volver a Profesionales" }));
    await u.click(screen.getByRole("button", { name: "Salir igual" }));
    await lenta.responder({ status: 201, cuerpo: { ...ANA, id: "p-2", name: "Carla" } });
    expect(await screen.findByRole("button", { name: /^Carla/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Nuevo profesional" })).toHaveFocus();
  });

  it("vincular y editar que responden cuando ya se salió actualizan la lista", async () => {
    const lenta = retenida();
    instalarBackend({
      ...FICHA,
      "GET /profesionales": [{ cuerpo: [ANA] }, { cuerpo: [{ ...ANA, tenant_user_id: USUARIO }] }],
      "PATCH /profesionales/p-1": lenta.manejador,
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaProfesionales />);
    await abrirAna(u);
    await u.type(await screen.findByLabelText("Usuario vinculado (opcional)"), USUARIO);
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await u.click(screen.getByRole("button", { name: "Volver a Profesionales" }));
    await u.click(screen.getByRole("button", { name: "Salir igual" }));
    await lenta.responder({ cuerpo: {} });
    expect(await screen.findByText("Usuario vinculado")).toBeInTheDocument();
  });
});
