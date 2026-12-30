import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ErrorApi } from "../api/cliente";
import { DescartarLimpieza } from "../paginas/DescartarLimpieza";
import { AccionesTenant } from "../paginas/tenants/AccionesTenant";
import { SeccionInvitacion } from "../paginas/tenants/SeccionInvitacion";
import { instalarBackend } from "../test/falsoBackend";
import { AccionCancelada, ProveedorReautenticacion, useReautenticar } from "./Reautenticacion";

const sesion = vi.hoisted(() => ({
  factorMfaId: "factor-1" as string | null,
  salir: vi.fn(),
  estado: { estado: "activa" } as { estado: string },
}));
vi.mock("./SesionContext", () => ({ useSesion: () => sesion }));

const REAUTENTICACION = {
  status: 403,
  cuerpo: { detail: { codigo: "reautenticacion_requerida", mensaje: "Hace falta verificar un código TOTP" } },
};
const CODIGO_MAL = {
  status: 401,
  cuerpo: { detail: { codigo: "codigo_mfa_invalido", mensaje: "El código es incorrecto" } },
};

beforeEach(() => {
  sesion.factorMfaId = "factor-1";
  sesion.salir.mockReset();
  localStorage.clear();
  sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

/** Botón que ejecuta `accion` con reautenticación y deja el resultado a la vista. */
function Probador({ accion }: { accion: () => Promise<string> }) {
  const reautenticar = useReautenticar();
  return (
    <button
      type="button"
      onClick={() => {
        void reautenticar(accion).then(
          (r) => document.body.setAttribute("data-resultado", r),
          (e: unknown) => document.body.setAttribute("data-resultado", e instanceof AccionCancelada ? "cancelada" : "error"),
        );
      }}
    >
      Ejecutar
    </button>
  );
}

function montar(accion: () => Promise<string>) {
  document.body.removeAttribute("data-resultado");
  return render(
    <ProveedorReautenticacion>
      <Probador accion={accion} />
    </ProveedorReautenticacion>,
  );
}

function pideTotp() {
  return new ErrorApi(403, "reautenticacion_requerida", "Hace falta verificar un código TOTP");
}

describe("reautenticación con TOTP", () => {
  it("camino feliz: pide el código, lo verifica y reintenta la acción una vez", async () => {
    const backend = instalarBackend({ "POST /auth/mfa/verificar": [{ cuerpo: { expira_en: 3600, siguiente_paso: "listo" } }] });
    const accion = vi.fn().mockRejectedValueOnce(pideTotp()).mockResolvedValueOnce("hecho");
    const usuario = userEvent.setup();
    montar(accion);

    await usuario.click(screen.getByRole("button", { name: "Ejecutar" }));
    const dialogo = await screen.findByRole("dialog", { name: "Confirmá tu identidad" });
    expect(dialogo).toHaveAttribute("aria-modal", "true");
    const campo = screen.getByLabelText("Código de 6 dígitos");
    await waitFor(() => expect(campo).toHaveFocus());

    await usuario.type(campo, "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));

    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "hecho"));
    expect(accion).toHaveBeenCalledTimes(2);
    expect(backend.llamadas.find((l) => l.clave === "POST /auth/mfa/verificar")?.cuerpo).toEqual({
      factor_id: "factor-1",
      codigo: "123456",
    });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ejecutar" })).toHaveFocus();
  });

  it("una acción que sale bien a la primera no abre el diálogo", async () => {
    const accion = vi.fn().mockResolvedValue("hecho");
    montar(accion);
    await userEvent.click(screen.getByRole("button", { name: "Ejecutar" }));
    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "hecho"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(accion).toHaveBeenCalledTimes(1);
  });

  it("otro error distinto de la reautenticación se propaga sin abrir el diálogo", async () => {
    const accion = vi.fn().mockRejectedValue(new ErrorApi(409, "purga_en_curso", "x"));
    montar(accion);
    await userEvent.click(screen.getByRole("button", { name: "Ejecutar" }));
    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "error"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(accion).toHaveBeenCalledTimes(1);
  });

  it("código incorrecto: muestra el error, deja reintentar y no repite la acción todavía", async () => {
    const backend = instalarBackend({
      "POST /auth/mfa/verificar": [CODIGO_MAL, { cuerpo: { expira_en: 3600, siguiente_paso: "listo" } }],
    });
    const accion = vi.fn().mockRejectedValueOnce(pideTotp()).mockResolvedValueOnce("hecho");
    const usuario = userEvent.setup();
    montar(accion);
    await usuario.click(screen.getByRole("button", { name: "Ejecutar" }));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "000000");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Ese código no es");
    expect(accion).toHaveBeenCalledTimes(1);
    expect(screen.getByLabelText("Código de 6 dígitos")).toHaveValue("");

    await usuario.type(screen.getByLabelText("Código de 6 dígitos"), "654321");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "hecho"));
    expect(backend.cuantas("POST /auth/mfa/verificar")).toBe(2);
    expect(accion).toHaveBeenCalledTimes(2);
  });

  it("cancelar no repite la acción ni verifica nada", async () => {
    const backend = instalarBackend({});
    const accion = vi.fn().mockRejectedValue(pideTotp());
    const usuario = userEvent.setup();
    montar(accion);
    await usuario.click(screen.getByRole("button", { name: "Ejecutar" }));
    await screen.findByRole("dialog");
    await usuario.click(screen.getByRole("button", { name: "Cancelar" }));
    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "cancelada"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(accion).toHaveBeenCalledTimes(1);
    expect(backend.llamadas).toHaveLength(0);
  });

  it("Escape cancela el diálogo", async () => {
    instalarBackend({});
    const accion = vi.fn().mockRejectedValue(pideTotp());
    const usuario = userEvent.setup();
    montar(accion);
    await usuario.click(screen.getByRole("button", { name: "Ejecutar" }));
    await screen.findByRole("dialog");
    await usuario.keyboard("{Escape}");
    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "cancelada"));
  });

  it("el foco queda atrapado dentro del diálogo al tabular", async () => {
    instalarBackend({});
    const usuario = userEvent.setup();
    montar(vi.fn().mockRejectedValue(pideTotp()));
    await usuario.click(screen.getByRole("button", { name: "Ejecutar" }));
    const dialogo = await screen.findByRole("dialog");
    for (let i = 0; i < 6; i++) {
      await usuario.tab();
      expect(dialogo).toContainElement(document.activeElement as HTMLElement);
    }
    await usuario.tab({ shift: true });
    expect(dialogo).toContainElement(document.activeElement as HTMLElement);
  });

  it("código con formato inválido: no llama al backend", async () => {
    const backend = instalarBackend({});
    const usuario = userEvent.setup();
    montar(vi.fn().mockRejectedValue(pideTotp()));
    await usuario.click(screen.getByRole("button", { name: "Ejecutar" }));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "12ab");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("6 dígitos");
    expect(backend.llamadas).toHaveLength(0);
  });

  it("doble clic en verificar manda un único código y reintenta una sola vez", async () => {
    let liberar: () => void = () => undefined;
    const backend = instalarBackend({
      "POST /auth/mfa/verificar": () => ({ cuerpo: { expira_en: 3600, siguiente_paso: "listo" } }),
    });
    const base = globalThis.fetch;
    vi.stubGlobal("fetch", async (e: RequestInfo | URL, init?: RequestInit) => {
      if (String(e).includes("/auth/mfa/verificar")) await new Promise<void>((r) => (liberar = r));
      return base(e, init);
    });
    const accion = vi.fn().mockRejectedValueOnce(pideTotp()).mockResolvedValueOnce("hecho");
    const usuario = userEvent.setup();
    montar(accion);
    await usuario.click(screen.getByRole("button", { name: "Ejecutar" }));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
    const boton = screen.getByRole("button", { name: "Verificar y continuar" });
    await usuario.dblClick(boton);
    await waitFor(() => expect(screen.getByRole("button", { name: "Verificando…" })).toBeDisabled());
    await act(async () => liberar());
    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "hecho"));
    expect(backend.cuantas("POST /auth/mfa/verificar")).toBe(1);
    expect(accion).toHaveBeenCalledTimes(2);
  });

  it("error de red al verificar: mensaje claro, el diálogo sigue abierto y la acción no se repite", async () => {
    vi.stubGlobal("fetch", async () => {
      throw new TypeError("red caída");
    });
    const accion = vi.fn().mockRejectedValue(pideTotp());
    const usuario = userEvent.setup();
    montar(accion);
    await usuario.click(screen.getByRole("button", { name: "Ejecutar" }));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No se pudo conectar con el servidor");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(accion).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Verificar y continuar" })).toBeEnabled();
  });

  it("demasiados intentos: indica cuánto esperar", async () => {
    instalarBackend({
      "POST /auth/mfa/verificar": [
        { status: 429, cuerpo: { detail: { codigo: "demasiados_intentos", mensaje: "x" } } },
      ],
    });
    const usuario = userEvent.setup();
    montar(vi.fn().mockRejectedValue(pideTotp()));
    await usuario.click(screen.getByRole("button", { name: "Ejecutar" }));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Demasiados intentos");
  });

  it("si tras verificar el backend vuelve a exigir el código, no entra en bucle: falla con su error", async () => {
    instalarBackend({ "POST /auth/mfa/verificar": [{ cuerpo: { expira_en: 3600, siguiente_paso: "listo" } }] });
    const accion = vi.fn().mockRejectedValue(pideTotp());
    const usuario = userEvent.setup();
    montar(accion);
    await usuario.click(screen.getByRole("button", { name: "Ejecutar" }));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "error"));
    expect(accion).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("dos acciones que fallan a la vez comparten un único diálogo y ambas se reintentan", async () => {
    const backend = instalarBackend({ "POST /auth/mfa/verificar": [{ cuerpo: { expira_en: 3600, siguiente_paso: "listo" } }] });
    const resultados: string[] = [];
    function Doble() {
      const reautenticar = useReautenticar();
      return (
        <button
          type="button"
          onClick={() => {
            for (const nombre of ["a", "b"]) {
              const accion = vi.fn().mockRejectedValueOnce(pideTotp()).mockResolvedValueOnce(nombre);
              void reautenticar<string>(accion).then((r) => resultados.push(r));
            }
          }}
        >
          Doble
        </button>
      );
    }
    const usuario = userEvent.setup();
    render(
      <ProveedorReautenticacion>
        <Doble />
      </ProveedorReautenticacion>,
    );
    await usuario.click(screen.getByRole("button", { name: "Doble" }));
    expect(await screen.findAllByRole("dialog")).toHaveLength(1);
    await usuario.type(screen.getByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    await waitFor(() => expect(resultados.sort()).toEqual(["a", "b"]));
    expect(backend.cuantas("POST /auth/mfa/verificar")).toBe(1);
  });

  it("sin factor en la sesión explica que hay que volver a ingresar y permite salir", async () => {
    sesion.factorMfaId = null;
    const backend = instalarBackend({});
    const usuario = userEvent.setup();
    montar(vi.fn().mockRejectedValue(pideTotp()));
    await usuario.click(screen.getByRole("button", { name: "Ejecutar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Cerrá sesión");
    await usuario.click(screen.getByRole("button", { name: "Cerrar sesión" }));
    expect(sesion.salir).toHaveBeenCalledTimes(1);
    expect(backend.llamadas).toHaveLength(0);
  });

  it("el código TOTP no se guarda en storage", async () => {
    instalarBackend({ "POST /auth/mfa/verificar": [{ cuerpo: { expira_en: 3600, siguiente_paso: "listo" } }] });
    const usuario = userEvent.setup();
    montar(vi.fn().mockRejectedValueOnce(pideTotp()).mockResolvedValueOnce("hecho"));
    await usuario.click(screen.getByRole("button", { name: "Ejecutar" }));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "987654");
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain("987654");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "hecho"));
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain("987654");
  });
});

