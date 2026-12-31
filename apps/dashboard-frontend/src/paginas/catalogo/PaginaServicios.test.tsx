import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mirarComoQuedo } from "../../test/sinSaber";
import { instalarBackend, retenida, sesionDe } from "../../test/falsoBackend";
import { montarPantalla } from "../../test/montar";
import { PaginaServicios } from "./PaginaServicios";

afterEach(() => vi.unstubAllGlobals());

const CORTE = { id: "s-1", name: "Corte", duration_minutes: 30, price: "15000.00", deposit_amount: null, is_active: true };
const OWNER = sesionDe({ is_owner: true, aal: "aal2" });

describe("PaginaServicios", () => {
  it("crea un servicio con precio y duración y recarga la lista", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /servicios": [
        { cuerpo: [CORTE] },
        { cuerpo: [CORTE, { ...CORTE, id: "s-2", name: "Barba", price: "8000.50", duration_minutes: 20 }] },
      ],
      "POST /servicios": () => ({ status: 201, cuerpo: {} }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);

    expect(await screen.findByText("Corte")).toBeInTheDocument();
    await u.click(await screen.findByRole("button", { name: "Nuevo servicio" }));
    await u.type(screen.getByLabelText("Nombre"), "Barba");
    await u.type(screen.getByLabelText("Duración (minutos)"), "20");
    await u.type(screen.getByLabelText("Precio"), "8000,50");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByText("Guardado")).toHaveAttribute("role", "status");
    await u.click(screen.getByRole("button", { name: "Volver a Servicios" }));

    expect(await screen.findByText("Barba")).toBeInTheDocument();
    const alta = backend.llamadas.find((l) => l.clave === "POST /servicios");
    expect(alta?.cuerpo).toEqual({ name: "Barba", duration_minutes: 20, price: "8000.50", is_active: true });
    expect(alta?.credentials).toBe("include");
  });

  it("valida los campos antes de enviar", async () => {
    const backend = instalarBackend({ "GET /auth/sesion": [OWNER], "GET /servicios": [{ cuerpo: [] }] });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);
    await u.click(await screen.findByRole("button", { name: "Nuevo servicio" }));
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(screen.getByLabelText("Nombre")).toHaveAccessibleDescription("Ingresá el nombre del servicio");
    expect(screen.getByLabelText("Duración (minutos)")).toBeInvalid();
    expect(backend.cuantas("POST /servicios")).toBe(0);
  });

  it("un 422 valor_invalido del backend se muestra junto al campo", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /servicios": [{ cuerpo: [] }],
      "POST /servicios": () => ({
        status: 422,
        cuerpo: { detail: { codigo: "valor_invalido", mensaje: "El precio no puede ser negativo." } },
      }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);
    await u.click(await screen.findByRole("button", { name: "Nuevo servicio" }));
    await u.type(screen.getByLabelText("Nombre"), "Corte");
    await u.type(screen.getByLabelText("Duración (minutos)"), "30");
    await u.type(screen.getByLabelText("Precio"), "100");
    await u.click(screen.getByRole("button", { name: "Guardar" }));

    const precio = screen.getByLabelText("Precio");
    const alerta = await within(precio.closest(".campo") as HTMLElement).findByRole("alert");
    expect(alerta).toHaveTextContent("El precio no puede ser negativo.");
    expect(precio).toHaveAccessibleDescription("El precio no puede ser negativo.");
    expect(screen.getByLabelText("Nombre")).toBeValid();
  });

  it("un 422 parametros_invalidos se muestra como mensaje general", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /servicios": [{ cuerpo: [CORTE] }],
      "PATCH /servicios/s-1": () => ({
        status: 422,
        cuerpo: { detail: { codigo: "parametros_invalidos", mensaje: "Los parámetros del pedido no son válidos." } },
      }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);
    await u.click(await screen.findByRole("button", { name: /^Corte/ }));
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Los parámetros del pedido no son válidos.");
  });

  it("un 422 con el formato viejo (lista) muestra un mensaje genérico y deja el formulario usable", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /servicios": [{ cuerpo: [CORTE] }],
      "PATCH /servicios/s-1": () => ({
        status: 422,
        cuerpo: { detail: [{ loc: ["body", "price"], msg: "valor inválido" }] },
      }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);
    await u.click(await screen.findByRole("button", { name: /^Corte/ }));
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Revisá los datos ingresados");
    expect(screen.getByRole("button", { name: "Guardar" })).toBeEnabled();
  });

  it("editar envía el servicio modificado", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /servicios": [{ cuerpo: [CORTE] }],
      "PATCH /servicios/s-1": () => ({ cuerpo: {} }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);
    await u.click(await screen.findByRole("button", { name: /^Corte/ }));
    const precio = screen.getByLabelText("Precio");
    expect(precio).toHaveValue("15000.00");
    await u.clear(precio);
    await u.type(precio, "16000");
    await u.click(screen.getByLabelText(/Activo/));
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(backend.cuantas("PATCH /servicios/s-1")).toBe(1));
    expect(backend.llamadas.find((l) => l.clave === "PATCH /servicios/s-1")?.cuerpo).toEqual({
      name: "Corte",
      duration_minutes: 30,
      price: "16000",
      is_active: false,
    });
  });

  it("borrar con 409 en_uso explica que hay que desactivarlo", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /servicios": [{ cuerpo: [CORTE] }],
      "DELETE /servicios/s-1": () => ({
        status: 409,
        cuerpo: { detail: { codigo: "en_uso", mensaje: "El registro está en uso." } },
      }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);
    await u.click(await screen.findByRole("button", { name: /^Corte/ }));
    await u.click(screen.getByRole("button", { name: "Eliminar servicio" }));
    await u.click(screen.getByRole("button", { name: "Sí, eliminar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/desactivalo/);
    expect(screen.getByRole("dialog", { name: "¿Eliminar Corte?" })).toBeInTheDocument();
  });

  it("borrar un servicio sin uso lo quita de la lista", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /servicios": [{ cuerpo: [CORTE] }, { cuerpo: [] }],
      "DELETE /servicios/s-1": [{ status: 204 }],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);
    await u.click(await screen.findByRole("button", { name: /^Corte/ }));
    await u.click(screen.getByRole("button", { name: "Eliminar servicio" }));
    await u.click(screen.getByRole("button", { name: "Sí, eliminar" }));
    expect(await screen.findByText("Cargá tu primer servicio.")).toBeInTheDocument();
  });

  it("sin el permiso edit_prices no aparecen los controles de precio", async () => {
    instalarBackend({
      "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["manage_staff"] })],
      "GET /servicios": [{ cuerpo: [CORTE] }],
    });
    montarPantalla(<PaginaServicios />);
    expect(await screen.findByText("Corte")).toBeInTheDocument();
    expect(screen.getByText("Esta parte la maneja quien administra el negocio.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Nuevo servicio" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("con edit_prices (sin ser owner) aparecen los controles", async () => {
    instalarBackend({
      "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["edit_prices"] })],
      "GET /servicios": [{ cuerpo: [CORTE] }],
    });
    montarPantalla(<PaginaServicios />);
    expect(await screen.findByRole("button", { name: "Nuevo servicio" })).toBeInTheDocument();
  });

  it("el error de carga dice lo del diseño y permite reintentar", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /servicios": [{ status: 500, cuerpo: { detail: { codigo: "x", mensaje: "Falló la carga" } } }, { cuerpo: [CORTE] }],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Algo se trabó.No pudimos cargar los servicios. Tus turnos siguen guardados.");
    await u.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByText("Corte")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Servicios" })).toHaveFocus();
  });

  it("la fila muestra duración y precio, y el pausado lo dice", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /servicios": [{ cuerpo: [CORTE, { ...CORTE, id: "s-2", name: "Color", price: "8000.50", is_active: false }] }],
    });
    montarPantalla(<PaginaServicios />);
    expect((await screen.findByRole("button", { name: /^Corte/ })).textContent).toMatch(/30 min · \$\s15\.000›/);
    expect(screen.getByRole("button", { name: /^Color/ }).textContent).toMatch(/30 min · \$\s8\.000,50 · pausado/);
  });

  it("mientras carga marca aria-busy y los bloques recién aparecen a los 300 ms, sin anunciar errores", async () => {
    vi.useFakeTimers();
    try {
      instalarBackend({ "GET /auth/sesion": [OWNER], "GET /servicios": () => new Promise<never>(() => {}) });
      montarPantalla(<PaginaServicios />);
      await act(() => vi.advanceTimersByTimeAsync(100));
      const cargando = screen.getByRole("status");
      expect(cargando).toHaveAttribute("aria-busy", "true");
      expect(cargando.querySelectorAll(".lista-bloque")).toHaveLength(0);
      await act(() => vi.advanceTimersByTimeAsync(300));
      expect(cargando.querySelectorAll(".lista-bloque")).toHaveLength(3);
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("un 403 al cargar no es un error: la parte es de quien administra", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /servicios": [{ status: 403 }] });
    montarPantalla(<PaginaServicios />);
    // Primero llegan la sesión (dueña: puede editar) y recién después el rechazo de la lista.
    expect(await screen.findByRole("heading", { name: "Servicios" })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("status")).not.toBeInTheDocument());
    await waitFor(() => expect(screen.getByText("Esta parte la maneja quien administra el negocio.")).toBeInTheDocument());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("guardando: el botón lo dice y no se puede tocar de nuevo", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /servicios": [{ cuerpo: [CORTE] }],
      "PATCH /servicios/s-1": () => new Promise<never>(() => {}),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);
    await u.click(await screen.findByRole("button", { name: /^Corte/ }));
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(screen.getByRole("button", { name: "Guardando…" })).toBeDisabled();
    expect(screen.getByLabelText("Nombre")).toBeDisabled();
  });

  it.each([
    ["sin conexión", () => Promise.reject(new TypeError("red")), "No se guardó. Probá de nuevo."],
    ["un 500", () => ({ status: 500 }), "No se guardó. Probá de nuevo."],
    ["un 429", () => ({ status: 429, cuerpo: { detail: { codigo: "demasiados", mensaje: "Demasiados pedidos." } } }), "Demasiados pedidos."],
    ["un 403", () => ({ status: 403 }), "No tenés permiso para hacer este cambio"],
  ])("guardado fallido por %s: avisa, lleva el foco al aviso y conserva lo escrito", async (_caso, respuesta, texto) => {
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /servicios": [{ cuerpo: [CORTE] }], "PATCH /servicios/s-1": respuesta });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);
    await u.click(await screen.findByRole("button", { name: /^Corte/ }));
    await u.type(screen.getByLabelText("Nombre"), " nuevo");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    if (texto === "No se guardó. Probá de nuevo.") {
      await mirarComoQuedo(u);
      expect(screen.getByRole("heading", { name: "Servicios" })).toHaveFocus();
      return;
    }
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(texto);
    expect(alerta).toHaveFocus();
    expect(screen.getByLabelText("Nombre")).toHaveValue("Corte nuevo");
  });

  it("un campo con error toma el foco y queda marcado", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /servicios": [{ cuerpo: [] }] });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);
    await u.click(await screen.findByRole("button", { name: "Nuevo servicio" }));
    expect(screen.getByRole("heading", { name: "Nuevo servicio" })).toHaveFocus();
    await u.type(screen.getByLabelText("Nombre"), "Barba");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(screen.getByLabelText("Duración (minutos)")).toHaveFocus();
    expect(screen.getByLabelText("Duración (minutos)")).toHaveAttribute("aria-invalid", "true");
  });

  it("el error de un servicio no aparece en otro, y la respuesta tardía no toca el que se abrió después", async () => {
    const lenta = retenida();
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /servicios": [{ cuerpo: [CORTE, { ...CORTE, id: "s-2", name: "Barba" }] }],
      "PATCH /servicios/s-1": lenta.manejador,
      "PATCH /servicios/s-2": () => ({ status: 409, cuerpo: { detail: { codigo: "x", mensaje: "Rechazado." } } }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);
    await u.click(await screen.findByRole("button", { name: /^Barba/ }));
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Volver a Servicios" }));
    expect(screen.getByRole("button", { name: /^Barba/ })).toHaveFocus();
    await u.click(screen.getByRole("button", { name: /^Corte/ }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await u.click(screen.getByRole("button", { name: "Volver a Servicios" }));
    await u.click(screen.getByRole("button", { name: /^Barba/ }));
    await lenta.responder({ status: 409, cuerpo: { detail: { codigo: "x", mensaje: "Rechazado." } } });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Barba" })).toHaveFocus();
  });

  it("volver con cambios pregunta; sin cambios, o ya guardados, no", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /servicios": [{ cuerpo: [CORTE] }],
      "PATCH /servicios/s-1": () => ({ cuerpo: CORTE }),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);
    await u.click(await screen.findByRole("button", { name: /^Corte/ }));
    // El mismo número escrito de otra forma no es un cambio.
    await u.clear(screen.getByLabelText("Precio"));
    await u.type(screen.getByLabelText("Precio"), "15000");
    await u.clear(screen.getByLabelText("Duración (minutos)"));
    await u.type(screen.getByLabelText("Duración (minutos)"), "030");
    await u.click(screen.getByRole("button", { name: "Volver a Servicios" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();

    await u.click(screen.getByRole("button", { name: /^Corte/ }));
    await u.type(screen.getByLabelText("Nombre"), "s");
    await u.click(screen.getByRole("button", { name: "Volver a Servicios" }));
    expect(screen.getByRole("alertdialog", { name: "Tenés cambios sin guardar." })).toBeInTheDocument();
    await u.keyboard("{Escape}");
    expect(screen.getByLabelText("Nombre")).toHaveValue("Cortes");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByRole("status")).toHaveFocus();
    await u.click(screen.getByRole("button", { name: "Volver a Servicios" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Servicios" })).toBeInTheDocument();
  });

  it("un alta con cambios también pregunta, y salir igual los descarta", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /servicios": [{ cuerpo: [] }] });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);
    await u.click(await screen.findByRole("button", { name: "Nuevo servicio" }));
    await u.type(screen.getByLabelText("Nombre"), "Barba");
    await u.click(screen.getByRole("button", { name: "Volver a Servicios" }));
    await u.click(screen.getByRole("button", { name: "Salir igual" }));
    expect(screen.getByRole("button", { name: "Nuevo servicio" })).toHaveFocus();
  });

  it("los errores de duración y precio dicen qué se espera, y el formulario tiene nombre", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /servicios": [{ cuerpo: [] }] });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);
    await u.click(await screen.findByRole("button", { name: "Nuevo servicio" }));
    expect(screen.getByRole("form", { name: "Nuevo servicio" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Volver a Servicios" })).toHaveTextContent("‹ Servicios");
    expect(screen.getByRole("checkbox", { name: "Activo (se ofrece a los clientes)" })).toBeChecked();
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(screen.getByLabelText("Duración (minutos)")).toHaveAccessibleDescription(
      "Ingresá una duración en minutos (entero mayor a 0)",
    );
    expect(screen.getByLabelText("Precio")).toHaveAccessibleDescription(
      "Ingresá un precio válido (por ejemplo 15000 o 15000,50)",
    );
    expect(screen.getByLabelText("Precio")).toHaveAttribute("aria-invalid", "true");
  });

  it.each([
    ["sin conexión", () => Promise.reject(new TypeError("red")), "No se guardó. Probá de nuevo."],
    ["un 500", () => ({ status: 500 }), "No se guardó. Probá de nuevo."],
    ["un 429", () => ({ status: 429, cuerpo: { detail: { codigo: "d", mensaje: "Demasiados pedidos." } } }), "Demasiados pedidos."],
    ["un 403", () => ({ status: 403 }), "No tenés permiso para hacer este cambio"],
  ])("un alta que falla por %s: aviso con foco y queda lo escrito", async (_caso, respuesta, texto) => {
    instalarBackend({ "GET /auth/sesion": [OWNER], "GET /servicios": [{ cuerpo: [] }], "POST /servicios": respuesta });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);
    await u.click(await screen.findByRole("button", { name: "Nuevo servicio" }));
    await u.type(screen.getByLabelText("Nombre"), "Barba");
    await u.type(screen.getByLabelText("Duración (minutos)"), "20");
    await u.type(screen.getByLabelText("Precio"), "100");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    if (texto === "No se guardó. Probá de nuevo.") {
      await mirarComoQuedo(u);
      expect(screen.getByRole("heading", { name: "Servicios" })).toHaveFocus();
      return;
    }
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(texto);
    await waitFor(() => expect(alerta).toHaveFocus());
    expect(screen.getByLabelText("Nombre")).toHaveValue("Barba");
    expect(screen.getByRole("heading", { name: "Nuevo servicio" })).toBeInTheDocument();
  });

  it("mientras guarda una edición tampoco se puede eliminar", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /servicios": [{ cuerpo: [CORTE] }],
      "PATCH /servicios/s-1": () => new Promise<never>(() => {}),
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);
    await u.click(await screen.findByRole("button", { name: /^Corte/ }));
    expect(screen.getByRole("form", { name: "Editar servicio" })).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(screen.getByRole("button", { name: "Eliminar servicio" })).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: "Activo (se ofrece a los clientes)" })).toBeDisabled();
  });

  it.each([
    ["un alta", "POST /servicios", "Nuevo servicio"],
    ["una edición", "PATCH /servicios/s-1", /^Corte/],
  ])("%s que responde cuando ya se salió actualiza la lista y no mueve la pantalla", async (_caso, pedido, abre) => {
    const lenta = retenida();
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "GET /servicios": [{ cuerpo: [CORTE] }, { cuerpo: [{ ...CORTE, id: "s-9", name: "Guardado tarde" }] }],
      [pedido]: lenta.manejador,
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaServicios />);
    await u.click(await screen.findByRole("button", { name: abre }));
    await u.clear(screen.getByLabelText("Nombre"));
    await u.type(screen.getByLabelText("Nombre"), "Barba");
    if (pedido.startsWith("POST")) {
      await u.type(screen.getByLabelText("Duración (minutos)"), "20");
      await u.type(screen.getByLabelText("Precio"), "100");
    }
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await u.click(screen.getByRole("button", { name: "Volver a Servicios" }));
    await u.click(screen.getByRole("button", { name: "Salir igual" }));
    await lenta.responder({ cuerpo: {} });
    expect(await screen.findByRole("button", { name: /^Guardado tarde/ })).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});
