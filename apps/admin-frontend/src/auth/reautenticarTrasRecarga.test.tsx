import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ErrorApi, solicitar } from "../api/cliente";
import { instalarBackend, sesionDe } from "../test/falsoBackend";
import { AccionCancelada, ProveedorReautenticacion, useReautenticar } from "./Reautenticacion";
import { ProveedorSesion, useSesion } from "./SesionContext";

afterEach(() => {
  vi.unstubAllGlobals();
});

const OK_MFA = { cuerpo: { expira_en: 3600, siguiente_paso: "listo" } };

function pideTotp() {
  return new ErrorApi(403, "reautenticacion_requerida", "Hace falta verificar un código TOTP");
}

/** Simula la página recién recargada: la sesión se resuelve solo con `GET /auth/sesion`. */
function Probador({ accion }: { accion: () => Promise<string> }) {
  const reautenticar = useReautenticar();
  const { estado, salir } = useSesion();
  return (
    <>
    <span data-testid="estado-sesion">{estado.estado}</span>
    <button type="button" onClick={() => void salir()}>
      Salir
    </button>
    <button
      type="button"
      disabled={estado.estado !== "activa"}
      onClick={() => {
        void reautenticar(accion).then(
          (r) => document.body.setAttribute("data-resultado", r),
          (e: unknown) =>
            document.body.setAttribute("data-resultado", e instanceof AccionCancelada ? "cancelada" : "error"),
        );
      }}
    >
      Ejecutar
    </button>
    </>
  );
}

async function montarTrasRecarga(accion: () => Promise<string>) {
  document.body.removeAttribute("data-resultado");
  render(
    <ProveedorSesion>
      <ProveedorReautenticacion>
        <Probador accion={accion} />
      </ProveedorReautenticacion>
    </ProveedorSesion>,
  );
  const boton = screen.getByRole("button", { name: "Ejecutar" });
  await waitFor(() => expect(boton).toBeEnabled());
  return boton;
}