describe("acciones críticas del tenant con reautenticación", () => {
  const TENANT = {
    id: "aaaaaaaa-0000-0000-0000-000000000001",
    name: "Peluquería Ana",
    slug: "peluqueria-ana",
    plan: "pilot",
    status: "inactive",
    deactivated_at: "2026-10-02T00:00:00Z",
    paid_until: null,
    created_at: "2026-10-01T00:00:00Z",
    invitacion_pendiente: false,
    owner_email: null,
    owner_nombre: null,
  };
  const RUTA = `POST /tenants/${TENANT.id}/reactivar`;

  it("reactivar: ante el 403 pide el código y reintenta; el doble clic no manda dos acciones", async () => {
    const backend = instalarBackend({
      [RUTA]: [REAUTENTICACION, { status: 204 }],
      "POST /auth/mfa/verificar": [{ cuerpo: { expira_en: 3600, siguiente_paso: "listo" } }],
    });
    const alCambiar = vi.fn();
    const usuario = userEvent.setup();
    render(
      <ProveedorReautenticacion>
        <AccionesTenant tenant={TENANT} alCambiar={alCambiar} />
      </ProveedorReautenticacion>,
    );
    await usuario.click(screen.getByRole("button", { name: "Reactivar negocio" }));
    await usuario.dblClick(screen.getByRole("button", { name: "Sí, reactivar" }));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    expect(await screen.findByText("Negocio reactivado.")).toBeInTheDocument();
    expect(backend.cuantas(RUTA)).toBe(2);
  });

  it("reactivar: si cancela el diálogo no se reintenta y se avisa que no hubo cambios", async () => {
    const backend = instalarBackend({ [RUTA]: [REAUTENTICACION, { status: 204 }] });
    const usuario = userEvent.setup();
    render(
      <ProveedorReautenticacion>
        <AccionesTenant tenant={TENANT} alCambiar={vi.fn()} />
      </ProveedorReautenticacion>,
    );
    await usuario.click(screen.getByRole("button", { name: "Reactivar negocio" }));
    await usuario.click(screen.getByRole("button", { name: "Sí, reactivar" }));
    await usuario.click(await screen.findByRole("button", { name: "Cancelar" }));
    expect(await screen.findByRole("status")).toHaveTextContent("no se hizo ningún cambio");
    expect(backend.cuantas(RUTA)).toBe(1);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("otras acciones críticas con reautenticación", () => {
  const OK_MFA = { cuerpo: { expira_en: 3600, siguiente_paso: "listo" } };

  it("reenviar la invitación del owner reintenta tras verificar", async () => {
    const backend = instalarBackend({
      "POST /tenants/t-1/reenviar-invitacion": [REAUTENTICACION, { cuerpo: { estado_invitacion: "ok" } }],
      "POST /auth/mfa/verificar": [OK_MFA],
    });
    const usuario = userEvent.setup();
    render(
      <ProveedorReautenticacion>
        <SeccionInvitacion tenantId="t-1" pendiente alCambiar={vi.fn()} />
      </ProveedorReautenticacion>,
    );
    await usuario.click(screen.getByRole("button", { name: "Reenviar invitación" }));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    expect(await screen.findByText("Invitación enviada.")).toBeInTheDocument();
    expect(backend.cuantas("POST /tenants/t-1/reenviar-invitacion")).toBe(2);
  });

  it("descartar una limpieza: cancelar el diálogo no la descarta y deja el formulario usable", async () => {
    const backend = instalarBackend({
      "POST /tenants/t-1/limpiezas-calendar/descartar": [REAUTENTICACION, { cuerpo: {} }],
    });
    const usuario = userEvent.setup();
    render(
      <ProveedorReautenticacion>
        <DescartarLimpieza tenantId="t-1" eventId="ev-1" alDescartar={vi.fn()} />
      </ProveedorReautenticacion>,
    );
    await usuario.click(screen.getByRole("button", { name: "Descartar" }));
    await usuario.type(screen.getByLabelText("Motivo"), "Evento borrado a mano");
    await usuario.click(screen.getByRole("button", { name: "Confirmar descarte" }));
    await usuario.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancelar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("la limpieza no se descartó");
    expect(backend.cuantas("POST /tenants/t-1/limpiezas-calendar/descartar")).toBe(1);
    expect(screen.getByRole("button", { name: "Confirmar descarte" })).toBeEnabled();
  });
});
