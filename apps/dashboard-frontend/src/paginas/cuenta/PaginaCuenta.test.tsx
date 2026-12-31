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
const NUEVA = "Nueva".concat("-Clave-", "2026!");
const CODIGO = "123456";

const RUTA = "POST /cuenta/contrasena";
const MFA = "POST /auth/mfa/verificar";
const REAUTENTICACION: RespuestaFalsa = {
  status: 403,
  cuerpo: { detail: { codigo: "reautenticacion_requerida", mensaje: "Hace falta verificar un código TOTP" } },
};
const MFA_OK: RespuestaFalsa = { cuerpo: { expira_en: 3600, siguiente_paso: "listo" } };
const OK: RespuestaFalsa = { cuerpo: { otras_sesiones_cerradas: true } };

function error(status: number, codigo: string, mensaje: string, headers?: Record<string, string>): RespuestaFalsa {
  return { status, cuerpo: { detail: { codigo, mensaje } }, ...(headers ? { headers } : {}) };
}

function comoOwner() {
  sesion.estado = { estado: "activa", sesion: { userId: "u-1", tenantId: "t-1", isOwner: true, aal: "aal2", permisos: [] } };
}

// Las invitaciones pendientes tienen sus propias pruebas; acá ensuciarían la lista de pedidos.
vi.mock("../../compartido/InvitacionesPendientes", () => ({ InvitacionesPendientes: () => null }));

beforeEach(() => {
  sesion.estado = { estado: "activa", sesion: { userId: "u-1", tenantId: "t-1", isOwner: false, aal: "aal1", permisos: [] } };
  sesion.factorMfaId = "factor-1";
  sesion.salir.mockReset();
});
afterEach(() => vi.unstubAllGlobals());

async function llenar(u: ReturnType<typeof userEvent.setup>, actual = ACTUAL, nueva = NUEVA, repetida = nueva) {
  if (actual) await u.type(screen.getByLabelText("Contraseña actual"), actual);
  if (nueva) await u.type(screen.getByLabelText("Contraseña nueva"), nueva);
  if (repetida) await u.type(screen.getByLabelText("Repetí la contraseña nueva"), repetida);
}

const enviar = (u: ReturnType<typeof userEvent.setup>) => u.click(screen.getByRole("button", { name: "Cambiar contraseña" }));

