import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { seccionesVisibles } from "../../layout/permisos";
import { SECCIONES } from "../../layout/secciones";
import { instalarBackend, sesionDe, type RespuestaFalsa } from "../../test/falsoBackend";
import { montarConSesion } from "../../test/montar";
import { CancelacionEnBloque } from "./CancelacionEnBloque";
import { mensajeDeCancelacion, validarEmail, validarMotivo } from "./reglasCancelacion";
import { ErrorApi } from "../../api/cliente";

afterEach(() => vi.unstubAllGlobals());

const OWNER = sesionDe({ is_owner: true, aal: "aal2" });
const CON_PERMISO = sesionDe({ is_owner: false, aal: "aal1", permisos: ["approve_bookings"] });
const SIN_PERMISO = sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings"] });
const RUTA = "POST /turnos/cancelar-por-email";

const salida = (extra: Record<string, unknown>): RespuestaFalsa => ({
  cuerpo: { confirmada: false, cantidad: 0, tope: 50, canceladas: 0, omitidas: 0, restantes: 0, turnos: [], ...extra },
});
const turno = (id: string, extra: Record<string, unknown> = {}) => ({
  id,
  aviso: "programado",
  calendario: { estado: "sincronizado" },
  ...extra,
});
const fallo = (status: number, codigo: string): RespuestaFalsa => ({
  status,
  cuerpo: { detail: { codigo, mensaje: "TEXTO-DEL-SERVIDOR" } },
});

async function buscar(u: ReturnType<typeof userEvent.setup>, email = "ana@ejemplo.com") {
  await u.type(await screen.findByLabelText("Email del cliente"), email);
  await u.click(screen.getByRole("button", { name: "Buscar turnos" }));
}

describe("camino feliz", () => {
  it("vista previa, confirmación con motivo y cantidad, y resultado; no cancela antes de confirmar", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      [RUTA]: [
        salida({ cantidad: 2 }),
        salida({ confirmada: true, cantidad: 2, canceladas: 2, turnos: [turno("a"), turno("b")] }),
      ],
    });
    const u = userEvent.setup();
    montarConSesion(<CancelacionEnBloque />);
    await buscar(u);

    expect(await screen.findByRole("status")).toHaveTextContent("ana@ejemplo.com tiene 2 turnos futuros");
    expect(backend.llamadas.filter((l) => l.clave === RUTA)).toHaveLength(1);
    expect(backend.llamadas.at(-1)?.cuerpo).toEqual({ email: "ana@ejemplo.com", confirmar: false });

    await u.type(screen.getByLabelText("Motivo de la cancelación"), "  Cierre por duelo  ");
    await u.click(screen.getByRole("button", { name: "Cancelar 2 turnos" }));

    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Se cancelaron 2 turnos de ana@ejemplo.com."));
    expect(backend.llamadas.at(-1)?.cuerpo).toEqual({
      email: "ana@ejemplo.com",
      confirmar: true,
      cantidad_esperada: 2,
      motivo: "Cierre por duelo",
    });
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("el foco pasa al encabezado de cada vista", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER], [RUTA]: [salida({ cantidad: 1 })] });
    const u = userEvent.setup();
    montarConSesion(<CancelacionEnBloque />);
    await buscar(u);
    await screen.findByLabelText("Motivo de la cancelación");
    expect(screen.getByRole("heading", { name: "Cancelar turnos por email" })).toHaveFocus();
  });

  it("avisa cuando un turno se canceló pero falló Calendar o el aviso", async () => {
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      [RUTA]: [
        salida({ cantidad: 2 }),
        salida({
          confirmada: true,
          cantidad: 2,
          canceladas: 2,
          turnos: [turno("a", { calendario: { estado: "error" } }), turno("b")],
        }),
      ],
    });
    const u = userEvent.setup();
    montarConSesion(<CancelacionEnBloque />);
    await buscar(u);
    await u.type(await screen.findByLabelText("Motivo de la cancelación"), "Motivo");
    await u.click(screen.getByRole("button", { name: "Cancelar 2 turnos" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("En 1 turno se canceló, pero no se pudo");
  });
});

describe("cero turnos", () => {
  it("un email sin turnos no ofrece cancelar", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER], [RUTA]: [salida({ cantidad: 0 })] });
    const u = userEvent.setup();
    montarConSesion(<CancelacionEnBloque />);
    await buscar(u);
    expect(await screen.findByRole("status")).toHaveTextContent("no tiene turnos futuros");
    expect(screen.queryByLabelText("Motivo de la cancelación")).toBeNull();
    await u.click(screen.getByRole("button", { name: "Buscar otro email" }));
    expect(await screen.findByLabelText("Email del cliente")).toBeInTheDocument();
  });
});

