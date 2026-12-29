import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import { ProveedorSesion } from "../../auth/SesionContext";
import { instalarBackend, SIN_SESION, type RespuestaFalsa } from "../../test/falsoBackend";

const FRASE = "una frase larga y unica 58";
const PEDIR = "POST /auth/recuperar";
const FIJAR = "POST /auth/recuperar/confirmar";
const HECHO: RespuestaFalsa = { cuerpo: { contrasena_cambiada: true, otras_sesiones_cerradas: true } };

const falla = (status: number, codigo: string, mensaje: string): RespuestaFalsa => ({
  status,
  cuerpo: { detail: { codigo, mensaje } },
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  delete window.turnstile;
  window.history.replaceState(null, "", "/");
});

function montar(ruta: string) {
  return render(
    <MemoryRouter initialEntries={[ruta]}>
      <ProveedorSesion>
        <App />
      </ProveedorSesion>
    </MemoryRouter>,
  );
}

/** La pantalla lee el fragmento de la URL real del navegador. */
function montarEnlace(fragmento = "#token_hash=abc123") {
  window.history.replaceState(null, "", `/recuperar/nueva${fragmento}`);
  return montar("/recuperar/nueva");
}

async function escribirContrasena(usuario: ReturnType<typeof userEvent.setup>, nueva: string, repetida = nueva) {
  await usuario.type(await screen.findByLabelText("Contraseña nueva"), nueva);
  await usuario.type(screen.getByLabelText("Repetí la contraseña"), repetida);
  await usuario.click(screen.getByRole("button", { name: "Guardar contraseña" }));
}