describe("reautenticar tras recargar la página", () => {
  it("ventana vencida: verifica el código con el factor que trae /auth/sesion, sin pedir ingresar de nuevo", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: "factor-sesion" })],
      "POST /auth/mfa/verificar": [OK_MFA],
    });
    const accion = vi.fn().mockRejectedValueOnce(pideTotp()).mockResolvedValueOnce("hecho");
    const usuario = userEvent.setup();
    await usuario.click(await montarTrasRecarga(accion));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "hecho"));
    expect(backend.llamadas.find((l) => l.clave === "POST /auth/mfa/verificar")?.cuerpo).toEqual({
      factor_id: "factor-sesion",
      codigo: "123456",
    });
    expect(accion).toHaveBeenCalledTimes(2);
  });

  it("ventana vigente: la acción sale directo, sin diálogo ni verificación", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: "factor-sesion" })],
    });
    const accion = vi.fn().mockResolvedValue("hecho");
    await userEvent.click(await montarTrasRecarga(accion));
    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "hecho"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(backend.cuantas("POST /auth/mfa/verificar")).toBe(0);
  });

  it("sin factor (null): explica que hay que volver a ingresar y no verifica nada", async () => {
    const backend = instalarBackend({ "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: null })] });
    const usuario = userEvent.setup();
    await usuario.click(await montarTrasRecarga(vi.fn().mockRejectedValue(pideTotp())));
    expect(await screen.findByRole("alert")).toHaveTextContent("Cerrá sesión");
    expect(screen.queryByLabelText("Código de 6 dígitos")).not.toBeInTheDocument();
    expect(backend.cuantas("POST /auth/mfa/verificar")).toBe(0);
  });

  it("sesión vencida al verificar: avisa y Cerrar sesión lleva al ingreso, sin repetir la acción", async () => {
    instalarBackend({
      "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: "factor-sesion" })],
      "POST /auth/mfa/verificar": [
        { status: 401, cuerpo: { detail: { codigo: "no_autenticado", mensaje: "Sesión inválida o expirada" } } },
      ],
      "POST /auth/logout": [{ status: 204 }],
    });
    const accion = vi.fn().mockRejectedValue(pideTotp());
    const usuario = userEvent.setup();
    await usuario.click(await montarTrasRecarga(accion));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("La sesión venció");
    expect(accion).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("estado-sesion")).toHaveTextContent("activa");
    await usuario.click(screen.getByRole("button", { name: "Cerrar sesión" }));
    await waitFor(() => expect(screen.getByTestId("estado-sesion")).toHaveTextContent("anonima"));
  });

  it("código incorrecto: no dice que la sesión venció, deja el campo y un segundo código correcto completa la acción", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: "factor-sesion" })],
      "POST /auth/mfa/verificar": [
        { status: 401, cuerpo: { detail: { codigo: "codigo_mfa_invalido", mensaje: "El código es incorrecto" } } },
        OK_MFA,
      ],
    });
    const accion = vi.fn().mockRejectedValueOnce(pideTotp()).mockResolvedValueOnce("hecho");
    const usuario = userEvent.setup();
    await usuario.click(await montarTrasRecarga(accion));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "000000");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("El código no es correcto");
    expect(screen.queryByText(/La sesión venció/)).not.toBeInTheDocument();
    expect(accion).toHaveBeenCalledTimes(1);
    await usuario.type(screen.getByLabelText("Código de 6 dígitos"), "654321");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "hecho"));
    expect(backend.cuantas("POST /auth/mfa/verificar")).toBe(2);
    expect(accion).toHaveBeenCalledTimes(2);
  });

  describe.each([
    ["demasiados intentos (429)", { status: 429, cuerpo: { detail: { codigo: "demasiados_intentos", mensaje: "x" } } }],
    ["servicio de autenticación caído (502)", { status: 502, cuerpo: { detail: { codigo: "auth_no_disponible", mensaje: "No disponible" } } }],
  ])("otras fallas al verificar: %s", (_nombre, respuesta) => {
    it("el diálogo sigue abierto con el campo y no se declara la sesión vencida", async () => {
      instalarBackend({
        "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: "factor-sesion" })],
        "POST /auth/mfa/verificar": [respuesta],
      });
      const accion = vi.fn().mockRejectedValue(pideTotp());
      const usuario = userEvent.setup();
      await usuario.click(await montarTrasRecarga(accion));
      await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
      await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
      expect(await screen.findByRole("alert")).toBeInTheDocument();
      expect(screen.queryByText(/La sesión venció/)).not.toBeInTheDocument();
      expect(screen.getByLabelText("Código de 6 dígitos")).toBeInTheDocument();
      expect(screen.getByRole("dialog")).toBeInTheDocument();
      expect(accion).toHaveBeenCalledTimes(1);
    });
  });

  it("sin conexión al verificar: el diálogo sigue abierto y no se declara la sesión vencida", async () => {
    instalarBackend({ "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: "factor-sesion" })] });
    const base = globalThis.fetch;
    vi.stubGlobal("fetch", async (e: RequestInfo | URL, init?: RequestInit) => {
      if (String(e).includes("/auth/mfa/verificar")) throw new TypeError("red caída");
      return base(e, init);
    });
    const accion = vi.fn().mockRejectedValue(pideTotp());
    const usuario = userEvent.setup();
    await usuario.click(await montarTrasRecarga(accion));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No se pudo conectar");
    expect(screen.queryByText(/La sesión venció/)).not.toBeInTheDocument();
    expect(screen.getByLabelText("Código de 6 dígitos")).toBeInTheDocument();
    expect(accion).toHaveBeenCalledTimes(1);
  });

  it("refresh fallido con el diálogo abierto: la acción se rechaza con AccionCancelada y no queda diálogo", async () => {
    instalarBackend({
      "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: "factor-sesion" })],
      "GET /settings": [{ status: 401 }],
      "POST /auth/refrescar": [{ status: 401 }],
    });
    const accion = vi.fn().mockRejectedValue(pideTotp());
    const usuario = userEvent.setup();
    await usuario.click(await montarTrasRecarga(accion));
    await screen.findByRole("dialog");
    await solicitar("/settings").catch(() => undefined);
    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "cancelada"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.querySelector(".dialogo-fondo")).toBeNull();
    expect(screen.getByTestId("estado-sesion")).toHaveTextContent("anonima");
    expect(accion).toHaveBeenCalledTimes(1);
  });

  describe("la sesión se pierde antes de que llegue el 403", () => {
    /** Acción que se retiene hasta que el test la suelta con el 403 de reautenticación. */
    function accionRetenida() {
      let soltar: () => void = () => undefined;
      const accion = vi.fn(
        () =>
          new Promise<string>((_res, rej) => {
            soltar = () => rej(pideTotp());
          }),
      );
      return { accion, soltar: () => soltar() };
    }

    it("tras Cerrar sesión (logout): rechaza con AccionCancelada y no abre el diálogo", async () => {
      instalarBackend({
        "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: "factor-sesion" })],
        "POST /auth/logout": [{ status: 204 }],
      });
      const { accion, soltar } = accionRetenida();
      const usuario = userEvent.setup();
      await usuario.click(await montarTrasRecarga(accion));
      await act(async () => {
        await usuario.click(screen.getByRole("button", { name: "Salir" }));
      });
      await waitFor(() => expect(screen.getByTestId("estado-sesion")).toHaveTextContent("anonima"));
      await act(async () => {
        soltar();
      });
      await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "cancelada"));
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(document.querySelector(".dialogo-fondo")).toBeNull();
      expect(accion).toHaveBeenCalledTimes(1);
    });

    it("tras un refresh fallido de otro pedido: rechaza con AccionCancelada y no abre el diálogo", async () => {
      instalarBackend({
        "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: "factor-sesion" })],
        "GET /settings": [{ status: 401 }],
        "POST /auth/refrescar": [{ status: 401 }],
      });
      const { accion, soltar } = accionRetenida();
      const usuario = userEvent.setup();
      await usuario.click(await montarTrasRecarga(accion));
      await solicitar("/settings").catch(() => undefined);
      await waitFor(() => expect(screen.getByTestId("estado-sesion")).toHaveTextContent("anonima"));
      await act(async () => {
        soltar();
      });
      await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "cancelada"));
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(document.querySelector(".dialogo-fondo")).toBeNull();
    });
  });

  it("la sesión se pierde con la verificación en curso: se cancela, sin diálogo y sin repetir la acción", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: "factor-sesion" })],
      "GET /settings": [{ status: 401 }],
      "POST /auth/refrescar": [{ status: 401 }],
      "POST /auth/mfa/verificar": () => ({ cuerpo: { expira_en: 3600, siguiente_paso: "listo" } }),
    });
    // La respuesta de verificar queda retenida hasta que el test la libera.
    let liberar: () => void = () => undefined;
    const base = globalThis.fetch;
    vi.stubGlobal("fetch", async (e: RequestInfo | URL, init?: RequestInit) => {
      if (String(e).includes("/auth/mfa/verificar")) await new Promise<void>((r) => (liberar = r));
      return base(e, init);
    });
    const accion = vi.fn().mockRejectedValue(pideTotp());
    const usuario = userEvent.setup();
    await usuario.click(await montarTrasRecarga(accion));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Verificando…" })).toBeDisabled());
    await solicitar("/settings").catch(() => undefined);
    await waitFor(() => expect(screen.getByTestId("estado-sesion")).toHaveTextContent("anonima"));
    await act(async () => liberar());
    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "cancelada"));
    expect(backend.cuantas("POST /auth/mfa/verificar")).toBe(1);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.querySelector(".dialogo-fondo")).toBeNull();
    expect(accion).toHaveBeenCalledTimes(1);
  });

  it("la respuesta de verificar llega justo al perderse la sesión: cancela sin repetir la acción ni dejar el diálogo", async () => {
    instalarBackend({
      "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: "factor-sesion" })],
      "GET /settings": [{ status: 401 }],
      "POST /auth/refrescar": [{ status: 401 }],
    });
    let liberar: () => void = () => undefined;
    const base = globalThis.fetch;
    vi.stubGlobal("fetch", async (e: RequestInfo | URL, init?: RequestInit) => {
      if (!String(e).includes("/auth/mfa/verificar")) return base(e, init);
      await new Promise<void>((r) => (liberar = r));
      // El cuerpo se lee sin E/S: así todo lo que sigue a `liberar` corre antes de la próxima tarea de React.
      return { ok: true, status: 200, json: async () => OK_MFA.cuerpo } as Response;
    });
    const accion = vi.fn().mockRejectedValue(pideTotp());
    const usuario = userEvent.setup();
    await usuario.click(await montarTrasRecarga(accion));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Verificando…" })).toBeDisabled());

    // Los MutationObserver corren apenas cambia el DOM, antes que los efectos diferidos de React: fuerza siempre el
    // orden que bajo carga se daba a veces.
    const estadoSesion = screen.getByTestId("estado-sesion");
    const alPerderSesion = new MutationObserver(() => {
      if (estadoSesion.textContent !== "anonima") return;
      alPerderSesion.disconnect();
      liberar();
    });
    alPerderSesion.observe(estadoSesion, { childList: true, characterData: true, subtree: true });
    let fondoAlResolver: Element | null | undefined;
    const alResolver = new MutationObserver(() => {
      fondoAlResolver = document.querySelector(".dialogo-fondo");
    });
    alResolver.observe(document.body, { attributeFilter: ["data-resultado"] });

    await solicitar("/settings").catch(() => undefined);
    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "cancelada"));
    alResolver.disconnect();
    expect(fondoAlResolver).toBeNull();
    expect(accion).toHaveBeenCalledTimes(1);
  });
});