describe("cantidad distinta (409)", () => {
  it("no cancela, avisa y muestra la cantidad nueva para confirmar de nuevo", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      [RUTA]: [
        salida({ cantidad: 2 }),
        fallo(409, "cantidad_distinta"),
        salida({ cantidad: 3 }),
        salida({ confirmada: true, cantidad: 3, canceladas: 3, turnos: [turno("a"), turno("b"), turno("c")] }),
      ],
    });
    const u = userEvent.setup();
    montarConSesion(<CancelacionEnBloque />);
    await buscar(u);
    await u.type(await screen.findByLabelText("Motivo de la cancelación"), "Motivo");
    await u.click(screen.getByRole("button", { name: "Cancelar 2 turnos" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("La cantidad de turnos cambió");
    expect(screen.getByRole("alert")).not.toHaveTextContent("TEXTO-DEL-SERVIDOR");
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("tiene 3 turnos futuros"));
    expect(screen.getByLabelText("Motivo de la cancelación")).toHaveValue("Motivo");

    await u.click(screen.getByRole("button", { name: "Cancelar 3 turnos" }));
    expect(await screen.findByText(/Se cancelaron 3 turnos/)).toBeInTheDocument();
    expect(backend.llamadas.at(-1)?.cuerpo).toMatchObject({ cantidad_esperada: 3, confirmar: true });
  });
});

describe("restantes", () => {
  it("ofrece seguir, vuelve a contar y exige confirmar de nuevo", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      [RUTA]: [
        salida({ cantidad: 52 }),
        salida({ confirmada: true, cantidad: 52, canceladas: 50, restantes: 2, turnos: [turno("a")] }),
        salida({ cantidad: 2 }),
        salida({ confirmada: true, cantidad: 2, canceladas: 2, turnos: [turno("b"), turno("c")] }),
      ],
    });
    const u = userEvent.setup();
    montarConSesion(<CancelacionEnBloque />);
    await buscar(u);
    expect(await screen.findByRole("status")).toHaveTextContent("Se cancelarán los 50 más próximos");
    await u.type(screen.getByLabelText("Motivo de la cancelación"), "Motivo");
    await u.click(screen.getByRole("button", { name: "Cancelar 50 turnos" }));

    expect(await screen.findByText(/quedan 2 turnos sin cancelar/)).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Seguir con los 2 restantes" }));
    expect(await screen.findByRole("button", { name: "Cancelar 2 turnos" })).toBeInTheDocument();
    expect(backend.llamadas.filter((l) => l.clave === RUTA)).toHaveLength(3);

    await u.click(screen.getByRole("button", { name: "Cancelar 2 turnos" }));
    expect(await screen.findByText(/Se cancelaron 2 turnos/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Seguir/ })).toBeNull();
  });
});

