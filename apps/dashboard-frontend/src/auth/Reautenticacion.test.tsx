import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useEffect } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ErrorApi, solicitar } from "../api/cliente";
import { fijarNegocio } from "../api/negocioActivo";
import { instalarBackend, sesionDe, type ManejadorFalso, type RespuestaFalsa } from "../test/falsoBackend";
import { AccionCancelada, ProveedorReautenticacion, useReautenticar } from "./Reautenticacion";
import { ProveedorSesion, useSesion } from "./SesionContext";

afterEach(() => {
  vi.unstubAllGlobals();
});

const SESION = sesionDe({ is_owner: true, aal: "aal2" });
const MFA_OK = { expira_en: 3600, siguiente_paso: "listo" };
const REFRESH_FALLIDO = {
  "GET /settings": [{ status: 401 }],
  "POST /auth/refrescar": [{ status: 401 }],
};

function pideTotp() {
  return new ErrorApi(403, "reautenticacion_requerida", "Hace falta verificar un código TOTP");
}

/** `factorDelLogin`: el que deja el ingreso en memoria; `null` simula la página recién recargada. */
function Probador({ accion, factorDelLogin }: { accion: () => Promise<string>; factorDelLogin: string | null }) {
  const reautenticar = useReautenticar();
  const { estado, recordarFactorMfa } = useSesion();
  const activa = estado.estado === "activa";
  useEffect(() => {
    if (activa && factorDelLogin !== null) recordarFactorMfa(factorDelLogin);
  }, [activa, factorDelLogin, recordarFactorMfa]);
  return (
    <>
      <span data-testid="estado-sesion">{estado.estado}</span>
      <button
        type="button"
        disabled={!activa}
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

function backend(rutas: Record<string, ManejadorFalso | RespuestaFalsa[]> = {}) {
  return instalarBackend({ "GET /auth/sesion": [SESION], ...rutas });
}

async function ejecutar(accion: () => Promise<string>, factorDelLogin: string | null = "factor-1") {
  document.body.removeAttribute("data-resultado");
  const usuario = userEvent.setup();
  render(
    <ProveedorSesion>
      <ProveedorReautenticacion>
        <Probador accion={accion} factorDelLogin={factorDelLogin} />
      </ProveedorReautenticacion>
    </ProveedorSesion>,
  );
  const boton = screen.getByRole("button", { name: "Ejecutar" });
  await waitFor(() => expect(boton).toBeEnabled());
  await usuario.click(boton);
  return usuario;
}

async function enviarCodigo(usuario: ReturnType<typeof userEvent.setup>) {
  await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
  await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
}

const resultado = (valor: string) => waitFor(() => expect(document.body).toHaveAttribute("data-resultado", valor));

/** Retiene la respuesta de verificar. El cuerpo se lee sin E/S: lo que sigue a liberarla corre antes que React. */
function retenerVerificacion() {
  const control = { liberar: () => undefined as void };
  const base = globalThis.fetch;
  vi.stubGlobal("fetch", async (e: RequestInfo | URL, init?: RequestInit) => {
    if (!String(e).includes("/auth/mfa/verificar")) return base(e, init);
    await new Promise<void>((r) => (control.liberar = r));
    return { ok: true, status: 200, json: async () => MFA_OK } as Response;
  });
  return control;
}

describe("reautenticar cuando se pierde la sesión", () => {
  it("con la sesión activa: verifica el código y repite la acción una vez", async () => {
    backend({ "POST /auth/mfa/verificar": [{ cuerpo: MFA_OK }] });
    const accion = vi.fn().mockRejectedValueOnce(pideTotp()).mockResolvedValueOnce("hecho");
    await enviarCodigo(await ejecutar(accion));
    await resultado("hecho");
    expect(accion).toHaveBeenCalledTimes(2);
  });

  it("refresh fallido con el diálogo abierto: cancela y no queda diálogo", async () => {
    backend(REFRESH_FALLIDO);
    const accion = vi.fn().mockRejectedValue(pideTotp());
    await ejecutar(accion);
    await screen.findByRole("dialog");
    await solicitar("/settings").catch(() => undefined);
    await resultado("cancelada");
    expect(document.querySelector(".dialogo-fondo")).toBeNull();
    expect(accion).toHaveBeenCalledTimes(1);
  });

  it("la sesión se pierde antes de que llegue el 403: cancela sin abrir el diálogo", async () => {
    backend(REFRESH_FALLIDO);
    let soltar: () => void = () => undefined;
    const accion = vi.fn(() => new Promise<string>((_res, rej) => (soltar = () => rej(pideTotp()))));
    await ejecutar(accion);
    await solicitar("/settings").catch(() => undefined);
    await waitFor(() => expect(screen.getByTestId("estado-sesion")).toHaveTextContent("anonima"));
    await act(async () => soltar());
    await resultado("cancelada");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("la respuesta de verificar llega justo al pintarse la sesión perdida: no repite la acción ni deja el diálogo", async () => {
    backend(REFRESH_FALLIDO);
    const verificacion = retenerVerificacion();
    const accion = vi.fn().mockRejectedValue(pideTotp());
    await enviarCodigo(await ejecutar(accion));

    // Los MutationObserver corren apenas cambia el DOM, antes que los efectos diferidos de React.
    const estadoSesion = screen.getByTestId("estado-sesion");
    const alPerderSesion = new MutationObserver(() => {
      if (estadoSesion.textContent !== "anonima") return;
      alPerderSesion.disconnect();
      verificacion.liberar();
    });
    alPerderSesion.observe(estadoSesion, { childList: true, characterData: true, subtree: true });
    let fondoAlResolver: Element | null | undefined;
    const alResolver = new MutationObserver(() => {
      fondoAlResolver = document.querySelector(".dialogo-fondo");
    });
    alResolver.observe(document.body, { attributeFilter: ["data-resultado"] });

    await solicitar("/settings").catch(() => undefined);
    await resultado("cancelada");
    alResolver.disconnect();
    expect(fondoAlResolver).toBeNull();
    expect(accion).toHaveBeenCalledTimes(1);
  });

  it("la respuesta de verificar llega con el refresh ya fallido y sin pintar todavía: no repite la acción", async () => {
    backend({ "GET /settings": [{ status: 401 }] });
    const verificacion = retenerVerificacion();
    const conVerificacion = globalThis.fetch;
    vi.stubGlobal("fetch", async (e: RequestInfo | URL, init?: RequestInit) => {
      if (!String(e).includes("/auth/refrescar")) return conVerificacion(e, init);
      // `ok` se lee justo antes de dar la sesión por perdida: liberar acá deja la respuesta antes del pintado.
      return {
        get ok() {
          verificacion.liberar();
          return false;
        },
      } as Response;
    });
    const accion = vi.fn().mockRejectedValue(pideTotp());
    await enviarCodigo(await ejecutar(accion));
    await solicitar("/settings").catch(() => undefined);
    await resultado("cancelada");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(accion).toHaveBeenCalledTimes(1);
  });

  it("sesión vencida al verificar: avisa y Cerrar sesión cancela la acción", async () => {
    backend({
      "POST /auth/mfa/verificar": [
        { status: 401, cuerpo: { detail: { codigo: "no_autenticado", mensaje: "Sesión inválida o expirada" } } },
      ],
      "POST /auth/logout": [{ status: 204 }],
    });
    const accion = vi.fn().mockRejectedValue(pideTotp());
    const usuario = await ejecutar(accion);
    await enviarCodigo(usuario);
    expect(await screen.findByRole("alert")).toHaveTextContent("La sesión venció");
    await usuario.click(screen.getByRole("button", { name: "Cerrar sesión" }));
    await resultado("cancelada");
    expect(document.querySelector(".dialogo-fondo")).toBeNull();
    expect(accion).toHaveBeenCalledTimes(1);
  });

  it("código incorrecto: no dice que la sesión venció y deja reintentar", async () => {
    backend({
      "POST /auth/mfa/verificar": [
        { status: 401, cuerpo: { detail: { codigo: "codigo_mfa_invalido", mensaje: "El código es incorrecto" } } },
      ],
    });
    await enviarCodigo(await ejecutar(vi.fn().mockRejectedValue(pideTotp())));
    expect(await screen.findByRole("alert")).toHaveTextContent("El código es incorrecto");
    expect(screen.queryByText(/La sesión venció/)).not.toBeInTheDocument();
    expect(screen.getByLabelText("Código de 6 dígitos")).toBeInTheDocument();
  });
});

describe("reautenticar tras recargar la página", () => {
  const sesionCon = (factor: string | null) => ({
    "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2", factor_mfa_id: factor })],
  });

  it("verifica el código con el factor que trae /auth/sesion, sin cerrar sesión", async () => {
    const falso = backend({ ...sesionCon("factor-sesion"), "POST /auth/mfa/verificar": [{ cuerpo: MFA_OK }] });
    const accion = vi.fn().mockRejectedValueOnce(pideTotp()).mockResolvedValueOnce("hecho");
    await enviarCodigo(await ejecutar(accion, null));
    await resultado("hecho");
    expect(falso.llamadas.find((l) => l.clave === "POST /auth/mfa/verificar")?.cuerpo).toEqual({
      factor_id: "factor-sesion",
      codigo: "123456",
    });
    expect(accion).toHaveBeenCalledTimes(2);
  });

  it("sin factor: lo explica y no pide ningún código", async () => {
    const falso = backend(sesionCon(null));
    await ejecutar(vi.fn().mockRejectedValue(pideTotp()), null);
    expect(await screen.findByRole("alert")).toHaveTextContent("no tiene un código de verificación disponible");
    expect(screen.queryByLabelText("Código de 6 dígitos")).not.toBeInTheDocument();
    expect(falso.cuantas("POST /auth/mfa/verificar")).toBe(0);
  });

  it("el factor del ingreso no se pisa si /auth/sesion no lo trae", async () => {
    const falso = backend({ ...sesionCon(null), "POST /auth/mfa/verificar": [{ cuerpo: MFA_OK }] });
    const accion = vi.fn().mockRejectedValueOnce(pideTotp()).mockResolvedValueOnce("hecho");
    await enviarCodigo(await ejecutar(accion));
    await resultado("hecho");
    expect(falso.llamadas.find((l) => l.clave === "POST /auth/mfa/verificar")?.cuerpo).toMatchObject({
      factor_id: "factor-1",
    });
  });
});

describe("reautenticar cuando la pestaña pasa a otro negocio", () => {
  it("con el diálogo abierto: verifica el código pero no repite la acción en el otro negocio", async () => {
    backend({ "POST /auth/mfa/verificar": [{ cuerpo: MFA_OK }] });
    const accion = vi.fn<() => Promise<string>>().mockRejectedValueOnce(pideTotp()).mockResolvedValue("repetida");
    const usuario = await ejecutar(accion);
    await screen.findByRole("dialog");

    act(() => fijarNegocio("otro-negocio"));
    await enviarCodigo(usuario);

    await resultado("cancelada");
    expect(accion).toHaveBeenCalledTimes(1);
  });

  it("antes de que llegue el 403: cancela sin abrir el diálogo", async () => {
    backend();
    const accion = vi.fn<() => Promise<string>>().mockImplementation(async () => {
      fijarNegocio("otro-negocio");
      throw pideTotp();
    });
    await ejecutar(accion);

    await resultado("cancelada");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(accion).toHaveBeenCalledTimes(1);
  });
});
