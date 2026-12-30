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
const EN_INGLES =
  /\b(tenants?|owners?|slugs?|totp|dashboard|links?|jobs?|reset|resete\w*|mfa|pilot|bookings?|active|inactive|suspended|purged|pending|confirmed|cancelled|completed|failed|count|step)\b/i;
// Un código interno sin traducir (`collect_auth_users`, `booking_id`) casi siempre es `snake_case`.
const CODIGO_INTERNO = /\b[a-z]+_[a-z_]+\b/;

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
  expect(textosVisibles().filter((t) => EN_INGLES.test(t) || CODIGO_INTERNO.test(t))).toEqual([]);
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

// Mensajes tal como los manda el backend (`platform_admin`): el panel no los puede mostrar.
function errorDelBackend(status: number, codigo: string, mensaje: string) {
  return { status, cuerpo: { detail: { codigo, mensaje } } };
}

function backend(extra: Parameters<typeof instalarBackend>[0] = {}) {
  const ok = (cuerpo: unknown) => [{ cuerpo }];
  instalarBackend({
    "GET /auth/sesion": [sesionDe({ aal: "aal2" })],
    "GET /tenants": ok([NEGOCIO]),
    [`GET ${T}`]: ok(NEGOCIO),
    [`GET ${T}/facturacion`]: ok({ tenant_id: ID, paid_until: null, billing_notes: "Transferencia" }),
    [`GET ${T}/owners`]: ok([{ usuario_id: "u-9", nombre: "Ana Gómez", email: "ana@example.com", tiene_cuenta: true }]),
    [`GET ${T}/audit-log`]: ok(
      (
        [
          ["platform_admin", "tenant_create", "tenants", { slug: "peluqueria-ana" }],
          ["platform_admin", "tenant_suspend", "tenants", { desde: "active", hasta: "suspended" }],
          ["platform_admin", "tenant_reactivate", "tenants", { desde: "inactive", hasta: "active" }],
          ["platform_admin", "impersonate_view", "tenants", { vista: "bookings", motivo: "Consulta de soporte" }],
          ["platform_admin", "impersonate_view", "tenants", { vista: "booking", booking_id: "b-1", motivo: "Soporte" }],
          ["staff", "staff_owner_granted", "tenant_user", null],
          ["staff", "staff_permissions_changed", "tenant_user", { agregados: ["edit_prices"], quitados: [] }],
          ["bot", "create_end_customer", "end_customers", { canal: "telegram" }],
          ["web", "booking_cancelled_by_customer", "bookings", { canal: "web", inicio: "2026-10-05T14:30:00Z" }],
          ["staff", "booking_approved", "bookings", { de: "pending", a: "confirmed" }],
          ["system", "tenant_purge_step", "tenants", { step: "begin_tenant_purge" }],
          ["system", "tenant_purge_step", "tenants", { step: "calendar_scrub", count: 3, failed: 1 }],
          [
            "system",
            "tenant_purge_step",
            "tenants",
            { step: "anonymize_end_customers", count: 12, professionals_anonymized: 2, logo_pendiente_de_borrar: true },
          ],
          ["system", "tenant_purge_step", "tenants", { step: "delete_bot_sessions", count: 4 }],
          ["system", "tenant_purge_step", "tenants", { step: "delete_vault_secrets", count: 1 }],
          ["system", "tenant_purge_step", "tenants", { step: "collect_auth_users", count: 2, pending_invite_emails_cleared: 1 }],
          ["system", "tenant_purge_step", "tenants", { step: "delete_auth_accounts", count: 2, omitidos: 0 }],
          ["system", "tenant_purge_step", "tenants", { step: "delete_logo", count: 1 }],
          ["system", "tenant_purge_step", "tenants", { step: "mark_tenant_purged" }],
          [
            "staff",
            "anonymize_end_customer",
            "end_customers",
            { fields_anonymized: ["phone", "name", "channel_user_id", "payments.payer"], bookings_cancelled: 1 },
          ],
          ["platform_admin", "store_tenant_integration", "tenant_integrations", { integration_type: "telegram_bot" }],
          ["staff", "connect_google_calendar", "tenant_integrations", { professional_id: "p-1" }],
          [
            "platform_admin",
            "owner_totp_reset_failed",
            "tenant_users",
            { usuario_id: "u-9", motivo: "Perdió el celular", paso: "sesiones_final", factores_eliminados: 1 },
          ],
          ["platform_admin", "tenant_invite_failed", "tenant_users", { motivo: "ErrorInvitacion" }],
          ["staff", "google_calendar_revocation_failed", "professionals", { motivo: "http_403" }],
          ["platform_admin", "tenant_slug_change", "tenants", { slug_anterior: "a-1", slug_nuevo: "a-2" }],
          ["staff", "service_updated", "services", { campos: ["duration_minutes"], precio: { anterior: 100, nuevo: null } }],
          [
            "staff",
            "professional_service_assigned",
            "professional_services",
            { service_id: "s-1", confirmation_mode: { anterior: null, nuevo: "approval" } },
          ],
          [
            "system",
            "calendar_scrub_retry_failed",
            "tenants",
            { event_id: "ev-1", integration_id: "i-1", motivo: "sin_permiso", attempt: 2 },
          ],
        ] as const
      ).map(([actor_type, action, entity, metadata], i) => ({
        id: `a-${i}`,
        action,
        actor_type,
        entity,
        metadata,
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
          metadata: { event_id: "ev-1", intentos: 2, integration_id: "i-1", motivo: "token_vencido" },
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
    ...extra,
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
    ["/configuracion", "Configuración"],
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
    await usuario.click(await screen.findByRole("button", { name: "Reiniciar segundo factor" }));
    await usuario.click(screen.getByRole("button", { name: "Dar de baja" }));
    await usuario.type(screen.getByLabelText(/Dirección web nueva/), "otra-direccion");
    await usuario.click(screen.getByRole("button", { name: "Cambiar dirección web" }));
    expect(screen.getAllByRole("alertdialog")).toHaveLength(3);
    sinIngles();
  });

  it("auditoría", async () => {
    backend();
    montarEn(`${T}/auditoria`);
    await screen.findByText("Alta de negocio", { selector: ".fila-titulo" });
    for (const detalle of [
      "antes: Activo; ahora: Suspendido",
      "motivo: falló el envío de la invitación",
      "motivo: error del servicio de Google (HTTP 403)",
      "vista: un turno; turno: b-1",
      "de: pendiente; a: confirmado",
      "paso: relevamiento de cuentas de acceso; cantidad: 2; emails de invitación borrados: 1",
      "datos anonimizados: teléfono, nombre, identificador del canal, datos del pagador; turnos cancelados: 1",
      "servicio: s-1; confirmación: (antes: sin valor; ahora: con aprobación)",
    ]) {
      const hay = screen.getAllByText((_, el) => (el?.matches(".fila-detalle") ?? false) && (el?.textContent ?? "").endsWith(detalle));
      expect(hay.length).toBeGreaterThan(0);
    }
    sinIngles();
  });

  it("ficha: el plan se muestra en español", async () => {
    backend();
    montarEn(T);
    expect(await screen.findByText("Piloto")).toBeInTheDocument();
    sinIngles();
  });

  it("el filtro de acción muestra los nombres y manda el código", async () => {
    backend();
    const usuario = userEvent.setup();
    montarEn(`${T}/auditoria`);
    await usuario.selectOptions(await screen.findByLabelText("Acción"), "Alta de negocio");
    expect(screen.getByLabelText("Acción")).toHaveValue("tenant_create");
  });

  it("notificaciones", async () => {
    backend();
    const usuario = userEvent.setup();
    montarEn("/avisos-con-fallas");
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
    await screen.findByText("No hay turnos.");
    for (const vista of ["Clientes", "Servicios", "Profesionales", "Packs"]) {
      await usuario.click(screen.getByRole("button", { name: vista }));
      if (vista === "Clientes") await screen.findByText(/Panel del negocio/);
      else if (vista === "Packs") await screen.findByText(/No corresponde/);
      else await screen.findByText(vista === "Servicios" ? "No hay servicios." : "No hay profesionales.");
      sinIngles();
    }
  });

  it("ingreso", async () => {
    instalarBackend({ "GET /auth/sesion": [SIN_SESION], "POST /auth/refrescar": [SIN_SESION] });
    montarEn("/login");
    await screen.findByRole("button", { name: "Ingresar" });
    sinIngles();
  });

  async function alerta(texto: string) {
    expect(await screen.findByText(texto)).toHaveAttribute("role", "alert");
    sinIngles();
  }

  it.each([
    [409, "slug_en_uso", "Ya existe un tenant con ese slug", "Esa dirección ya está en uso."],
    [422, "datos_invalidos", "owner_email no es un email válido", "Revisá el email."],
    [422, "datos_invalidos", "owner_nombre tiene caracteres no permitidos",
      "Revisá el nombre del dueño: es obligatorio, de hasta 120 caracteres y sin caracteres especiales."],
    [422, "datos_invalidos", "name tiene caracteres no permitidos",
      "Revisá el nombre del negocio: es obligatorio y sin caracteres especiales."],
    [422, "datos_invalidos", "tenant_data debe ser un objeto", "Revisá los datos ingresados."],
    [422, "datos_invalidos", "settings debe ser un objeto", "Revisá los datos ingresados."],
  ])("alta rechazada (%i %s: %s)", async (status, codigo, delServidor, propio) => {
    backend({ "POST /tenants": [errorDelBackend(status, codigo, delServidor)] });
    const usuario = userEvent.setup();
    montarEn("/tenants/nuevo");
    await usuario.type(await screen.findByLabelText("Nombre del negocio"), "Peluquería Ana");
    await usuario.type(screen.getByLabelText(/^Dirección web/), "peluqueria-ana");
    await usuario.type(screen.getByLabelText("Nombre del dueño"), "Ana Gómez");
    await usuario.type(screen.getByLabelText(/^Email del dueño/), "ana@example.com");
    await usuario.click(screen.getByRole("button", { name: "Dar de alta e invitar" }));
    await alerta(propio);
  });

  it.each([
    [409, "invitacion_no_pendiente", "El owner ya tiene cuenta: no hay invitación pendiente",
      "El dueño ya tiene cuenta: no hay ninguna invitación pendiente."],
    [409, "invitacion_no_pendiente", "No hay un email de invitación guardado: pasá el email del owner",
      "No hay un email de invitación guardado: completá el email del dueño."],
    [404, "tenant_no_encontrado", "El tenant no existe o no tiene owner", "El negocio no existe o no tiene un dueño."],
  ])("reenvío rechazado (%i %s: %s)", async (status, codigo, delServidor, propio) => {
    backend({ [`POST ${T}/reenviar-invitacion`]: [errorDelBackend(status, codigo, delServidor)] });
    const usuario = userEvent.setup();
    montarEn(T);
    await usuario.click(await screen.findByRole("button", { name: "Reenviar invitación" }));
    await alerta(propio);
  });

  it("transición inválida: dice el estado en español", async () => {
    const mensaje = "No se puede suspender un tenant en estado 'suspended'";
    backend({ [`POST ${T}/suspender`]: [errorDelBackend(409, "transicion_invalida", mensaje)] });
    const usuario = userEvent.setup();
    montarEn(T);
    await usuario.click(await screen.findByRole("button", { name: "Suspender negocio" }));
    await usuario.click(screen.getByRole("button", { name: "Sí, suspender" }));
    await alerta("No se puede suspender un negocio en estado «suspendido».");
  });

  it.each([
    [`${T}`, "El negocio no existe."],
    [`${T}/auditoria`, "No pudimos cargar la auditoría."],
  ])("negocio inexistente en %s", async (ruta, texto) => {
    const noExiste = [errorDelBackend(404, "tenant_no_encontrado", "El tenant no existe")];
    backend({ [`GET ${T}`]: noExiste, [`GET ${T}/facturacion`]: noExiste, [`GET ${T}/audit-log`]: noExiste });
    montarEn(ruta);
    await alerta(texto);
  });

  it("negocio inexistente en facturación y en la vista de solo lectura", async () => {
    const noExiste = [errorDelBackend(404, "tenant_no_encontrado", "El tenant no existe")];
    backend({ [`GET ${T}/facturacion`]: noExiste, [`POST ${T}/impersonar/bookings`]: noExiste });
    const usuario = userEvent.setup();
    const ficha = montarEn(T);
    await alerta("El negocio no existe.");
    ficha.unmount();
    montarEn(`${T}/impersonar`);
    await usuario.type(await screen.findByLabelText("Motivo"), "Consulta de soporte");
    await usuario.click(screen.getByRole("button", { name: "Ver datos" }));
    await alerta("No pudimos cargar esta lista.");
  });

  it("mensajes de error de dirección web y código de verificación", () => {
    const de = (codigo: string) => new ErrorApi(409, codigo, "detalle del servidor");
    const mensajes = [
      ...["slug_invalido", "slug_reservado", "slug_en_uso", "slug_sin_cambio", "cambio_slug_concurrente", "purga_en_curso",
        "transicion_invalida", "tenant_no_encontrado", "otro"].map((c) => mensajeDeCambioSlug(de(c))),
      ...["motivo_invalido", "owner_sin_cuenta", "usuario_no_es_owner", "tenant_no_encontrado",
        "auth_no_disponible", "sesiones_no_cerradas", "sesiones_no_cerradas_tras_borrar", "otro"].map((c) => mensajeDeResetTotp(de(c))),
    ];
    expect(mensajes.filter((m) => EN_INGLES.test(m))).toEqual([]);
  });
});
