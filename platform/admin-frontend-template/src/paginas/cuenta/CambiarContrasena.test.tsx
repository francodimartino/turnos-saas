import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, sesionDe, type ManejadorFalso, type RespuestaFalsa } from "../../test/falsoBackend";
import { montarEn } from "../../test/montar";

afterEach(() => {
  vi.unstubAllGlobals();
});

const RUTA = "POST /cuenta/contrasena";
const PANTALLA = "/configuracion/contrasena";
const ACTUAL = "x".repeat(14);
const NUEVA = "y".repeat(14);
const OK: RespuestaFalsa = { cuerpo: { otras_sesiones_cerradas: true } };
const error = (status: number, codigo: string): RespuestaFalsa => ({ status, cuerpo: { detail: { codigo, mensaje: "x" } } });

function backend(cambio: ManejadorFalso | RespuestaFalsa[], settings: RespuestaFalsa = { cuerpo: {} }) {
  return instalarBackend({
    "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: "factor-de-prueba" })],
    "GET /settings": [settings],
    "POST /auth/mfa/verificar": [{ cuerpo: { siguiente_paso: "listo" } }],
    [RUTA]: cambio,
  });
}

async function llenarYEnviar(nueva = NUEVA, repetida = nueva) {
  const u = userEvent.setup();
  await u.type(await screen.findByLabelText("Contraseña actual"), ACTUAL);
  await u.type(screen.getByLabelText("Contraseña nueva"), nueva);
  await u.type(screen.getByLabelText("Repetí la contraseña nueva"), repetida);
  await u.click(screen.getByRole("button", { name: "Cambiar contraseña" }));
  return u;
}

describe("configuración: la tarjeta «Tu cuenta»", () => {
  it.each<[string, RespuestaFalsa]>([
    ["vacía", { cuerpo: {} }],
    ["con error", error(500, "error_interno")],
    ["con valores", { cuerpo: { tenant_deletion_grace_period_days: 90 } }],
  ])("se ve con la configuración %s", async (_caso, settings) => {
    backend([OK], settings);
    montarEn("/configuracion");
    const tarjeta = await screen.findByRole("region", { name: "Tu cuenta" });
    const enlace = within(tarjeta).getByRole("link", { name: /Cambiar contraseña/ });
    expect(enlace).toHaveTextContent("Cierra tus otras sesiones");
    expect(enlace).toHaveAttribute("href", PANTALLA);
  });

  it("abre la pantalla con el foco en el título, y al volver el foco queda en la fila", async () => {
    backend([OK]);
    const u = userEvent.setup();
    montarEn("/configuracion");
    await u.click(await screen.findByRole("link", { name: /Cambiar contraseña/ }));
    expect(screen.getByRole("heading", { level: 1, name: "Cambiar contraseña" })).toHaveFocus();
    await u.click(screen.getByRole("link", { name: "‹ Configuración" }));
    expect(screen.getByRole("link", { name: /Cambiar contraseña/ })).toHaveFocus();
  });
});

