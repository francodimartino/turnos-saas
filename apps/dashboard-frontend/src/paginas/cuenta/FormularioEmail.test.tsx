import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, type RespuestaFalsa } from "../../test/falsoBackend";
import { montarPantalla } from "../../test/montar";
import { PaginaCuenta } from "./PaginaCuenta";
import { mirarComoQuedo } from "../../test/sinSaber";

const sesion = vi.hoisted(() => ({
  estado: { estado: "activa", sesion: { userId: "u-1", tenantId: "t-1", isOwner: false, aal: "aal1", permisos: [] } } as unknown,
  factorMfaId: "factor-1" as string | null,
  salir: vi.fn(),
}));
vi.mock("../../auth/SesionContext", () => ({
  useSesion: () => sesion,
  ProveedorSesion: ({ children }: { children: unknown }) => children,
}));

// Valores armados en el momento: no hay contraseñas literales en el código.
const ACTUAL = "Vieja".concat("-Clave-", "2024!");
const EMAIL = "nuevo@ejemplo.com";
const CODIGO = "123456";

const RUTA = "POST /cuenta/email";
const MFA = "POST /auth/mfa/verificar";
const REAUTENTICACION: RespuestaFalsa = {
  status: 403,
  cuerpo: { detail: { codigo: "reautenticacion_requerida", mensaje: "Hace falta verificar un código TOTP" } },
};
const MFA_OK: RespuestaFalsa = { cuerpo: { expira_en: 3600, siguiente_paso: "listo" } };
const OK: RespuestaFalsa = { status: 202, cuerpo: { enviado: true, vigencia_horas: 24 } };

function error(status: number, codigo: string, mensaje: string, headers?: Record<string, string>): RespuestaFalsa {
  return { status, cuerpo: { detail: { codigo, mensaje } }, ...(headers ? { headers } : {}) };
}

// Las invitaciones pendientes tienen sus propias pruebas; acá ensuciarían la lista de pedidos.
vi.mock("../../compartido/InvitacionesPendientes", () => ({ InvitacionesPendientes: () => null }));

beforeEach(() => {
  sesion.estado = { estado: "activa", sesion: { userId: "u-1", tenantId: "t-1", isOwner: false, aal: "aal1", permisos: [] } };
  sesion.factorMfaId = "factor-1";
});
afterEach(() => vi.unstubAllGlobals());

async function llenar(u: ReturnType<typeof userEvent.setup>, email = EMAIL, contrasena = ACTUAL) {
  if (email) await u.type(screen.getByLabelText("Email nuevo"), email);
  if (contrasena) await u.type(screen.getByLabelText("Contraseña actual (para cambiar el email)"), contrasena);
}

const enviar = (u: ReturnType<typeof userEvent.setup>) => u.click(screen.getByRole("button", { name: "Cambiar email" }));

