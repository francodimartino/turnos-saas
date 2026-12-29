import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ErrorApi } from "./api/cliente";
import { mensajeDeResetTotp } from "./paginas/tenants/SeccionResetTotp";
import { mensajeDeCambioSlug } from "./paginas/tenants/SeccionSlug";
import { instalarBackend, sesionDe, SIN_SESION } from "./test/falsoBackend";
import { montarEn } from "./test/montar";

// El panel se muestra en español: recorre las pantallas principales y falla si algún texto visible (o accesible) usa uno
// de estos términos. Los datos simulados no los contienen, así que todo hallazgo es un texto de la interfaz.
const EN_INGLES = /\b(tenants?|owners?|slugs?|totp|dashboard|links?|jobs?|reset|resete\w*|mfa)\b/i;

afterEach(() => {
  vi.unstubAllGlobals();
});

function textosVisibles(): string[] {
  const textos: string[] = [];
  const nodos = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (nodos.nextNode()) textos.push(nodos.currentNode.textContent ?? "");
  for (const el of document.body.querySelectorAll("[aria-label], [title], [placeholder], [alt]")) {
    for (const atributo of ["aria-label", "title", "placeholder", "alt"]) textos.push(el.getAttribute(atributo) ?? "");
  }
  return textos.map((t) => t.trim()).filter(Boolean);
}

function sinIngles() {
  expect(textosVisibles().filter((t) => EN_INGLES.test(t))).toEqual([]);
}

const ID = "aaaaaaaa-0000-0000-0000-000000000001";
const T = `/tenants/${ID}`;
const NEGOCIO = {
  id: ID,
  name: "Peluquería Ana",
  slug: "peluqueria-ana",
  plan: "pilot",
  status: "active",
  deactivated_at: null,
  paid_until: "2026-11-15",
  created_at: "2026-10-05T14:30:00Z",
  invitacion_pendiente: true,
  owner_nombre: "Ana Gómez",
  owner_email: "ana@example.com",
};

function backend() {
  const ok = (cuerpo: unknown) => [{ cuerpo }];
  instalarBackend({
    "GET /auth/sesion": [sesionDe({ aal: "aal2" })],
    "GET /tenants": ok([NEGOCIO]),
    [`GET ${T}`]: ok(NEGOCIO),
    [`GET ${T}/facturacion`]: ok({ tenant_id: ID, paid_until: null, billing_notes: "Transferencia" }),
    [`GET ${T}/owners`]: ok([{ usuario_id: "u-9", nombre: "Ana Gómez", email: "ana@example.com", tiene_cuenta: true }]),
    [`GET ${T}/audit-log`]: ok(
      ["platform_admin", "staff", "bot", "web", "system"].map((actor_type, i) => ({
        id: `a-${i}`,
        action: "alta",
        actor_type,
        entity: null,
        metadata: null,
        created_at: "2026-10-05T14:30:00Z",
      })),
    ),
    "GET /notificaciones/problemas": ok({
      notificaciones: [
        { id: "n-1", tenant_id: ID, channel: "email", status: "failed", retry_count: 3, last_error: null, created_at: "2026-10-05T14:30:00Z" },
      ],
      limpiezas_calendar: [
        {
          id: "l-1",
          tenant_id: ID,
          action: "calendar_scrub_failed",
          metadata: { event_id: "ev-1", intentos: 2 },
          created_at: "2026-10-05T14:30:00Z",
        },
      ],
    }),
    "GET /settings": ok({ tenant_deletion_grace_period_days: 30 }),
    [`POST ${T}/impersonar/bookings`]: ok([]),
    [`POST ${T}/impersonar/clientes`]: ok([
      { id: "c-1", name: "María", phone: null, channel: "dashboard", deleted_at: null },
    ]),
    [`POST ${T}/impersonar/servicios`]: ok([]),
    [`POST ${T}/impersonar/profesionales`]: ok([]),
    [`POST ${T}/impersonar/packs`]: ok([
      { id: "k-1", total_sessions: 5, used_sessions: 2, payment_status: "not_required", expires_at: null },
    ]),
  });
}

