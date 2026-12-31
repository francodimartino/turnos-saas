import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, type RespuestaFalsa } from "../../test/falsoBackend";
import { montarPantalla } from "../../test/montar";
import { ConfirmarEmail, tokenDelFragmento } from "./ConfirmarEmail";
import { Route, Routes } from "react-router-dom";
import { PaginaCuenta } from "./PaginaCuenta";

const sesion = vi.hoisted(() => ({
  estado: { estado: "activa", sesion: { userId: "u-1", tenantId: "t-1", isOwner: false, aal: "aal1", permisos: [] } } as unknown,
}));
vi.mock("../../auth/SesionContext", () => ({
  useSesion: () => sesion,
  ProveedorSesion: ({ children }: { children: unknown }) => children,
}));

// Valor armado en el momento: no hay tokens literales en el código.
const TOKEN = "tok".concat("-abc123_XYZ");
const RUTA = "POST /cuenta/email/confirmar";
const OK: RespuestaFalsa = { cuerpo: { email_cambiado: true, otras_sesiones_cerradas: true } };

function error(status: number, codigo: string, mensaje = "x"): RespuestaFalsa {
  return { status, cuerpo: { detail: { codigo, mensaje } } };
}

function abrirEnlace(fragmento = `#token=${TOKEN}`) {
  window.history.replaceState(null, "", `/cuenta/confirmar-email${fragmento}`);
}