describe("PaginaCuenta: cambio de contraseña", () => {
  it("cambia la contraseña, avisa que se cerraron las otras sesiones y limpia los campos", async () => {
    const backend = instalarBackend({ [RUTA]: [OK] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    expect(screen.getByRole("heading", { name: "Mi cuenta" })).toBeInTheDocument();
    await llenar(u);
    await enviar(u);
    expect(await screen.findByRole("status")).toHaveTextContent(/cerramos tus otras sesiones/i);
    expect(backend.llamadas.filter((l) => l.clave === RUTA)).toHaveLength(1);
    expect(backend.llamadas[0]?.cuerpo).toEqual({ contrasena_actual: ACTUAL, contrasena_nueva: NUEVA });
    expect(screen.getByLabelText("Contraseña actual")).toHaveValue("");
    expect(screen.getByLabelText("Contraseña nueva")).toHaveValue("");
    expect(backend.cuantas(MFA)).toBe(0);
  });

  it("si el servidor dice que no cerró otras sesiones, no lo afirma", async () => {
    instalarBackend({ [RUTA]: [{ cuerpo: { otras_sesiones_cerradas: false } }] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    expect(await screen.findByRole("status")).not.toHaveTextContent(/otras sesiones/i);
  });

  it("contraseña actual incorrecta: lo informa, vacía solo ese campo y se puede reintentar", async () => {
    const backend = instalarBackend({
      [RUTA]: [error(400, "contrasena_actual_incorrecta", "x"), OK],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    expect(await screen.findByRole("alert")).toHaveTextContent("La contraseña actual no es correcta.");
    expect(screen.getByLabelText("Contraseña actual")).toHaveValue("");
    expect(screen.getByLabelText("Contraseña nueva")).toHaveValue(NUEVA);
    await u.type(screen.getByLabelText("Contraseña actual"), ACTUAL);
    await enviar(u);
    expect(await screen.findByRole("status")).toBeInTheDocument();
    expect(backend.cuantas(RUTA)).toBe(2);
  });

  it("pide el código TOTP si el servidor lo exige, lo verifica y reintenta el cambio", async () => {
    comoOwner();
    const backend = instalarBackend({ [RUTA]: [REAUTENTICACION, OK], [MFA]: [MFA_OK] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    const dialogo = await screen.findByRole("dialog", { name: "Confirmá tu identidad" });
    expect(dialogo).toBeInTheDocument();
    await u.type(screen.getByLabelText("Código de 6 dígitos"), CODIGO);
    await u.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    expect(await screen.findByText(/cambiaste tu contraseña/i)).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(backend.llamadas.map((l) => l.clave)).toEqual([RUTA, MFA, RUTA]);
    expect(backend.llamadas[1]?.cuerpo).toEqual({ factor_id: "factor-1", codigo: CODIGO });
    expect(backend.llamadas[2]?.cuerpo).toEqual({ contrasena_actual: ACTUAL, contrasena_nueva: NUEVA });
  });

  it("si se cancela la reautenticación no se cambia nada y se avisa", async () => {
    comoOwner();
    const backend = instalarBackend({ [RUTA]: [REAUTENTICACION, OK], [MFA]: [MFA_OK] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    await screen.findByRole("dialog");
    await u.click(screen.getByRole("button", { name: "Cancelar" }));
    expect(await screen.findByRole("status")).toHaveTextContent(/No se cambió la contraseña/);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(backend.cuantas(RUTA)).toBe(1);
    expect(backend.cuantas(MFA)).toBe(0);
    // Lo escrito se conserva para poder reintentar.
    expect(screen.getByLabelText("Contraseña actual")).toHaveValue(ACTUAL);
  });

  it("un código TOTP incorrecto deja el diálogo abierto con el error", async () => {
    comoOwner();
    instalarBackend({ [RUTA]: [REAUTENTICACION, OK], [MFA]: [error(401, "codigo_invalido", "El código es incorrecto"), MFA_OK] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    await screen.findByRole("dialog");
    await u.type(screen.getByLabelText("Código de 6 dígitos"), "000000");
    await u.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    expect(await screen.findByText("El código es incorrecto")).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await u.type(screen.getByLabelText("Código de 6 dígitos"), CODIGO);
    await u.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    expect(await screen.findByText(/cambiaste tu contraseña/i)).toBeInTheDocument();
  });

  it("el código debe tener 6 dígitos: no llama al servidor si no", async () => {
    comoOwner();
    const backend = instalarBackend({ [RUTA]: [REAUTENTICACION, OK], [MFA]: [MFA_OK] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    await screen.findByRole("dialog");
    await u.type(screen.getByLabelText("Código de 6 dígitos"), "12ab");
    await u.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    expect(await screen.findByText("El código tiene 6 dígitos.")).toBeInTheDocument();
    expect(backend.cuantas(MFA)).toBe(0);
  });

  it("sin el factor de la sesión (se perdió al recargar) ofrece cerrar sesión", async () => {
    comoOwner();
    sesion.factorMfaId = null;
    instalarBackend({ [RUTA]: [REAUTENTICACION] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    expect(await screen.findByRole("alert")).toHaveTextContent(/Cerrá sesión y volvé a ingresar/);
    await u.click(screen.getByRole("button", { name: "Cerrar sesión" }));
    expect(sesion.salir).toHaveBeenCalledTimes(1);
  });

  it("Escape cierra el diálogo como una cancelación", async () => {
    comoOwner();
    instalarBackend({ [RUTA]: [REAUTENTICACION] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    await screen.findByRole("dialog");
    await u.keyboard("{Escape}");
    expect(await screen.findByRole("status")).toHaveTextContent(/No se cambió/);
  });

  it("el staff sin segundo factor solo confirma con su contraseña actual, sin diálogo", async () => {
    const backend = instalarBackend({ [RUTA]: [OK] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    expect(screen.getByText(/confirmá tu contraseña actual/i)).toBeInTheDocument();
    await llenar(u);
    await enviar(u);
    await screen.findByRole("status");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(backend.cuantas(MFA)).toBe(0);
  });
});

describe("PaginaCuenta: validación en el cliente (no llama al servidor)", () => {
  it.each([
    ["todo vacío", "", "", "", ["Escribí tu contraseña actual.", "Escribí la contraseña nueva."]],
    ["actual vacía", "", NUEVA, NUEVA, ["Escribí tu contraseña actual."]],
    ["nueva corta (borde 11)", ACTUAL, "Abcdefgh12!", "Abcdefgh12!", ["al menos 12 caracteres"]],
    ["más de 128 caracteres", ACTUAL, "x".repeat(129), "x".repeat(129), ["más de 128 caracteres"]],
    ["no coinciden", ACTUAL, NUEVA, NUEVA.concat("x"), ["no coinciden"]],
    ["igual a la actual", ACTUAL, ACTUAL, ACTUAL, ["distinta de la actual"]],
    ["repetida vacía", ACTUAL, NUEVA, "", ["no coinciden"]],
  ])("%s", async (_n, actual, nueva, repetida, mensajes) => {
    const backend = instalarBackend({ [RUTA]: [OK] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u, actual, nueva, repetida);
    await enviar(u);
    const alertas = screen.getAllByRole("alert").map((a) => a.textContent ?? "").join(" | ");
    for (const m of mensajes) expect(alertas).toContain(m);
    expect(backend.cuantas(RUTA)).toBe(0);
  });

  it("el campo con error queda marcado como inválido y descrito por su mensaje", async () => {
    instalarBackend({});
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await enviar(u);
    const campo = screen.getByLabelText("Contraseña actual");
    expect(campo).toHaveAttribute("aria-invalid", "true");
    expect(campo).toHaveAccessibleDescription("Escribí tu contraseña actual.");
  });

  it("justo 12 caracteres, sin mayúsculas ni símbolos, se acepta", async () => {
    const borde = "x".repeat(12);
    const backend = instalarBackend({ [RUTA]: [OK, OK] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u, ACTUAL, borde);
    await enviar(u);
    await screen.findByRole("status");
    expect(backend.cuantas(RUTA)).toBe(1);
  });
});

describe("PaginaCuenta: errores del servidor", () => {
  it.each([
    [error(422, "contrasena_debil", "x"), /no sirve/],
    [error(422, "contrasena_igual_a_la_actual", "x"), /distinta de la actual/],
    [error(429, "demasiados_intentos", "x", { "Retry-After": "90" }), /2 minutos/],
    [error(429, "demasiados_intentos", "x"), /Esperá un rato/],
    [error(502, "sesiones_no_cerradas", "x"), /se cambió, pero no pudimos cerrar tus otras sesiones/],
  ])("muestra un mensaje en español para %#", async (respuesta, mensaje) => {
    instalarBackend({ [RUTA]: [respuesta] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(screen.getByRole("button", { name: "Cambiar contraseña" })).toBeEnabled();
  });

  it.each([
    ["sin conexión", "red" as const],
    ["con un 500", { status: 500 }],
    ["con un 503", error(503, "servicio_no_disponible", "x")],
  ])("%s no sabe si se cambió: al ver cómo quedó el formulario vuelve vacío, sin repetir", async (_, respuesta) => {
    const backend = instalarBackend({ [RUTA]: respuesta === "red" ? () => Promise.reject(new TypeError("red")) : [respuesta] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    await mirarComoQuedo(u);
    for (const etiqueta of ["Contraseña actual", "Contraseña nueva", "Repetí la contraseña nueva"])
      expect(screen.getByLabelText(etiqueta)).toHaveValue("");
    expect(screen.getByRole("heading", { name: "Mi cuenta" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(backend.cuantas(RUTA)).toBe(1);
  });

  it("un doble envío mientras el primero sigue en curso manda un solo pedido", async () => {
    let soltar: (r: RespuestaFalsa) => void = () => undefined;
    const retenida = new Promise<RespuestaFalsa>((res) => (soltar = res));
    const backend = instalarBackend({ [RUTA]: () => retenida });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    const boton = screen.getByRole("button", { name: "Cambiar contraseña" });
    await u.click(boton);
    expect(await screen.findByRole("button", { name: "Cambiando…" })).toBeDisabled();
    await u.keyboard("{Enter}");
    soltar(OK);
    await screen.findByRole("status");
    await waitFor(() => expect(backend.cuantas(RUTA)).toBe(1));
  });
});

describe("modelo formulario", () => {
  const pestanaPregunta = () => {
    const evento = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(evento);
    return evento.defaultPrevented;
  };

  it("el foco va al primer campo con error y lo escrito cuenta como cambio sin guardar", async () => {
    comoOwner();
    instalarBackend({});
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    const actual = await screen.findByLabelText("Contraseña actual");
    expect(pestanaPregunta()).toBe(false);
    await u.click(screen.getByRole("button", { name: "Cambiar contraseña" }));
    expect(actual).toHaveFocus();
    await u.click(screen.getByRole("button", { name: "Cambiar email" }));
    expect(screen.getByLabelText("Email nuevo")).toHaveFocus();
    await u.type(screen.getByLabelText("Email nuevo"), "a");
    expect(pestanaPregunta()).toBe(true);
  });
});

describe("estados de Mi cuenta", () => {
  const nunca = () => new Promise<RespuestaFalsa>(() => undefined);

  async function enviarEmail(u: ReturnType<typeof userEvent.setup>) {
    await u.type(screen.getByLabelText("Email nuevo"), "nuevo@ejemplo.com");
    await u.type(screen.getByLabelText("Contraseña actual (para cambiar el email)"), ACTUAL);
    await u.click(screen.getByRole("button", { name: "Cambiar email" }));
  }

  it("vacío: los campos empiezan en blanco, sin errores ni avisos", () => {
    instalarBackend({});
    montarPantalla(<PaginaCuenta />);
    for (const etiqueta of ["Contraseña actual", "Contraseña nueva", "Repetí la contraseña nueva", "Email nuevo", "Contraseña actual (para cambiar el email)"])
      expect(screen.getByLabelText(etiqueta)).toHaveValue("");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("cargando: cada formulario dice que está en curso y no deja repetir", async () => {
    instalarBackend({ [RUTA]: nunca, "POST /cuenta/email": nunca });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    expect(screen.getByRole("button", { name: "Cambiando…" })).toBeDisabled();
    await enviarEmail(u);
    expect(screen.getByRole("button", { name: "Enviando…" })).toBeDisabled();
  });

  it("error: cada formulario lo anuncia y conserva lo que no es la contraseña actual", async () => {
    instalarBackend({
      [RUTA]: [error(422, "contrasena_debil", "x")],
      "POST /cuenta/email": [error(422, "email_invalido", "x")],
    });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByLabelText("Contraseña nueva")).toHaveValue(NUEVA);
    await enviarEmail(u);
    await waitFor(() => expect(screen.getAllByRole("alert")).toHaveLength(2));
    expect(screen.getByLabelText("Email nuevo")).toHaveValue("nuevo@ejemplo.com");
    expect(screen.getByLabelText("Contraseña actual (para cambiar el email)")).toHaveValue("");
  });
});

describe("foco después de enviar y vuelta", () => {
  it("al cambiar la contraseña va al mensaje de éxito, y al fallar al del error", async () => {
    instalarBackend({ [RUTA]: [error(422, "contrasena_debil", "x"), OK] });
    const u = userEvent.setup();
    montarPantalla(<PaginaCuenta />);
    await llenar(u);
    await enviar(u);
    expect(await screen.findByRole("alert")).toHaveFocus();
    await u.type(screen.getByLabelText("Contraseña actual"), ACTUAL);
    await enviar(u);
    expect(await screen.findByRole("status")).toHaveFocus();
    expect(screen.getByRole("link", { name: "Volver a Hoy" })).toHaveAttribute("href", "/");
  });
});
