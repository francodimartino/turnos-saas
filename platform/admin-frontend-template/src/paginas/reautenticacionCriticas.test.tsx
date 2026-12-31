import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { ProveedorReautenticacion } from "../auth/Reautenticacion";
import { instalarBackend } from "../test/falsoBackend";
import { Settings } from "./Settings";
import { SeccionSlug } from "./tenants/SeccionSlug";
import { SeccionTelegram } from "./tenants/SeccionTelegram";

const sesion = vi.hoisted(() => ({
  factorMfaId: "factor-1" as string | null,
  salir: vi.fn(),
  estado: { estado: "activa" } as { estado: string },
}));
vi.mock("../auth/SesionContext", () => ({ useSesion: () => sesion }));

const REAUTENTICACION = {
  status: 403,
  cuerpo: { detail: { codigo: "reautenticacion_requerida", mensaje: "Hace falta verificar un código TOTP" } },
};
const OK_MFA = { cuerpo: { expira_en: 3600, siguiente_paso: "listo" } };
const CODIGO_MAL = { status: 401, cuerpo: { detail: { codigo: "codigo_mfa_invalido", mensaje: "El código es incorrecto" } } };
const VERIFICAR = "POST /auth/mfa/verificar";

beforeEach(() => {
  sesion.factorMfaId = "factor-1";
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function conProveedor(hijo: React.ReactNode) {
  return render(<ProveedorReautenticacion>{hijo}</ProveedorReautenticacion>);
}

async function escribirCodigo(usuario: ReturnType<typeof userEvent.setup>, codigo: string) {
  await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), codigo);
  await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
}

describe("cambio de slug con reautenticación", () => {
  const RUTA = "POST /tenants/t-1/slug";
  const CAMBIO = { cuerpo: { tenant_id: "t-1", slug_anterior: "ana", slug_nuevo: "ana-nueva" } };

  async function confirmar() {
    const usuario = userEvent.setup();
    await usuario.type(screen.getByLabelText(/Dirección web nueva/), "ana-nueva");
    await usuario.click(screen.getByRole("button", { name: "Cambiar dirección web" }));
    await usuario.click(await screen.findByRole("button", { name: "Sí, cambiar" }));
    return usuario;
  }

  it("ventana vigente: no abre el diálogo y manda un solo POST", async () => {
    const b = instalarBackend({ [RUTA]: [CAMBIO] });
    conProveedor(<SeccionSlug tenantId="t-1" slugActual="ana" alCambiar={vi.fn()} />);
    await confirmar();
    expect(await screen.findByRole("status")).toHaveTextContent("Dirección web cambiada a ana-nueva");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(b.cuantas(RUTA)).toBe(1);
  });

  it("ventana vencida: pide el código y reintenta una sola vez", async () => {
    const b = instalarBackend({ [RUTA]: [REAUTENTICACION, CAMBIO], [VERIFICAR]: [OK_MFA] });
    const alCambiar = vi.fn();
    conProveedor(<SeccionSlug tenantId="t-1" slugActual="ana" alCambiar={alCambiar} />);
    const usuario = await confirmar();
    await escribirCodigo(usuario, "123456");
    expect(await screen.findByRole("status")).toHaveTextContent("Dirección web cambiada a ana-nueva");
    expect(b.cuantas(RUTA)).toBe(2);
    expect(alCambiar).toHaveBeenCalledTimes(1);
  });

  it("código incorrecto: no guarda y el diálogo sigue abierto", async () => {
    const b = instalarBackend({ [RUTA]: [REAUTENTICACION, CAMBIO], [VERIFICAR]: [CODIGO_MAL] });
    conProveedor(<SeccionSlug tenantId="t-1" slugActual="ana" alCambiar={vi.fn()} />);
    const usuario = await confirmar();
    await escribirCodigo(usuario, "000000");
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    await screen.findByText(/código/i, { selector: "#error-reautenticacion" });
    expect(b.cuantas(RUTA)).toBe(1);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.getByLabelText(/Dirección web nueva/)).toHaveValue("ana-nueva");
  });

  it("cancelar el diálogo no cambia nada y deja lo escrito", async () => {
    const b = instalarBackend({ [RUTA]: [REAUTENTICACION, CAMBIO] });
    conProveedor(<SeccionSlug tenantId="t-1" slugActual="ana" alCambiar={vi.fn()} />);
    const usuario = await confirmar();
    await usuario.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancelar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("la dirección web no se cambió");
    expect(b.cuantas(RUTA)).toBe(1);
    expect(screen.getByLabelText(/Dirección web nueva/)).toHaveValue("ana-nueva");
    expect(screen.getByRole("button", { name: "Sí, cambiar" })).toBeEnabled();
  });
});