beforeEach(() => {
  sesion.estado = { estado: "activa", sesion: { userId: "u-1", tenantId: "t-1", isOwner: false, aal: "aal1", permisos: [] } };
  abrirEnlace();
});
afterEach(() => {
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

const confirmar = (u: ReturnType<typeof userEvent.setup>) => u.click(screen.getByRole("button", { name: "Confirmar cambio de email" }));

describe("tokenDelFragmento", () => {
  it.each([
    ["#token=abc", "abc"],
    ["token=abc", "abc"],
    ["#otro=1&token=abc", "abc"],
    ["#token=%20abc%20", "abc"],
  ])("lee %j", (fragmento, esperado) => {
    expect(tokenDelFragmento(fragmento)).toBe(esperado);
  });

  it.each(["", "#", "#token=", "#token=%20", "#otro=1", "#tokens=abc"])("sin token en %j", (fragmento) => {
    expect(tokenDelFragmento(fragmento)).toBeNull();
  });
});

describe("ConfirmarEmail", () => {
  it("saca el token de la URL al leerlo y nunca lo muestra", async () => {
    instalarBackend({ [RUTA]: [OK] });
    const { container } = montarPantalla(<ConfirmarEmail />);
    await screen.findByRole("button", { name: "Confirmar cambio de email" });
    expect(window.location.hash).toBe("");
    expect(window.location.href).not.toContain(TOKEN);
    expect(container.textContent).not.toContain(TOKEN);
  });

  it("confirma con el token y muestra el éxito sin exponerlo", async () => {
    const backend = instalarBackend({ [RUTA]: [OK] });
    const u = userEvent.setup();
    const { container } = montarPantalla(<ConfirmarEmail />);
    await confirmar(u);
    expect(await screen.findByRole("status")).toHaveTextContent(/cambiaste tu email.*Cerramos tus otras sesiones/);
    expect(backend.llamadas[0]?.cuerpo).toEqual({ token: TOKEN });
    expect(container.textContent).not.toContain(TOKEN);
    expect(screen.getByRole("link", { name: "Ir a Mi cuenta" })).toHaveAttribute("href", "/cuenta");
  });

  it("si el servidor no cerró otras sesiones, no lo afirma", async () => {
    instalarBackend({ [RUTA]: [{ cuerpo: { email_cambiado: true, otras_sesiones_cerradas: false } }] });
    const u = userEvent.setup();
    montarPantalla(<ConfirmarEmail />);
    await confirmar(u);
    expect(await screen.findByRole("status")).not.toHaveTextContent(/otras sesiones/);
  });

  it.each([
    [error(400, "solicitud_email_vencida"), /venció/],
    [error(400, "solicitud_email_usada"), /ya se usó/],
    [error(400, "solicitud_email_invalida"), /no es válido/],
    [error(409, "email_en_uso"), /ya pertenece a otra cuenta/],
  ])("error definitivo %#: lo informa, descarta el token y no ofrece reintentar", async (respuesta, mensaje) => {
    const backend = instalarBackend({ [RUTA]: [respuesta] });
    const u = userEvent.setup();
    const { container } = montarPantalla(<ConfirmarEmail />);
    await confirmar(u);
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(screen.queryByRole("button", { name: /Confirmar cambio de email/ })).not.toBeInTheDocument();
    expect(container.textContent).not.toContain(TOKEN);
    expect(backend.cuantas(RUTA)).toBe(1);
  });

  it.each([
    [error(429, "demasiados_intentos"), /Esperá un rato/],
  ])("error pasajero %#: conserva el token y permite reintentar", async (respuesta, mensaje) => {
    const backend = instalarBackend({ [RUTA]: [respuesta, OK] });
    const u = userEvent.setup();
    montarPantalla(<ConfirmarEmail />);
    await confirmar(u);
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    await confirmar(u);
    expect(await screen.findByRole("status")).toHaveTextContent(/cambiaste tu email/);
    expect(backend.llamadas.map((l) => l.cuerpo)).toEqual([{ token: TOKEN }, { token: TOKEN }]);
  });

  it.each([
    ["sin conexión", "red" as const],
    ["con un 500", { status: 500 }],
    ["con un 502", error(502, "cambio_email_fallido")],
  ])("%s no sabe si se cambió: deja ver cómo quedó, sin ofrecer confirmar de nuevo", async (_, respuesta) => {
    const backend = instalarBackend({ [RUTA]: respuesta === "red" ? () => Promise.reject(new TypeError("red")) : [respuesta] });
    const u = userEvent.setup();
    montarPantalla(
      <Routes>
        <Route path="/" element={<ConfirmarEmail />} />
        <Route path="/cuenta" element={<PaginaCuenta />} />
      </Routes>,
    );
    await confirmar(u);
    // Al verlo se pasa a otra pantalla: se comprueba a dónde, sin el ayudante de las que se quedan.
    await u.click(await screen.findByRole("button", { name: "Ver cómo quedó" }));
    expect(await screen.findByRole("heading", { name: "Mi cuenta" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Confirmar/ })).not.toBeInTheDocument();
    expect(backend.cuantas(RUTA)).toBe(1);
  });

  it.each(["", "#", "#token=", "#otro=1"])("sin token (%j): enlace no válido y no llama al servidor", async (fragmento) => {
    abrirEnlace(fragmento);
    const backend = instalarBackend({ [RUTA]: [OK] });
    montarPantalla(<ConfirmarEmail />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/no es válido/);
    expect(screen.queryByRole("button", { name: /Confirmar/ })).not.toBeInTheDocument();
    expect(backend.cuantas(RUTA)).toBe(0);
  });

  it("un doble clic manda un solo pedido", async () => {
    let soltar: (r: RespuestaFalsa) => void = () => undefined;
    const retenida = new Promise<RespuestaFalsa>((res) => (soltar = res));
    const backend = instalarBackend({ [RUTA]: () => retenida });
    const u = userEvent.setup();
    montarPantalla(<ConfirmarEmail />);
    await confirmar(u);
    expect(await screen.findByRole("button", { name: "Confirmando…" })).toBeDisabled();
    await u.keyboard("{Enter}");
    soltar(OK);
    await screen.findByRole("status");
    expect(backend.cuantas(RUTA)).toBe(1);
  });

  it("sin sesión pide ingresar y volver a abrir el enlace, sin llamar al servidor", async () => {
    sesion.estado = { estado: "anonima" };
    const backend = instalarBackend({ [RUTA]: [OK] });
    const { container } = montarPantalla(<ConfirmarEmail />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/ingresar al panel/);
    expect(screen.getByRole("link", { name: "Ingresar" })).toHaveAttribute("href", "/login");
    expect(container.textContent).not.toContain(TOKEN);
    expect(window.location.hash).toBe("");
    expect(backend.cuantas(RUTA)).toBe(0);
  });

  it("un owner sin segundo factor verificado tampoco confirma", async () => {
    sesion.estado = { estado: "activa", sesion: { userId: "u-1", tenantId: "t-1", isOwner: true, aal: "aal1", permisos: [] } };
    const backend = instalarBackend({ [RUTA]: [OK] });
    montarPantalla(<ConfirmarEmail />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/ingresar al panel/);
    expect(backend.cuantas(RUTA)).toBe(0);
  });

  it("mientras carga la sesión no muestra el botón", () => {
    sesion.estado = { estado: "cargando" };
    montarPantalla(<ConfirmarEmail />);
    expect(screen.getByRole("status")).toHaveTextContent("Cargando…");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