describe("Olvidé mi contraseña", () => {
  it("el login lleva a pedir el enlace y la respuesta no dice si la cuenta existe", async () => {
    const usuario = userEvent.setup();
    const backend = instalarBackend({ "GET /auth/sesion": [SIN_SESION], [PEDIR]: [{ status: 202, cuerpo: { enviado: true } }] });
    montar("/login");
    await usuario.click(await screen.findByRole("link", { name: "Olvidé mi contraseña" }));
    await usuario.type(screen.getByLabelText("Email"), "ana@negocio.com");
    await usuario.click(screen.getByRole("button", { name: "Enviarme el enlace" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Si hay una cuenta con ese email");
    expect(backend.llamadas.find((l) => l.clave === PEDIR)?.cuerpo).toEqual({ email: "ana@negocio.com" });
  });

  it("muestra cuánto esperar si se pidieron demasiados enlaces y deja reintentar", async () => {
    const usuario = userEvent.setup();
    instalarBackend({
      "GET /auth/sesion": [SIN_SESION],
      [PEDIR]: [{ ...falla(429, "demasiadas_solicitudes", "x"), headers: { "Retry-After": "600" } }],
    });
    montar("/recuperar");
    await usuario.type(await screen.findByLabelText("Email"), "ana@negocio.com");
    await usuario.click(screen.getByRole("button", { name: "Enviarme el enlace" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("10 minutos");
    expect(screen.getByRole("button", { name: "Enviarme el enlace" })).toBeEnabled();
  });

  it.each([
    ["/recuperar", "recuperar_contrasena", "Enviarme el enlace"],
    ["/recuperar/nueva", "nueva_contrasena", "Guardar contraseña"],
  ])("%s usa su propia action de Turnstile", async (ruta, accion, boton) => {
    vi.stubEnv("VITE_TURNSTILE_SITE_KEY", "1x00000000000000000000AA");
    const dibujar = vi.fn<(c: HTMLElement, o: { action: string; callback: (t: string) => void }) => string>(() => "w");
    window.turnstile = { render: dibujar, reset: vi.fn(), remove: vi.fn() };
    instalarBackend({ "GET /auth/sesion": [SIN_SESION] });
    window.history.replaceState(null, "", `${ruta}#token_hash=abc123`);
    montar(ruta);

    await waitFor(() => expect(dibujar).toHaveBeenCalled());
    expect(dibujar.mock.calls[0]?.[1].action).toBe(accion);
    expect(screen.getByRole("button", { name: boton })).toBeDisabled();
    act(() => dibujar.mock.calls[0]![1].callback("tok"));
    expect(screen.getByRole("button", { name: boton })).toBeEnabled();
  });
});

describe("Contraseña nueva desde el enlace", () => {
  it("fija la contraseña, saca el token de la URL y manda a ingresar", async () => {
    const usuario = userEvent.setup();
    const backend = instalarBackend({ "GET /auth/sesion": [SIN_SESION], [FIJAR]: [HECHO] });
    montarEnlace();
    await escribirContrasena(usuario, FRASE);

    expect(await screen.findByRole("status")).toHaveTextContent("Cambiaste tu contraseña");
    expect(screen.getByRole("link", { name: "Ingresar" })).toHaveAttribute("href", "/login");
    expect(window.location.hash).toBe("");
    expect(backend.llamadas.find((l) => l.clave === FIJAR)?.cuerpo).toEqual({ token_hash: "abc123", password: FRASE });
  });

  it("avisa si no se pudieron cerrar las otras sesiones", async () => {
    const usuario = userEvent.setup();
    instalarBackend({
      "GET /auth/sesion": [SIN_SESION],
      [FIJAR]: [{ cuerpo: { contrasena_cambiada: true, otras_sesiones_cerradas: false } }],
    });
    montarEnlace();
    await escribirContrasena(usuario, FRASE);

    expect(await screen.findByRole("status")).toHaveTextContent("no pudimos cerrar tus otras sesiones");
  });

  it("con segundo factor pide el código y lo manda junto con la contraseña", async () => {
    const usuario = userEvent.setup();
    const backend = instalarBackend({
      "GET /auth/sesion": [SIN_SESION],
      [FIJAR]: [
        falla(422, "codigo_mfa_requerido", "Ingresá el código."),
        falla(401, "codigo_mfa_invalido", "El código de verificación es incorrecto o venció"),
        HECHO,
      ],
    });
    montarEnlace();
    await escribirContrasena(usuario, FRASE);
    await usuario.type(await screen.findByLabelText("Código de verificación"), "111111");
    await usuario.click(screen.getByRole("button", { name: "Guardar contraseña" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("incorrecto");
    await usuario.clear(screen.getByLabelText("Código de verificación"));
    await usuario.type(screen.getByLabelText("Código de verificación"), "222222");
    await usuario.click(screen.getByRole("button", { name: "Guardar contraseña" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Cambiaste tu contraseña");
    expect(backend.llamadas.filter((l) => l.clave === FIJAR)[2]?.cuerpo).toEqual({
      token_hash: "abc123",
      password: FRASE,
      codigo: "222222",
    });
  });

  it("una contraseña corta o que no coincide no llega al servidor", async () => {
    const usuario = userEvent.setup();
    const backend = instalarBackend({ "GET /auth/sesion": [SIN_SESION] });
    montarEnlace();
    await escribirContrasena(usuario, "corta");
    expect(await screen.findByRole("alert")).toHaveTextContent("12 caracteres");
    await usuario.clear(screen.getByLabelText("Contraseña nueva"));
    await usuario.clear(screen.getByLabelText("Repetí la contraseña"));
    await escribirContrasena(usuario, FRASE, `${FRASE}!`);
    expect(await screen.findByRole("alert")).toHaveTextContent("no coinciden");
    expect(backend.cuantas(FIJAR)).toBe(0);
  });

  it("muestra qué corregir cuando el servidor rechaza la contraseña y deja reintentar", async () => {
    const usuario = userEvent.setup();
    instalarBackend({
      "GET /auth/sesion": [SIN_SESION],
      [FIJAR]: [falla(422, "contrasena_debil", "Elegí otra contraseña: que no contenga tu email.")],
    });
    montarEnlace();
    await escribirContrasena(usuario, FRASE);

    expect(await screen.findByRole("alert")).toHaveTextContent("que no contenga tu email");
    expect(screen.getByRole("button", { name: "Guardar contraseña" })).toBeEnabled();
  });

  it("un enlace vencido o usado ofrece pedir otro", async () => {
    const usuario = userEvent.setup();
    instalarBackend({
      "GET /auth/sesion": [SIN_SESION],
      [FIJAR]: [falla(400, "enlace_invalido", "El enlace venció o ya se usó.")],
    });
    montarEnlace();
    await escribirContrasena(usuario, FRASE);

    expect(await screen.findByRole("alert")).toHaveTextContent("venció o ya se usó");
    expect(screen.getByRole("link", { name: "Pedir otro enlace" })).toHaveAttribute("href", "/recuperar");
    expect(screen.queryByLabelText("Contraseña nueva")).not.toBeInTheDocument();
  });

  it("al agotarse los códigos el enlace ya no sirve: ofrece pedir otro", async () => {
    const usuario = userEvent.setup();
    instalarBackend({
      "GET /auth/sesion": [SIN_SESION],
      [FIJAR]: [falla(429, "demasiados_codigos", "Probaste demasiados códigos. Pedí otro enlace más tarde.")],
    });
    montarEnlace();
    await escribirContrasena(usuario, FRASE);

    expect(await screen.findByRole("alert")).toHaveTextContent("Probaste demasiados códigos");
    expect(screen.getByRole("link", { name: "Pedir otro enlace" })).toHaveAttribute("href", "/recuperar");
    expect(screen.queryByLabelText("Contraseña nueva")).not.toBeInTheDocument();
  });

  it("el tope por IP no gasta el enlace: deja reintentar en el mismo formulario", async () => {
    const usuario = userEvent.setup();
    instalarBackend({
      "GET /auth/sesion": [SIN_SESION],
      [FIJAR]: [{ ...falla(429, "demasiados_intentos", "x"), headers: { "Retry-After": "600" } }],
    });
    montarEnlace();
    await escribirContrasena(usuario, FRASE);

    expect(await screen.findByRole("alert")).toHaveTextContent("10 minutos");
    expect(screen.getByRole("button", { name: "Guardar contraseña" })).toBeEnabled();
    expect(screen.queryByRole("link", { name: "Pedir otro enlace" })).not.toBeInTheDocument();
  });

  it.each(["", "#token_hash=", "#otra=1"])("sin token (%s) no muestra el formulario", async (fragmento) => {
    instalarBackend({ "GET /auth/sesion": [SIN_SESION] });
    montarEnlace(fragmento);

    expect(await screen.findByRole("alert")).toHaveTextContent("no es válido");
    expect(screen.queryByLabelText("Contraseña nueva")).not.toBeInTheDocument();
  });
});