describe("credencial del bot con reautenticación", () => {
  const RUTA = "PUT /tenants/t-1/integraciones/telegram_bot";
  const GUARDADA = { cuerpo: { webhook_key: "wk-123" } };
  const TOKEN = "123456:ABCdef";

  async function enviar() {
    const usuario = userEvent.setup();
    await usuario.type(screen.getByLabelText(/Token del bot/), TOKEN);
    await usuario.click(screen.getByRole("button", { name: "Guardar credencial" }));
    return usuario;
  }

  it("ventana vigente: guarda con un solo PUT", async () => {
    const b = instalarBackend({ [RUTA]: [GUARDADA] });
    conProveedor(<SeccionTelegram tenantId="t-1" />);
    await enviar();
    expect(await screen.findByText(/Credencial guardada/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(b.cuantas(RUTA)).toBe(1);
  });

  it("ventana vencida: pide el código, reintenta y vacía los campos", async () => {
    const b = instalarBackend({ [RUTA]: [REAUTENTICACION, GUARDADA], [VERIFICAR]: [OK_MFA] });
    conProveedor(<SeccionTelegram tenantId="t-1" />);
    const usuario = await enviar();
    await escribirCodigo(usuario, "123456");
    expect(await screen.findByText(/Credencial guardada/)).toBeInTheDocument();
    expect(b.cuantas(RUTA)).toBe(2);
    expect(screen.getByLabelText(/Token del bot/)).toHaveValue("");
  });

  it("código incorrecto: no guarda y el diálogo sigue abierto", async () => {
    const b = instalarBackend({ [RUTA]: [REAUTENTICACION, GUARDADA], [VERIFICAR]: [CODIGO_MAL] });
    conProveedor(<SeccionTelegram tenantId="t-1" />);
    const usuario = await enviar();
    await escribirCodigo(usuario, "000000");
    await screen.findByText(/código/i, { selector: "#error-reautenticacion" });
    expect(b.cuantas(RUTA)).toBe(1);
    expect(screen.queryByText(/Credencial guardada/)).not.toBeInTheDocument();
    expect(screen.getByLabelText(/Token del bot/)).toHaveValue(TOKEN);
  });

  it("cancelar el diálogo no guarda y conserva el token escrito", async () => {
    const b = instalarBackend({ [RUTA]: [REAUTENTICACION, GUARDADA] });
    conProveedor(<SeccionTelegram tenantId="t-1" />);
    const usuario = await enviar();
    await usuario.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancelar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("la credencial no se guardó");
    expect(b.cuantas(RUTA)).toBe(1);
    expect(screen.getByLabelText(/Token del bot/)).toHaveValue(TOKEN);
  });
});

describe("configuración de plataforma con reautenticación", () => {
  const CLAVE = "tenant_deletion_grace_period_days";
  const PUT = `PUT /settings/${CLAVE}`;
  const GUARDADO = { cuerpo: { key: CLAVE, desde: 90, hasta: 120 } };

  async function guardar120() {
    const usuario = userEvent.setup();
    const campo = await screen.findByLabelText(/Período de gracia/);
    await usuario.clear(campo);
    await usuario.type(campo, "120");
    await usuario.click(screen.getByRole("button", { name: "Guardar" }));
    return usuario;
  }

  it("ventana vigente: guarda con un solo PUT", async () => {
    const b = instalarBackend({ "GET /settings": [{ cuerpo: { [CLAVE]: 90 } }], [PUT]: [GUARDADO] });
    conProveedor(
      <MemoryRouter>
        <Settings />
      </MemoryRouter>,
    );
    await guardar120();
    expect(await screen.findByText(/Guardado: 90 → 120/)).toBeInTheDocument();
    expect(b.cuantas(PUT)).toBe(1);
  });

  it("ventana vencida: pide el código y reintenta una sola vez", async () => {
    const b = instalarBackend({
      "GET /settings": [{ cuerpo: { [CLAVE]: 90 } }],
      [PUT]: [REAUTENTICACION, GUARDADO],
      [VERIFICAR]: [OK_MFA],
    });
    conProveedor(
      <MemoryRouter>
        <Settings />
      </MemoryRouter>,
    );
    const usuario = await guardar120();
    await escribirCodigo(usuario, "123456");
    expect(await screen.findByText(/Guardado: 90 → 120/)).toBeInTheDocument();
    expect(b.cuantas(PUT)).toBe(2);
  });

  it("código incorrecto: no guarda y el diálogo sigue abierto", async () => {
    const b = instalarBackend({
      "GET /settings": [{ cuerpo: { [CLAVE]: 90 } }],
      [PUT]: [REAUTENTICACION, GUARDADO],
      [VERIFICAR]: [CODIGO_MAL],
    });
    conProveedor(
      <MemoryRouter>
        <Settings />
      </MemoryRouter>,
    );
    const usuario = await guardar120();
    await escribirCodigo(usuario, "000000");
    await screen.findByText(/código/i, { selector: "#error-reautenticacion" });
    expect(b.cuantas(PUT)).toBe(1);
    expect(screen.queryByText(/Guardado:/)).not.toBeInTheDocument();
    expect(screen.getByLabelText(/Período de gracia/)).toHaveValue("120");
  });

  it("cancelar el diálogo no guarda y deja el valor escrito", async () => {
    const b = instalarBackend({ "GET /settings": [{ cuerpo: { [CLAVE]: 90 } }], [PUT]: [REAUTENTICACION, GUARDADO] });
    conProveedor(
      <MemoryRouter>
        <Settings />
      </MemoryRouter>,
    );
    const usuario = await guardar120();
    await usuario.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancelar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("la configuración no se guardó");
    expect(b.cuantas(PUT)).toBe(1);
    expect(screen.getByLabelText(/Período de gracia/)).toHaveValue("120");
  });
});