describe("textos en español", () => {
  it("menú, inicio y lista de negocios", async () => {
    backend();
    montarEn("/tenants");
    await screen.findByRole("link", { name: "Peluquería Ana" });
    expect(screen.getByRole("link", { name: "Negocios" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Dirección web" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Dueño" })).toBeInTheDocument();
    sinIngles();
  });

  it.each([
    ["/", "Panel"],
    ["/tenants/nuevo", "Nuevo negocio"],
    ["/configuracion", "Configuración de la plataforma"],
  ])("%s", async (ruta, titulo) => {
    backend();
    montarEn(ruta);
    await screen.findByRole("heading", { name: titulo });
    if (ruta === "/configuracion") await screen.findByRole("button", { name: "Guardar" });
    sinIngles();
  });

  it("ficha del negocio y sus confirmaciones", async () => {
    backend();
    const usuario = userEvent.setup();
    montarEn(T);
    await screen.findByRole("button", { name: "Guardar facturación" });
    await usuario.click(await screen.findByRole("button", { name: "Restablecer código de verificación" }));
    await usuario.click(screen.getByRole("button", { name: "Dar de baja" }));
    await usuario.type(screen.getByLabelText(/Dirección web nueva/), "otra-direccion");
    await usuario.click(screen.getByRole("button", { name: "Cambiar dirección web" }));
    expect(screen.getAllByRole("alertdialog")).toHaveLength(3);
    sinIngles();
  });

  it("auditoría", async () => {
    backend();
    montarEn(`${T}/auditoria`);
    await screen.findByRole("table");
    sinIngles();
  });

  it("notificaciones", async () => {
    backend();
    const usuario = userEvent.setup();
    montarEn("/notificaciones");
    await usuario.click(await screen.findByRole("button", { name: "Descartar" }));
    expect(screen.getAllByRole("link", { name: "Ver negocio" })).toHaveLength(2);
    sinIngles();
  });

  it("vista de solo lectura", async () => {
    backend();
    const usuario = userEvent.setup();
    montarEn(`${T}/impersonar`);
    await usuario.type(await screen.findByLabelText("Motivo"), "Consulta de soporte");
    sinIngles();
    await usuario.click(screen.getByRole("button", { name: "Ver datos" }));
    await screen.findByText("No hay datos para mostrar.");
    for (const vista of ["Clientes", "Servicios", "Profesionales", "Packs"]) {
      await usuario.click(screen.getByRole("button", { name: vista }));
      if (vista === "Clientes") await screen.findByRole("cell", { name: "Panel del negocio" });
      else if (vista === "Packs") await screen.findByRole("cell", { name: "No corresponde" });
      else await screen.findByText("No hay datos para mostrar.");
      sinIngles();
    }
  });

  it("ingreso", async () => {
    instalarBackend({ "GET /auth/sesion": [SIN_SESION], "POST /auth/refrescar": [SIN_SESION] });
    montarEn("/login");
    await screen.findByRole("button", { name: "Ingresar" });
    sinIngles();
  });

  it("mensajes de error de dirección web y código de verificación", () => {
    const de = (codigo: string) => new ErrorApi(409, codigo, "detalle del servidor");
    const mensajes = [
      ...["slug_invalido", "slug_reservado", "slug_en_uso", "slug_sin_cambio", "cambio_slug_concurrente", "purga_en_curso",
        "transicion_invalida", "tenant_no_encontrado", "otro"].map((c) => mensajeDeCambioSlug(de(c))),
      ...["motivo_invalido", "owner_sin_cuenta", "owner_no_disponible", "usuario_no_es_owner", "tenant_no_encontrado",
        "auth_no_disponible", "sesiones_no_cerradas", "sesiones_no_cerradas_tras_borrar", "otro"].map((c) => mensajeDeResetTotp(de(c))),
    ];
    expect(mensajes.filter((m) => EN_INGLES.test(m))).toEqual([]);
  });
});
