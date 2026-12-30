import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Tenant } from "../../api/panel";
import { instalarBackend, sesionDe } from "../../test/falsoBackend";
import { ErrorApi } from "../../api/cliente";
import { montarEn } from "../../test/montar";
import { mensajeDeResetTotp } from "./SeccionResetTotp";

afterEach(() => {
  vi.unstubAllGlobals();
});

const ID = "aaaaaaaa-0000-0000-0000-000000000001";
const RUTA = `POST /tenants/${ID}/owner/reset-totp`;
const OWNERS = `GET /tenants/${ID}/owners`;
const USUARIO_ANA = "bbbbbbbb-0000-0000-0000-000000000001";
const USUARIO_LUIS = "bbbbbbbb-0000-0000-0000-000000000002";
const ANA = { usuario_id: USUARIO_ANA, nombre: "Ana Gómez", email: "ana.owner@example.com", tiene_cuenta: true };
const LUIS = { usuario_id: USUARIO_LUIS, nombre: "Luis Paz", email: "luis.owner@example.com", tiene_cuenta: true };
const VERIFICAR = "POST /auth/mfa/verificar";
const SESION = { "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: "factor-1" })] };
const OK = { cuerpo: { tenant_id: ID, usuario_id: "u-1", factores_eliminados: 1, sesiones_cerradas: 3, otros_negocios: 0 } };
const REAUTENTICACION = {
  status: 403,
  cuerpo: { detail: { codigo: "reautenticacion_requerida", mensaje: "Hace falta verificar un código TOTP" } },
};
const OK_MFA = { cuerpo: { expira_en: 3600, siguiente_paso: "listo" } };
const CODIGO_MAL = { status: 401, cuerpo: { detail: { codigo: "codigo_mfa_invalido", mensaje: "El código es incorrecto" } } };

function tenant(extra: Partial<Tenant> = {}): Tenant {
  return {
    id: ID,
    name: "Peluquería Ana",
    slug: "peluqueria-ana",
    plan: "pilot",
    status: "active",
    deactivated_at: null,
    paid_until: "2026-11-15",
    created_at: "2026-10-05T14:30:00Z",
    invitacion_pendiente: false,
    owner_nombre: "Ana Gómez",
    owner_email: "ana.owner@example.com",
    ...extra,
  };
}

function montar(rutas: Record<string, unknown[]> = {}, ficha: Tenant = tenant(), owners: unknown[] = [ANA]) {
  const backend = instalarBackend({
    ...SESION,
    [OWNERS]: [{ cuerpo: owners }],
    [`GET /tenants/${ID}/facturacion`]: [{ cuerpo: { tenant_id: ID, paid_until: null, billing_notes: null } }],
    [`GET /tenants/${ID}`]: [{ cuerpo: ficha }],
    ...rutas,
  } as Parameters<typeof instalarBackend>[0]);
  montarEn(`/tenants/${ID}`);
  return backend;
}

async function abrirConfirmacion(motivo = "Perdió el celular", indice = 0) {
  const usuario = userEvent.setup();
  await usuario.click((await screen.findAllByRole("button", { name: "Restablecer código de verificación" }))[indice]!);
  const dialogo = await screen.findByRole("alertdialog");
  if (motivo) await usuario.type(within(dialogo).getByLabelText(/Motivo/), motivo);
  return { usuario, dialogo };
}

describe("ficha: reseteo del TOTP del owner", () => {
  it("la confirmación nombra al owner y avisa del cierre de sesiones; sin confirmar no llama al servidor", async () => {
    const backend = montar({ [RUTA]: [OK] });
    const { dialogo } = await abrirConfirmacion();
    expect(dialogo).toHaveTextContent("Ana Gómez");
    expect(dialogo).toHaveTextContent("ana.owner@example.com");
    expect(dialogo).toHaveTextContent(/Se cierran todas sus sesiones/);
    expect(backend.cuantas(RUTA)).toBe(0);
  });

  it("antes de confirmar avisa que el reset vale para la cuenta entera", async () => {
    const backend = montar({ [RUTA]: [OK] });
    const { dialogo } = await abrirConfirmacion();
    expect(dialogo).toHaveTextContent(/vale para la cuenta entera.*otros negocios/);
    expect(backend.cuantas(RUTA)).toBe(0);
  });

  it.each([
    [1, /La cuenta también está en 1 negocio más: el restablecimiento vale también ahí/],
    [3, /La cuenta también está en 3 negocios más: el restablecimiento vale también ahí/],
  ])("con %i negocio(s) más en la cuenta, el resultado dice solo la cantidad", async (otros, patron) => {
    montar({ [RUTA]: [{ cuerpo: { ...OK.cuerpo, otros_negocios: otros } }] });
    const { usuario, dialogo } = await abrirConfirmacion();
    await usuario.click(within(dialogo).getByRole("button", { name: "Confirmar restablecimiento" }));
    expect(await screen.findByRole("status")).toHaveTextContent(patron);
  });

  it("sin otros negocios el resultado no los menciona", async () => {
    montar({ [RUTA]: [OK] });
    const { usuario, dialogo } = await abrirConfirmacion();
    await usuario.click(within(dialogo).getByRole("button", { name: "Confirmar restablecimiento" }));
    expect(await screen.findByRole("status")).not.toHaveTextContent(/negocios? más/);
  });

  it("confirmar manda el motivo limpio y muestra el éxito sin recargar", async () => {
    const backend = montar({ [RUTA]: [OK] });
    const { usuario, dialogo } = await abrirConfirmacion("  Perdió el celular ");
    await usuario.click(within(dialogo).getByRole("button", { name: "Confirmar restablecimiento" }));
    expect(await screen.findByRole("status")).toHaveTextContent(/restablecido.*1 factor.*3 sesión/);
    expect(backend.llamadas.find((l) => l.clave === RUTA)?.cuerpo).toEqual({ motivo: "Perdió el celular", usuario_id: USUARIO_ANA });
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("sin motivo (vacío o solo espacios) o con más de 500 caracteres no se puede confirmar", async () => {
    const backend = montar({ [RUTA]: [OK] });
    const { usuario, dialogo } = await abrirConfirmacion("");
    const confirmar = within(dialogo).getByRole("button", { name: "Confirmar restablecimiento" });
    expect(confirmar).toBeDisabled();
    await usuario.type(within(dialogo).getByLabelText(/Motivo/), "   ");
    expect(confirmar).toBeDisabled();
    expect(within(dialogo).getByRole("alert")).toHaveTextContent("Escribí el motivo del restablecimiento.");
    await usuario.clear(within(dialogo).getByLabelText(/Motivo/));
    await usuario.click(within(dialogo).getByLabelText(/Motivo/));
    await usuario.paste("a".repeat(501));
    expect(confirmar).toBeDisabled();
    expect(within(dialogo).getByRole("alert")).toHaveTextContent(/hasta 500 caracteres/);
    expect(backend.cuantas(RUTA)).toBe(0);
  });

  it("el motivo de exactamente 500 caracteres se acepta", async () => {
    montar({ [RUTA]: [OK] });
    const { usuario, dialogo } = await abrirConfirmacion("");
    await usuario.click(within(dialogo).getByLabelText(/Motivo/));
    await usuario.paste("a".repeat(500));
    expect(within(dialogo).getByRole("button", { name: "Confirmar restablecimiento" })).toBeEnabled();
  });

  it("cancelar la confirmación no resetea nada", async () => {
    const backend = montar({ [RUTA]: [OK] });
    const { usuario, dialogo } = await abrirConfirmacion();
    await usuario.click(within(dialogo).getByRole("button", { name: "Cancelar" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(backend.cuantas(RUTA)).toBe(0);
  });

  it("ante reautenticacion_requerida pide el código y reintenta una sola vez", async () => {
    const backend = montar({ [RUTA]: [REAUTENTICACION, OK], [VERIFICAR]: [OK_MFA] });
    const { usuario, dialogo } = await abrirConfirmacion();
    await usuario.click(within(dialogo).getByRole("button", { name: "Confirmar restablecimiento" }));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    expect(await screen.findByRole("status")).toHaveTextContent(/Código de verificación de Ana Gómez.*restablecido/);
    expect(backend.cuantas(RUTA)).toBe(2);
    expect(backend.cuantas(VERIFICAR)).toBe(1);
  });

  it("código de reautenticación incorrecto: no resetea y el diálogo de verificación sigue abierto", async () => {
    const backend = montar({ [RUTA]: [REAUTENTICACION, OK], [VERIFICAR]: [CODIGO_MAL] });
    const { usuario, dialogo } = await abrirConfirmacion();
    await usuario.click(within(dialogo).getByRole("button", { name: "Confirmar restablecimiento" }));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "000000");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    await screen.findByText(/código/i, { selector: "#error-reautenticacion" });
    expect(backend.cuantas(RUTA)).toBe(1);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("cancelar la reautenticación no resetea nada y lo dice", async () => {
    const backend = montar({ [RUTA]: [REAUTENTICACION, OK] });
    const { usuario, dialogo } = await abrirConfirmacion();
    await usuario.click(within(dialogo).getByRole("button", { name: "Confirmar restablecimiento" }));
    const reaut = await screen.findByRole("dialog");
    await usuario.click(within(reaut).getByRole("button", { name: "Cancelar" }));
    expect(await screen.findByText(/Cancelaste la verificación: el código de verificación no se restableció/)).toBeInTheDocument();
    expect(backend.cuantas(RUTA)).toBe(1);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  const ERRORES: [string, number, RegExp][] = [
    ["motivo_invalido", 422, /El motivo no es válido/],
    ["owner_sin_cuenta", 409, /todavía no tiene cuenta/],
    ["usuario_no_es_owner", 409, /no es dueño de este negocio/],
    ["tenant_no_encontrado", 404, /ya no existe/],
    ["auth_no_disponible", 502, /puede haber quedado parcial.*volvé a intentarlo/],
    ["sesiones_no_cerradas", 502, /todavía no se tocó su código de verificación/],
    ["sesiones_no_cerradas_tras_borrar", 502, /código de verificación del dueño ya se borró/],
  ];

  it.each(ERRORES)("muestra un mensaje propio para %s sin reflejar el motivo ni el texto del servidor", async (codigo, status, patron) => {
    montar({ [RUTA]: [{ status, cuerpo: { detail: { codigo, mensaje: "TEXTO-DEL-SERVIDOR" } } }] });
    const { usuario, dialogo } = await abrirConfirmacion("motivo-zz-secreto");
    await usuario.click(within(dialogo).getByRole("button", { name: "Confirmar restablecimiento" }));
    const alerta = await screen.findByText(patron);
    expect(alerta.textContent).not.toContain("motivo-zz-secreto");
    expect(alerta.textContent).not.toContain("TEXTO-DEL-SERVIDOR");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Confirmar restablecimiento" })).toBeEnabled();
  });

  it.each([
    ["un 500", { status: 500, cuerpo: { detail: { codigo: "error_interno", mensaje: "boom" } } }],
    ["un código desconocido", { status: 409, cuerpo: { detail: { codigo: "otro", mensaje: "boom" } } }],
    ["una respuesta sin JSON", { status: 502, cuerpo: undefined }],
  ])("ante %s muestra el mensaje genérico", async (_n, respuesta) => {
    montar({ [RUTA]: [respuesta] });
    const { usuario, dialogo } = await abrirConfirmacion();
    await usuario.click(within(dialogo).getByRole("button", { name: "Confirmar restablecimiento" }));
    expect(await screen.findByText(/No se pudo restablecer el código de verificación.*parcial/)).toBeInTheDocument();
    expect(screen.queryByText(/boom/)).not.toBeInTheDocument();
  });

  it("ante un fallo de red muestra el mensaje genérico", async () => {
    montar();
    const { usuario, dialogo } = await abrirConfirmacion();
    const real = globalThis.fetch;
    vi.stubGlobal("fetch", (entrada: RequestInfo | URL, init?: RequestInit) =>
      init?.method === "POST" ? Promise.reject(new TypeError("Failed to fetch")) : real(entrada, init),
    );
    await usuario.click(within(dialogo).getByRole("button", { name: "Confirmar restablecimiento" }));
    expect(await screen.findByText(/No se pudo restablecer el código de verificación/)).toBeInTheDocument();
  });

  it("los mensajes de sesiones_no_cerradas, de tras borrar y de auth_no_disponible son distintos entre sí", () => {
    const textos = ["sesiones_no_cerradas", "sesiones_no_cerradas_tras_borrar", "auth_no_disponible"].map((codigo) =>
      mensajeDeResetTotp(new ErrorApi(502, codigo, "x")),
    );
    expect(new Set(textos).size).toBe(3);
    expect(textos[0]).not.toMatch(/ya se borró/);
  });

  it("deshabilita los botones mientras corre y no envía dos veces", async () => {
    let liberar: (r: Response) => void = () => undefined;
    const retenida = new Promise<Response>((resolver) => {
      liberar = resolver;
    });
    montar();
    const { usuario, dialogo } = await abrirConfirmacion();
    const real = globalThis.fetch;
    const enviados: string[] = [];
    vi.stubGlobal("fetch", (entrada: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method !== "POST") return real(entrada, init);
      enviados.push(String(entrada));
      return retenida;
    });
    const confirmar = within(dialogo).getByRole("button", { name: "Confirmar restablecimiento" });
    const cancelar = within(dialogo).getByRole("button", { name: "Cancelar" });
    await usuario.click(confirmar);
    expect(confirmar).toBeDisabled();
    expect(cancelar).toBeDisabled();
    expect(screen.getByRole("button", { name: "Restablecer código de verificación" })).toBeDisabled();
    await usuario.click(confirmar);
    await usuario.click(cancelar);
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    await act(async () => {
      liberar(new Response(JSON.stringify(OK.cuerpo), { status: 200, headers: { "Content-Type": "application/json" } }));
    });
    expect(await screen.findByRole("status")).toHaveTextContent(/Código de verificación de Ana Gómez.*restablecido/);
    expect(enviados).toHaveLength(1);
    await waitFor(() => expect(screen.getByRole("button", { name: "Restablecer código de verificación" })).toBeEnabled());
  });

  it("sin nombre ni email del owner la confirmación usa un texto genérico", async () => {
    montar({}, tenant(), [{ ...ANA, nombre: null, email: null }]);
    const { dialogo } = await abrirConfirmacion();
    expect(dialogo).toHaveTextContent("este dueño");
  });

  it.each([
    ["purging", { status: "purging" }],
    ["purged", { status: "purged" }],
  ])("no ofrece el reseteo en estado %s ni pide los owners", async (_n, extra) => {
    const backend = montar({}, tenant(extra));
    await screen.findByRole("heading", { name: "Peluquería Ana" });
    expect(screen.queryByRole("button", { name: "Restablecer código de verificación" })).not.toBeInTheDocument();
    expect(backend.cuantas(OWNERS)).toBe(0);
  });

  it("con varios owners ofrece un botón por cada uno y resetea solo al elegido, con su usuario_id", async () => {
    const backend = montar({ [RUTA]: [OK] }, tenant(), [ANA, LUIS]);
    const { usuario, dialogo } = await abrirConfirmacion("Cambió de celular", 1);
    expect(screen.getAllByRole("button", { name: "Restablecer código de verificación" })).toHaveLength(2);
    expect(dialogo).toHaveTextContent("Luis Paz");
    expect(dialogo).not.toHaveTextContent("Ana Gómez");
    await usuario.click(within(dialogo).getByRole("button", { name: "Confirmar restablecimiento" }));
    expect(await screen.findByRole("status")).toHaveTextContent(/Código de verificación de Luis Paz · luis.owner@example.com restablecido/);
    expect(backend.cuantas(RUTA)).toBe(1);
    expect(backend.llamadas.find((l) => l.clave === RUTA)?.cuerpo).toEqual({
      motivo: "Cambió de celular",
      usuario_id: USUARIO_LUIS,
    });
  });

  it("un owner sin cuenta se lista sin botón y con su aviso", async () => {
    montar({}, tenant(), [ANA, { ...LUIS, tiene_cuenta: false }]);
    await screen.findByText("Luis Paz · luis.owner@example.com");
    expect(screen.getAllByRole("button", { name: "Restablecer código de verificación" })).toHaveLength(1);
    expect(screen.getByText(/Todavía no tiene cuenta/)).toBeInTheDocument();
  });

  it("sin owners lo dice y no ofrece botón", async () => {
    montar({}, tenant(), []);
    expect(await screen.findByText("El negocio no tiene dueños.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Restablecer código de verificación" })).not.toBeInTheDocument();
  });

  it("si no se puede leer la lista de owners lo avisa sin romper la ficha", async () => {
    montar({ [OWNERS]: [{ status: 500, cuerpo: { detail: { codigo: "error_interno", mensaje: "x" } } }] });
    expect(await screen.findByText(/No se pudo leer la lista de dueños/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Peluquería Ana" })).toBeInTheDocument();
  });
});
