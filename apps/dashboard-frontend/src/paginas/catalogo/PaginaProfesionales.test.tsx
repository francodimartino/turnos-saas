import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, sesionDe } from "../../test/falsoBackend";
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
    const corte = await screen.findByRole("checkbox", { name: "Corte" });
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

  it("quitar un servicio lo desasigna; si falla queda lo marcado y se puede volver a guardar", async () => {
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
    await u.click(await screen.findByRole("checkbox", { name: "Corte" }));
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No se guardó. Probá de nuevo.");
    expect(screen.getByRole("checkbox", { name: "Corte" })).not.toBeChecked();
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
    expect(backend.cuantas("DELETE /profesionales/p-1/servicios/s-1")).toBe(2);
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
    await u.click(await screen.findByRole("checkbox", { name: "Corte" }));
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
    await u.click(screen.getByRole("button", { name: "Eliminar profesional" }));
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
    await u.click(screen.getByRole("button", { name: "Nuevo profesional" }));
    expect(screen.queryByLabelText("Usuario vinculado (opcional)")).not.toBeInTheDocument();
    await u.type(screen.getByLabelText("Nombre"), "Carla");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(backend.cuantas("POST /profesionales")).toBe(1));
    expect(backend.llamadas.find((l) => l.clave === "POST /profesionales")?.cuerpo).toEqual({
      name: "Carla",
      is_active: true,
    });
    await u.click(await screen.findByRole("button", { name: "Volver a Profesionales" }));
    await u.click(await screen.findByRole("button", { name: /^Beto/ }));
    expect(screen.queryByLabelText("Usuario vinculado (opcional)")).not.toBeInTheDocument();
    await u.type(screen.getByLabelText("Nombre"), " B");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(backend.cuantas("PATCH /profesionales/p-2")).toBe(1));
    const cuerpo = backend.llamadas.find((l) => l.clave === "PATCH /profesionales/p-2")?.cuerpo as Record<string, unknown>;
    expect(cuerpo).toEqual({ name: "Beto B", is_active: true });
    expect(cuerpo).not.toHaveProperty("tenant_user_id");
    await u.click(await screen.findByRole("button", { name: "Volver a Profesionales" }));
    expect(await screen.findByText("Beto B")).toBeInTheDocument();
  });
});
