import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, sesionDe } from "../../test/falsoBackend";
import { montarEn } from "../../test/montar";

afterEach(() => {
  vi.unstubAllGlobals();
});

const ID = "aaaaaaaa-0000-0000-0000-000000000001";
const negocio = (extra: Record<string, unknown> = {}) => ({
  id: ID,
  name: "Peluquería Ana",
  slug: "peluqueria-ana",
  plan: "pilot",
  status: "active",
  deactivated_at: null,
  paid_until: null,
  created_at: "2026-10-01T00:00:00Z",
  invitacion_pendiente: true,
  owner_nombre: "Ana Gómez",
  owner_email: "ana@example.com",
  ...extra,
});

function montar(status = "active", extra: Record<string, unknown[]> = {}) {
  const backend = instalarBackend({
    "GET /auth/sesion": [sesionDe({ aal: "aal2" })],
    [`GET /tenants/${ID}`]: [{ cuerpo: negocio({ status }) }],
    [`GET /tenants/${ID}/facturacion`]: [{ cuerpo: { tenant_id: ID, paid_until: null, billing_notes: null } }],
    [`GET /tenants/${ID}/owners`]: [{ cuerpo: [{ usuario_id: "u-9", nombre: "Ana", email: "ana@example.com", tiene_cuenta: true }] }],
    ...extra,
  } as Parameters<typeof instalarBackend>[0]);
  montarEn(`/tenants/${ID}`);
  return backend;
}

describe("ficha del negocio", () => {
  it("ordena las tarjetas y lleva a soporte y auditoría con filas", async () => {
    montar();
    await screen.findByRole("button", { name: "Guardar facturación" });
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Datos",
      "Soporte y registro",
      "Facturación",
      "Bot de Telegram",
      "Acceso del dueño",
      "Zona de peligro",
    ]);
    expect(screen.getByRole("link", { name: /Consulta de soporte/ })).toHaveAttribute("href", `/tenants/${ID}/impersonar`);
    expect(screen.getByRole("link", { name: /^Auditoría/ })).toHaveAttribute("href", `/tenants/${ID}/auditoria`);
    expect(screen.getByRole("link", { name: "Negocios" })).toHaveAttribute("aria-current", "page");
  });

  it.each([
    ["active", "Suspender negocio", "¿Suspender Peluquería Ana?", /no se pueden hacer reservas online.*no corre ningún plazo de borrado/, "suspender"],
    ["suspended", "Reactivar negocio", "¿Reactivar Peluquería Ana?", /Vuelven el bot, las reservas online y el acceso al panel/, "levantar-suspension"],
    ["inactive", "Reactivar negocio", "¿Reactivar Peluquería Ana?", /deja de correr el plazo de borrado/, "reactivar"],
  ])("en %s, «%s» pide confirmación, se cierra con Escape o el velo y devuelve el foco", async (status, boton, pregunta, texto, ruta) => {
    const backend = montar(status, { [`POST /tenants/${ID}/${ruta}`]: [{ status: 204 }] });
    const usuario = userEvent.setup();
    const abrir = await screen.findByRole("button", { name: boton });

    await usuario.click(abrir);
    const hoja = screen.getByRole("alertdialog", { name: pregunta });
    expect(hoja).toHaveTextContent(texto);
    expect(hoja).toHaveFocus();
    await usuario.keyboard("{Escape}");
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(abrir).toHaveFocus();

    await usuario.click(abrir);
    await usuario.click(screen.getByRole("alertdialog").parentElement!);
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(backend.cuantas(`POST /tenants/${ID}/${ruta}`)).toBe(0);

    await usuario.click(abrir);
    await usuario.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: /^Sí, / }));
    await waitFor(() => expect(backend.cuantas(`POST /tenants/${ID}/${ruta}`)).toBe(1));
    await waitFor(() => expect(screen.getByRole("status")).toHaveFocus());
  });

  it("mientras confirma lo dice y no se puede cerrar", async () => {
    montar();
    const base = globalThis.fetch;
    vi.stubGlobal("fetch", (entrada: RequestInfo | URL, init?: RequestInit) =>
      init?.method === "POST" ? new Promise<Response>(() => undefined) : base(entrada, init),
    );
    const usuario = userEvent.setup();
    await usuario.click(await screen.findByRole("button", { name: "Suspender negocio" }));
    await usuario.click(screen.getByRole("button", { name: "Sí, suspender" }));
    expect(screen.getByRole("button", { name: "Confirmando…" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Volver" })).toBeDisabled();
    await usuario.keyboard("{Escape}");
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
  });

  it("la baja explica qué pasa y recién habilita con la dirección web escrita", async () => {
    montar("active", { "GET /settings": [{ cuerpo: { tenant_deletion_grace_period_days: 90 } }] });
    const usuario = userEvent.setup();
    await usuario.click(await screen.findByRole("button", { name: "Dar de baja" }));
    const hoja = screen.getByRole("alertdialog", { name: "¿Dar de baja Peluquería Ana?" });
    expect(hoja).toHaveTextContent("bloqueado de inmediato");
    expect(await within(hoja).findByText(/de 90 días/)).toHaveTextContent("se puede reactivar");
    expect(hoja).toHaveTextContent("el borrado es definitivo");
    expect(within(hoja).getByLabelText("Escribí peluqueria-ana para confirmar")).toHaveFocus();
    expect(within(hoja).getByRole("button", { name: "Dar de baja" })).toBeDisabled();
  });

  it("el error de la fecha de facturación queda en su campo, con el foco", async () => {
    montar("active", {
      [`PUT /tenants/${ID}/facturacion`]: [{ status: 422, cuerpo: { detail: { codigo: "datos_invalidos", mensaje: "paid_until inválido" } } }],
    });
    const usuario = userEvent.setup();
    await usuario.click(await screen.findByRole("button", { name: "Guardar facturación" }));
    const campo = screen.getByLabelText("Pagado hasta");
    await waitFor(() => expect(campo).toHaveFocus());
    expect(campo).toHaveAttribute("aria-invalid", "true");
    expect(campo).toHaveAccessibleDescription("Revisá la fecha de «Pagado hasta».");
    expect(screen.getAllByRole("alert")).toHaveLength(1);
  });

  it("si no se puede leer a los dueños ofrece reintentar", async () => {
    const backend = montar("active", { [`GET /tenants/${ID}/owners`]: [{ status: 500, cuerpo: {} }, { cuerpo: [] }] });
    const usuario = userEvent.setup();
    expect(await screen.findByRole("alert")).toHaveTextContent("No se pudo leer la lista de dueños.");
    await usuario.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByText("El negocio no tiene dueños.")).toBeInTheDocument();
    expect(backend.cuantas(`GET /tenants/${ID}/owners`)).toBe(2);
  });
});

