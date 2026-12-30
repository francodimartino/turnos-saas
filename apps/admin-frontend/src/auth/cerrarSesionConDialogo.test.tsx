import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { solicitar } from "../api/cliente";
import { instalarBackend, sesionDe } from "../test/falsoBackend";
import { montarEn } from "../test/montar";

afterEach(() => {
  vi.unstubAllGlobals();
});

const CLAVE = "tenant_deletion_grace_period_days";
const PIDE_TOTP = {
  status: 403,
  cuerpo: { detail: { codigo: "reautenticacion_requerida", mensaje: "Hace falta verificar un código TOTP" } },
};

async function abrirDialogo(factor: string | null, extra: Parameters<typeof instalarBackend>[0] = {}) {
  instalarBackend({
    "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: factor })],
    "GET /settings": [{ cuerpo: { [CLAVE]: 90 } }],
    [`PUT /settings/${CLAVE}`]: [PIDE_TOTP],
    "POST /auth/logout": [{ status: 204 }],
    ...extra,
  });
  const usuario = userEvent.setup();
  montarEn("/configuracion");
  const campo = await screen.findByLabelText(/Período de gracia/);
  await usuario.clear(campo);
  await usuario.type(campo, "120");
  await usuario.click(screen.getByRole("button", { name: "Guardar" }));
  await screen.findByRole("dialog");
  return usuario;
}

describe("cerrar sesión desde el diálogo de reautenticación", () => {
  it("factor null: Cerrar sesión cierra el diálogo y deja usar el formulario de ingreso", async () => {
    const usuario = await abrirDialogo(null);
    await usuario.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cerrar sesión" }));
    expect(await screen.findByRole("heading", { name: "Hola de nuevo." })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await usuario.type(screen.getByLabelText("Email"), "a@b.com");
    expect(screen.getByLabelText("Email")).toHaveValue("a@b.com");
  });

  it("sesión vencida al verificar: Cerrar sesión cierra el diálogo y deja usar el ingreso", async () => {
    const usuario = await abrirDialogo("factor-1", {
      "POST /auth/mfa/verificar": [
        { status: 401, cuerpo: { detail: { codigo: "no_autenticado", mensaje: "Sesión inválida o expirada" } } },
      ],
    });
    await usuario.type(screen.getByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    await usuario.click(await within(await screen.findByRole("dialog")).findByRole("button", { name: "Cerrar sesión" }));
    expect(await screen.findByRole("heading", { name: "Hola de nuevo." })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await usuario.type(screen.getByLabelText("Email"), "a@b.com");
    expect(screen.getByLabelText("Email")).toHaveValue("a@b.com");
  });

  it("refresh fallido con el diálogo abierto: se cierra solo y deja usar el ingreso", async () => {
    const usuario = await abrirDialogo("factor-1", {
      "GET /settings": [{ cuerpo: { [CLAVE]: 90 } }, { status: 401 }],
      "POST /auth/refrescar": [{ status: 401 }],
    });
    await solicitar("/settings").catch(() => undefined);
    expect(await screen.findByRole("heading", { name: "Hola de nuevo." })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(document.querySelector(".dialogo-fondo")).toBeNull();
    await usuario.type(screen.getByLabelText("Email"), "a@b.com");
    expect(screen.getByLabelText("Email")).toHaveValue("a@b.com");
  });

  it("la respuesta de verificar llega con el refresh ya fallido y sin pintar todavía: no repite la acción", async () => {
    const usuario = await abrirDialogo("factor-1", { "GET /settings": [{ cuerpo: { [CLAVE]: 90 } }, { status: 401 }] });
    let liberar: () => void = () => undefined;
    let guardados = 0;
    const base = globalThis.fetch;
    vi.stubGlobal("fetch", async (e: RequestInfo | URL, init?: RequestInit) => {
      if (String(e).includes("/auth/mfa/verificar")) {
        await new Promise<void>((r) => (liberar = r));
        // El cuerpo se lee sin E/S: todo lo que sigue a `liberar` corre antes de la próxima tarea de React.
        return { ok: true, status: 200, json: async () => ({ expira_en: 3600, siguiente_paso: "listo" }) } as Response;
      }
      if (String(e).includes("/auth/refrescar")) {
        // `ok` se lee justo antes de dar la sesión por perdida: liberar acá deja la respuesta antes del pintado.
        return {
          get ok() {
            liberar();
            return false;
          },
        } as Response;
      }
      if (init?.method === "PUT") guardados += 1;
      return base(e, init);
    });
    await usuario.type(screen.getByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    await solicitar("/settings").catch(() => undefined);
    expect(await screen.findByRole("heading", { name: "Hola de nuevo." })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(guardados).toBe(0);
  });
});