describe("errores", () => {
  it.each([
    ["email_invalido", 422, "El email no es válido."],
    ["error_desconocido", 500, "No se pudo buscar los turnos"],
  ])("en la vista previa: %s", async (codigo, status, texto) => {
    instalarBackend({ "GET /auth/sesion": [OWNER], [RUTA]: [fallo(status, codigo)] });
    const u = userEvent.setup();
    montarConSesion(<CancelacionEnBloque />);
    await buscar(u);
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(texto);
    expect(alerta).not.toHaveTextContent("TEXTO-DEL-SERVIDOR");
    expect(screen.getByRole("button", { name: "Buscar turnos" })).toBeEnabled();
  });

  it.each([
    ["motivo_requerido", 422, "Indicá el motivo"],
    ["motivo_invalido", 422, "caracteres de control"],
    ["confirmacion_requerida", 422, "Falta confirmar la cantidad"],
    ["error_desconocido", 500, "No se pudo cancelar los turnos"],
    ["permiso_denegado", 403, "No tenés permiso"],
  ])("al confirmar: %s", async (codigo, status, texto) => {
    instalarBackend({ "GET /auth/sesion": [OWNER], [RUTA]: [salida({ cantidad: 1 }), fallo(status, codigo)] });
    const u = userEvent.setup();
    montarConSesion(<CancelacionEnBloque />);
    await buscar(u);
    await u.type(await screen.findByLabelText("Motivo de la cancelación"), "Motivo");
    await u.click(screen.getByRole("button", { name: "Cancelar 1 turno" }));
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(texto);
    expect(alerta).not.toHaveTextContent("TEXTO-DEL-SERVIDOR");
    expect(screen.getByRole("button", { name: "Cancelar 1 turno" })).toBeEnabled();
  });

  it("valida email y motivo antes de llamar al servidor y deja el foco en el campo", async () => {
    const backend = instalarBackend({ "GET /auth/sesion": [OWNER], [RUTA]: [salida({ cantidad: 1 })] });
    const u = userEvent.setup();
    montarConSesion(<CancelacionEnBloque />);
    await u.click(await screen.findByRole("button", { name: "Buscar turnos" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Ingresá el email");
    expect(screen.getByLabelText("Email del cliente")).toHaveFocus();
    expect(backend.cuantas(RUTA)).toBe(0);

    await u.type(screen.getByLabelText("Email del cliente"), "ana@ejemplo.com");
    await u.click(screen.getByRole("button", { name: "Buscar turnos" }));
    await u.click(await screen.findByRole("button", { name: "Cancelar 1 turno" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Indicá el motivo");
    expect(screen.getByLabelText("Motivo de la cancelación")).toHaveFocus();
    expect(backend.cuantas(RUTA)).toBe(1);
  });
});

describe("permiso", () => {
  it("sin approve_bookings muestra el aviso y no llama al servidor", async () => {
    const backend = instalarBackend({ "GET /auth/sesion": [SIN_PERMISO], [RUTA]: [salida({})] });
    montarConSesion(<CancelacionEnBloque />);
    expect(await screen.findByRole("alert")).toHaveTextContent("No tenés permiso");
    expect(screen.queryByLabelText("Email del cliente")).toBeNull();
    expect(backend.cuantas(RUTA)).toBe(0);
  });

  it("con approve_bookings (no owner) la pantalla funciona", async () => {
    instalarBackend({ "GET /auth/sesion": [CON_PERMISO], [RUTA]: [salida({})] });
    montarConSesion(<CancelacionEnBloque />);
    expect(await screen.findByLabelText("Email del cliente")).toBeInTheDocument();
  });

  it("el enlace de la sección solo aparece con approve_bookings", () => {
    const sesion = (permisos: string[], isOwner = false) => ({ userId: "u", tenantId: "t", isOwner, aal: "aal1" as const, factorMfaId: null, permisos });
    const etiquetas = (s: ReturnType<typeof sesion>) => seccionesVisibles(SECCIONES, s).map((x) => x.etiqueta);
    expect(etiquetas(sesion(["approve_bookings"]))).toContain("Cancelar por email");
    expect(etiquetas(sesion([], true))).toContain("Cancelar por email");
    expect(etiquetas(sesion(["view_bookings"]))).not.toContain("Cancelar por email");
  });
});

describe("doble envío", () => {
  it("un doble clic en confirmar manda un solo pedido y deshabilita el botón mientras espera", async () => {
    let soltar: (r: RespuestaFalsa) => void = () => undefined;
    const retenida = new Promise<RespuestaFalsa>((res) => (soltar = res));
    let n = 0;
    const backend = instalarBackend({
      "GET /auth/sesion": [OWNER],
      [RUTA]: () => (++n === 1 ? (salida({ cantidad: 1 }) as RespuestaFalsa) : retenida),
    });
    const u = userEvent.setup();
    montarConSesion(<CancelacionEnBloque />);
    await buscar(u);
    await u.type(await screen.findByLabelText("Motivo de la cancelación"), "Motivo");
    const boton = screen.getByRole("button", { name: "Cancelar 1 turno" });
    await u.dblClick(boton);
    await waitFor(() => expect(boton).toBeDisabled());
    expect(backend.cuantas(RUTA)).toBe(2);
    soltar(salida({ confirmada: true, cantidad: 1, canceladas: 1, turnos: [turno("a")] }));
    expect(await screen.findByText(/Se canceló 1 turno/)).toBeInTheDocument();
  });

  it("un doble clic en buscar manda una sola vista previa", async () => {
    let soltar: (r: RespuestaFalsa) => void = () => undefined;
    const retenida = new Promise<RespuestaFalsa>((res) => (soltar = res));
    const backend = instalarBackend({ "GET /auth/sesion": [OWNER], [RUTA]: () => retenida });
    const u = userEvent.setup();
    montarConSesion(<CancelacionEnBloque />);
    await u.type(await screen.findByLabelText("Email del cliente"), "ana@ejemplo.com");
    await u.dblClick(screen.getByRole("button", { name: "Buscar turnos" }));
    expect(backend.cuantas(RUTA)).toBe(1);
    soltar(salida({ cantidad: 1 }));
    expect(await screen.findByLabelText("Motivo de la cancelación")).toBeInTheDocument();
  });
});

describe("validaciones y mensajes", () => {
  it("email: vacío, sin arroba, demasiado largo y válido", () => {
    expect(validarEmail("   ")).not.toBeNull();
    expect(validarEmail("sin-arroba")).not.toBeNull();
    expect(validarEmail(`${"a".repeat(320)}@x.com`)).not.toBeNull();
    expect(validarEmail(" ana@ejemplo.com ")).toBeNull();
  });

  it("motivo: vacío, solo espacios, borde de 200, 201 y caracteres de control", () => {
    expect(validarMotivo("")).not.toBeNull();
    expect(validarMotivo("   ")).not.toBeNull();
    expect(validarMotivo("a".repeat(200))).toBeNull();
    expect(validarMotivo("a".repeat(201))).not.toBeNull();
    expect(validarMotivo("a\u0007b")).not.toBeNull();
  });

  it("un error que no es de la API da el mensaje genérico", () => {
    expect(mensajeDeCancelacion(new Error("x"), "confirmacion")).toContain("No se pudo cancelar");
    expect(mensajeDeCancelacion(new ErrorApi(429, "x", "m"), "vista_previa")).toContain("Demasiados intentos");
  });
});