describe("avisos con fallas y configuración: carga y error", () => {
  const sesion = { "GET /auth/sesion": [sesionDe({ aal: "aal2" })] };

  it.each([
    ["/avisos-con-fallas", "GET /notificaciones/problemas", "No pudimos cargar los avisos."],
    ["/configuracion", "GET /settings", "No pudimos cargar la configuración."],
  ])("%s dice el error y deja reintentar", async (ruta, clave, texto) => {
    const backend = instalarBackend({ ...sesion, [clave]: [{ status: 500, cuerpo: {} }] });
    const usuario = userEvent.setup();
    montarEn(ruta);
    expect(await screen.findByRole("alert")).toHaveTextContent(texto);
    await usuario.click(screen.getByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(backend.cuantas(clave)).toBe(2));
  });

  it.each([
    ["auditoría", `/tenants/${ID}/auditoria`, "/audit-log"],
    ["avisos con fallas", "/avisos-con-fallas", "/notificaciones/problemas"],
    ["configuración", "/configuracion", "/settings"],
  ])("%s dice que está cargando mientras no llega la respuesta", async (_nombre, ruta, pedido) => {
    instalarBackend({ ...sesion, [`GET /tenants/${ID}`]: [{ cuerpo: negocio() }] });
    const base = globalThis.fetch;
    let retenidos = 0;
    vi.stubGlobal("fetch", (entrada: RequestInfo | URL, init?: RequestInit) => {
      if (!new URL(String(entrada), "http://localhost").pathname.endsWith(pedido)) return base(entrada, init);
      retenidos += 1;
      return new Promise<Response>(() => undefined);
    });
    montarEn(ruta);
    await waitFor(() => expect(retenidos).toBeGreaterThan(0));
    const cargando = screen.getByRole("status");
    expect(cargando).toHaveAttribute("aria-busy", "true");
    expect(cargando).toHaveTextContent("Cargando…");
  });

  it("sin valores configurados, Configuración lo dice y no ofrece guardar", async () => {
    instalarBackend({ ...sesion, "GET /settings": [{ cuerpo: {} }] });
    montarEn("/configuracion");
    expect(await screen.findByText("No hay valores configurados.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Guardar" })).not.toBeInTheDocument();
  });

  it("filtrando por un canal sin fallas, lo dice de ese canal y no que todo se entrega", async () => {
    const backend = instalarBackend({
      ...sesion,
      "GET /notificaciones/problemas": [{ cuerpo: { notificaciones: [], limpiezas_calendar: [] } }],
    });
    const usuario = userEvent.setup();
    montarEn("/avisos-con-fallas");
    await screen.findByText("Todo se está entregando.");
    await usuario.selectOptions(screen.getByLabelText("Canal"), "email");
    expect(await screen.findByText("No hay avisos con fallas en ese canal.")).toBeInTheDocument();
    expect(screen.queryByText("Todo se está entregando.")).not.toBeInTheDocument();
    await waitFor(() => expect(backend.llamadas.at(-1)?.url).toBe("/notificaciones/problemas?canal=email"));
  });

  it("la dirección anterior de la sección lleva a «Avisos con fallas»", async () => {
    instalarBackend({ ...sesion, "GET /notificaciones/problemas": [{ cuerpo: { notificaciones: [], limpiezas_calendar: [] } }] });
    montarEn("/notificaciones");
    expect(await screen.findByRole("heading", { level: 1, name: "Avisos con fallas" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Avisos con fallas" })).toHaveAttribute("aria-current", "page");
  });
});