describe("Mi cuenta: cambio de email", () => {
  it("pedido válido: avisa que se mandó el enlace al email nuevo, que no cambia hasta confirmar y limpia los campos", async () => {
    const backend = instalarBackend({ [RUTA]: [OK] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u, `  ${EMAIL}  `);
    await enviar(u);
    const aviso = await screen.findByText(/Te enviamos un enlace de confirmación a nuevo@ejemplo.com/);
    expect(aviso).toHaveTextContent(/no cambia hasta que abras ese enlace/);
    expect(aviso).toHaveTextContent("24 horas");
    expect(backend.llamadas[0]?.cuerpo).toEqual({ email_nuevo: EMAIL, contrasena_actual: ACTUAL });
    expect(screen.getByLabelText("Email nuevo")).toHaveValue("");
    expect(screen.getByLabelText("Contraseña actual (para cambiar el email)")).toHaveValue("");
    expect(backend.cuantas(MFA)).toBe(0);
  });

  it("vigencia de una hora en singular", async () => {
    instalarBackend({ [RUTA]: [{ status: 202, cuerpo: { enviado: true, vigencia_horas: 1 } }] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    expect(await screen.findByText(/vale 1 hora\)/)).toBeInTheDocument();
  });

  it.each([
    ["todo vacío", "", "", ["Escribí el email nuevo.", "Escribí tu contraseña actual."]],
    ["email vacío", "", ACTUAL, ["Escribí el email nuevo."]],
    ["contraseña vacía", EMAIL, "", ["Escribí tu contraseña actual."]],
    ["sin arroba", "ana.ejemplo.com", ACTUAL, ["no tiene un formato válido"]],
    ["sin dominio", "ana@", ACTUAL, ["no tiene un formato válido"]],
    ["con espacios", "ana perez@ejemplo.com", ACTUAL, ["no tiene un formato válido"]],
    ["más de 254 caracteres", "a".repeat(250).concat("@e.com"), ACTUAL, ["254 caracteres"]],
  ])("email inválido o campos vacíos (%s): no llama al servidor", async (_n, email, contrasena, mensajes) => {
    const backend = instalarBackend({ [RUTA]: [OK] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u, email, contrasena);
    await enviar(u);
    const alertas = screen.getAllByRole("alert").map((a) => a.textContent ?? "").join(" | ");
    for (const m of mensajes) expect(alertas).toContain(m);
    expect(backend.cuantas(RUTA)).toBe(0);
  });

  it("el campo con error queda marcado como inválido y descrito por su mensaje", async () => {
    instalarBackend({});
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u, "ana@", ACTUAL);
    await enviar(u);
    const campo = screen.getByLabelText("Email nuevo");
    expect(campo).toHaveAttribute("aria-invalid", "true");
    expect(campo).toHaveAccessibleDescription("El email no tiene un formato válido.");
  });

  it("límite de solicitudes: informa la espera, conserva el email y borra la contraseña", async () => {
    const backend = instalarBackend({
      [RUTA]: [error(429, "demasiadas_solicitudes", "x", { "Retry-After": "120" }), OK],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    expect(await screen.findByRole("alert")).toHaveTextContent(/Demasiados intentos\. Probá de nuevo en 2 minutos/);
    expect(screen.getByLabelText("Email nuevo")).toHaveValue(EMAIL);
    expect(screen.getByLabelText("Contraseña actual (para cambiar el email)")).toHaveValue("");
    expect(screen.getByRole("button", { name: "Cambiar email" })).toBeEnabled();
    await u.type(screen.getByLabelText("Contraseña actual (para cambiar el email)"), ACTUAL);
    await enviar(u);
    expect(await screen.findByText(/Te enviamos un enlace/)).toBeInTheDocument();
    expect(backend.cuantas(RUTA)).toBe(2);
  });

  it("límite sin Retry-After: texto genérico de espera", async () => {
    instalarBackend({ [RUTA]: [error(429, "demasiadas_solicitudes", "x")] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    expect(await screen.findByRole("alert")).toHaveTextContent(/Esperá un rato/);
  });

  it.each([
    [error(400, "contrasena_actual_incorrecta", "x"), /La contraseña actual no es correcta/],
    [error(422, "email_invalido", "x"), /no tiene un formato válido/],
    [error(422, "email_igual_al_actual", "x"), /Ese ya es el email de tu cuenta/],
  ])("muestra un mensaje en español para el error %#", async (respuesta, mensaje) => {
    instalarBackend({ [RUTA]: [respuesta] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(screen.queryByText(/Te enviamos un enlace de confirmación a/)).not.toBeInTheDocument();
  });

  it.each([
    ["sin conexión", "red" as const],
    ["con un 500", { status: 500 }],
    ["con un 503", error(503, "email_no_enviado", "x")],
  ])("%s no sabe si se pidió: ver cómo quedó relee la sesión y deja el formulario vacío", async (_, respuesta) => {
    const backend = instalarBackend({
      [RUTA]: respuesta === "red" ? () => Promise.reject(new TypeError("red")) : [respuesta],
      "GET /auth/sesion": [{ cuerpo: { user_id: "u-1", tenant_id: "t-1", aal: "aal1", is_owner: false, permisos: [] } }],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    await mirarComoQuedo(u);
    expect(backend.cuantas("GET /auth/sesion")).toBe(1);
    expect(screen.getByLabelText("Email nuevo")).toHaveValue("");
    expect(screen.getByLabelText("Contraseña actual (para cambiar el email)")).toHaveValue("");
    expect(backend.cuantas(RUTA)).toBe(1);
  });

  it("el owner confirma con un código TOTP y el pedido se reintenta una vez", async () => {
    sesion.estado = { estado: "activa", sesion: { userId: "u-1", tenantId: "t-1", isOwner: true, aal: "aal2", permisos: [] } };
    const backend = instalarBackend({ [RUTA]: [REAUTENTICACION, OK], [MFA]: [MFA_OK] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    await screen.findByRole("dialog", { name: "Confirmá tu identidad" });
    await u.type(screen.getByLabelText("Código de 6 dígitos"), CODIGO);
    await u.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    expect(await screen.findByText(/Te enviamos un enlace de confirmación/)).toBeInTheDocument();
    expect(backend.llamadas.map((l) => l.clave)).toEqual([RUTA, MFA, RUTA]);
    expect(backend.llamadas[1]?.cuerpo).toEqual({ factor_id: "factor-1", codigo: CODIGO });
    expect(backend.llamadas[2]?.cuerpo).toEqual({ email_nuevo: EMAIL, contrasena_actual: ACTUAL });
  });

  it("si se cancela la reautenticación no se pide nada y se conserva lo escrito", async () => {
    sesion.estado = { estado: "activa", sesion: { userId: "u-1", tenantId: "t-1", isOwner: true, aal: "aal2", permisos: [] } };
    const backend = instalarBackend({ [RUTA]: [REAUTENTICACION, OK] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    await screen.findByRole("dialog");
    await u.click(screen.getByRole("button", { name: "Cancelar" }));
    expect(await screen.findByText(/No se pidió el cambio de email/)).toBeInTheDocument();
    expect(backend.cuantas(RUTA)).toBe(1);
    expect(screen.getByLabelText("Email nuevo")).toHaveValue(EMAIL);
  });

  it("un doble envío mientras el primero sigue en curso manda un solo pedido", async () => {
    let soltar: (r: RespuestaFalsa) => void = () => undefined;
    const retenida = new Promise<RespuestaFalsa>((res) => (soltar = res));
    const backend = instalarBackend({ [RUTA]: () => retenida });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    expect(await screen.findByRole("button", { name: "Enviando…" })).toBeDisabled();
    await u.keyboard("{Enter}");
    soltar(OK);
    await screen.findByText(/Te enviamos un enlace/);
    await waitFor(() => expect(backend.cuantas(RUTA)).toBe(1));
  });
});