describe("cambiar la contraseña en administración", () => {
  it("cambia, avisa que se cerraron las otras sesiones, limpia los campos y enfoca el resultado", async () => {
    const b = backend([OK]);
    montarEn(PANTALLA);
    await llenarYEnviar();
    const aviso = await screen.findByRole("status");
    expect(aviso).toHaveTextContent(/cerramos tus otras sesiones/i);
    await waitFor(() => expect(aviso).toHaveFocus());
    expect(screen.getByLabelText("Contraseña actual")).toHaveValue("");
    expect(screen.getByLabelText("Contraseña nueva")).toHaveValue("");
    expect(b.llamadas.filter((l) => l.clave === RUTA).map((l) => l.cuerpo)).toEqual([
      { contrasena_actual: ACTUAL, contrasena_nueva: NUEVA },
    ]);
  });

  it("no manda una contraseña corta ni dos distintas, y enfoca el campo", async () => {
    const b = backend([OK]);
    montarEn(PANTALLA);
    await llenarYEnviar("z".repeat(11), "otra");
    const campo = screen.getByLabelText("Contraseña nueva");
    await waitFor(() => expect(campo).toHaveFocus());
    expect(campo).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByText("Las contraseñas nuevas no coinciden.")).toBeInTheDocument();
    expect(b.cuantas(RUTA)).toBe(0);
  });

  it("mientras guarda dice «Cambiando…», no se repite y el foco no se pierde", async () => {
    let soltar: (r: Response) => void = () => undefined;
    backend([OK]);
    const falso = globalThis.fetch;
    let pedidos = 0;
    vi.stubGlobal("fetch", (entrada: RequestInfo | URL, init?: RequestInit) => {
      if (!String(entrada).endsWith("/cuenta/contrasena")) return falso(entrada, init);
      pedidos += 1;
      return new Promise<Response>((res) => (soltar = res));
    });
    montarEn(PANTALLA);
    const u = await llenarYEnviar();
    const boton = await screen.findByRole("button", { name: "Cambiando…" });
    expect(boton).toHaveAttribute("aria-disabled", "true");
    expect(boton).not.toBeDisabled();
    expect(boton).toHaveFocus();
    expect(screen.getByLabelText("Contraseña nueva")).toHaveAttribute("readonly");
    await u.keyboard("{Enter}");
    await u.click(boton);
    expect(pedidos).toBe(1);
    soltar(new Response(JSON.stringify(OK.cuerpo), { status: 200 }));
    await screen.findByRole("status");
  });

  it.each<[RespuestaFalsa, RegExp]>([
    [error(400, "contrasena_actual_incorrecta"), /actual no es correcta/],
    [error(422, "contrasena_debil"), /no sirve/],
    [error(422, "contrasena_igual_a_la_actual"), /distinta de la actual/],
    [error(429, "demasiados_intentos"), /Demasiados intentos/],
    [error(403, "sin_acceso_admin"), /no es administradora/],
  ])("muestra el error %# y deja reintentar con el foco en el mensaje", async (respuesta, mensaje) => {
    backend([respuesta]);
    montarEn(PANTALLA);
    await llenarYEnviar();
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(mensaje);
    await waitFor(() => expect(alerta).toHaveFocus());
    expect(screen.getByLabelText("Contraseña nueva")).toHaveValue(NUEVA);
  });

  it("si no se cerraron las otras sesiones, dice que la contraseña sí cambió y vacía los campos", async () => {
    backend([error(502, "sesiones_no_cerradas")]);
    montarEn(PANTALLA);
    await llenarYEnviar();
    expect(await screen.findByRole("alert")).toHaveTextContent(/se cambió, pero no pudimos cerrar tus otras sesiones/);
    expect(screen.getByLabelText("Contraseña nueva")).toHaveValue("");
  });

  it.each(["sin conexión", "con un fallo del servidor"])("si se corta %s no afirma que falló", async (caso) => {
    backend([error(502, "auth_no_disponible")]);
    if (caso === "sin conexión") {
      const falso = globalThis.fetch;
      vi.stubGlobal("fetch", (entrada: RequestInfo | URL, init?: RequestInit) =>
        String(entrada).endsWith("/cuenta/contrasena") ? Promise.reject(new TypeError("red")) : falso(entrada, init),
      );
    }
    montarEn(PANTALLA);
    await llenarYEnviar();
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("No sabemos si se guardó.");
    expect(alerta).toHaveTextContent(
      "Se cortó la conexión justo cuando tocaste. Antes de repetirlo, fijate cómo quedó.",
    );
    await waitFor(() => expect(alerta).toHaveFocus());
  });

  it("pide el segundo factor y, ya verificado, repite el cambio", async () => {
    const b = backend([error(403, "reautenticacion_requerida"), OK]);
    montarEn(PANTALLA);
    const u = await llenarYEnviar();
    const dialogo = await screen.findByRole("dialog");
    await u.type(within(dialogo).getByLabelText("Código de 6 dígitos"), "123456");
    await u.click(within(dialogo).getByRole("button", { name: "Verificar y continuar" }));
    expect(await screen.findByRole("status")).toHaveTextContent(/cambiaste tu contraseña/);
    expect(b.cuantas(RUTA)).toBe(2);
  });

  it("si se cancela el segundo factor, dice que no se cambió y el foco queda en el aviso", async () => {
    const b = backend([error(403, "reautenticacion_requerida")]);
    montarEn(PANTALLA);
    const u = await llenarYEnviar();
    await u.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancelar" }));
    const aviso = await screen.findByRole("status");
    expect(aviso).toHaveTextContent("No se cambió la contraseña: cancelaste la confirmación de identidad.");
    await waitFor(() => expect(aviso).toHaveFocus());
    expect(b.cuantas(RUTA)).toBe(1);
  });
});
