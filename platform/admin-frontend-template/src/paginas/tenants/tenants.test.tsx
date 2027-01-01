import { readFileSync } from "node:fs";
import { join } from "node:path";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Tenant } from "../../api/panel";
import { instalarBackend, sesionDe } from "../../test/falsoBackend";
import { montarEn } from "../../test/montar";

afterEach(() => {
  vi.unstubAllGlobals();
});

const ID = "aaaaaaaa-0000-0000-0000-000000000001";
const SESION = { "GET /auth/sesion": [sesionDe({ aal: "aal2" })] };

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

const FACTURACION = {
  [`GET /tenants/${ID}/facturacion`]: [{ cuerpo: { tenant_id: ID, paid_until: null, billing_notes: null } }],
  [`GET /tenants/${ID}/owners`]: [{ cuerpo: [] }],
};

function error(status: number, codigo: string, mensaje: string) {
  return { status, cuerpo: { detail: { codigo, mensaje } } };
}

describe("lista de tenants", () => {
  it("muestra cada tenant con su estado, el pago y la fecha en hora de Buenos Aires", async () => {
    instalarBackend({
      ...SESION,
      "GET /tenants": [
        {
          cuerpo: [
            tenant(),
            tenant({ id: "b", name: "Gym Sur", slug: "gym-sur", status: "suspended", invitacion_pendiente: true }),
          ],
        },
      ],
    });
    montarEn("/tenants");
    expect(await screen.findByRole("link", { name: "Peluquería Ana" })).toHaveAttribute("href", `/tenants/${ID}`);
    const fila = screen.getByRole("link", { name: "Peluquería Ana" }).closest("tr")!;
    expect(within(fila).getByText("Activo")).toBeInTheDocument();
    expect(within(fila).getByText("15/11/2026")).toBeInTheDocument();
    // 14:30 UTC son las 11:30 en Buenos Aires.
    expect(within(fila).getByText(/05\/10\/2026.*11:30/)).toBeInTheDocument();
    const otra = screen.getByRole("link", { name: "Gym Sur" }).closest("tr")!;
    expect(within(otra).getByText("Suspendido")).toBeInTheDocument();
    expect(within(otra).getByText(/Invitación pendiente/)).toBeInTheDocument();
  });

  it("filtra por estado en el backend", async () => {
    const backend = instalarBackend({ ...SESION, "GET /tenants": [{ cuerpo: [tenant()] }] });
    const usuario = userEvent.setup();
    montarEn("/tenants");
    await screen.findByRole("link", { name: "Peluquería Ana" });
    await usuario.selectOptions(screen.getByLabelText("Estado"), "inactive");
    await waitFor(() => expect(backend.llamadas.some((l) => l.url === "/tenants?status=inactive")).toBe(true));
  });
});

describe("estados de la lista y marco", () => {
  it("sin negocios lo dice", async () => {
    instalarBackend({ ...SESION, "GET /tenants": [{ cuerpo: [] }] });
    montarEn("/tenants");
    expect(await screen.findByText("Todavía no hay negocios.")).toBeInTheDocument();
  });

  it("si la carga falla muestra el error y permite reintentar", async () => {
    instalarBackend({ ...SESION, "GET /tenants": [error(500, "error_interno", "x"), { cuerpo: [tenant()] }] });
    const usuario = userEvent.setup();
    montarEn("/tenants");
    await usuario.click(await screen.findByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("link", { name: "Peluquería Ana" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("la navegación marca la sección actual y la tabla conserva sus roles", async () => {
    instalarBackend({ ...SESION, "GET /tenants": [{ cuerpo: [tenant()] }] });
    montarEn("/tenants");
    expect(await screen.findByRole("table")).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Secciones" });
    expect(within(nav).getByRole("link", { name: "Negocios" })).toHaveAttribute("aria-current", "page");
    expect(screen.getAllByRole("columnheader")).toHaveLength(6);
  });
});

describe("identidad del owner", () => {
  it("la lista muestra nombre y email del owner, o Sin nombre si no se conoce", async () => {
    instalarBackend({
      ...SESION,
      "GET /tenants": [
        { cuerpo: [tenant(), tenant({ id: "b", name: "Gym Sur", owner_nombre: null, owner_email: "gym@example.com" })] },
      ],
    });
    montarEn("/tenants");
    expect(await screen.findByText("Ana Gómez")).toBeInTheDocument();
    expect(screen.getByText("ana.owner@example.com")).toBeInTheDocument();
    expect(screen.getByText("Sin nombre")).toBeInTheDocument();
    expect(screen.getByText("gym@example.com")).toBeInTheDocument();
  });

  it("la ficha muestra nombre y email del owner", async () => {
    instalarBackend({ ...SESION, ...FACTURACION, [`GET /tenants/${ID}`]: [{ cuerpo: tenant() }] });
    montarEn(`/tenants/${ID}`);
    const dd = (await screen.findByText("Dueño")).nextElementSibling as HTMLElement;
    expect(dd).toHaveTextContent("Ana Gómez");
    expect(dd).toHaveTextContent("ana.owner@example.com");
  });
});

describe("alta de tenant", () => {
  async function completar(usuario: ReturnType<typeof userEvent.setup>) {
    await usuario.type(await screen.findByLabelText("Nombre del negocio"), "Peluquería Ana");
    await usuario.type(screen.getByLabelText(/^Dirección web/), "peluqueria-ana");
    await usuario.type(screen.getByLabelText(/^Nombre del dueño/), "Ana Gómez");
    await usuario.type(screen.getByLabelText(/^Email del dueño/), "ana@example.com");
    await usuario.click(screen.getByRole("button", { name: "Dar de alta e invitar" }));
  }

  it("crea el tenant y confirma que la invitación salió", async () => {
    const backend = instalarBackend({
      ...SESION,
      "POST /tenants": [{ status: 201, cuerpo: { tenant_id: ID, estado_invitacion: "ok" } }],
    });
    const usuario = userEvent.setup();
    montarEn("/tenants/nuevo");
    await completar(usuario);

    expect(await screen.findByRole("status")).toHaveTextContent("Listo. Le mandamos la invitación a ana@example.com.");
    expect(backend.llamadas.find((l) => l.clave === "POST /tenants")?.cuerpo).toEqual({
      name: "Peluquería Ana",
      slug: "peluqueria-ana",
      owner_email: "ana@example.com",
      owner_nombre: "Ana Gómez",
    });
    expect(screen.getByRole("link", { name: /ficha del negocio/ })).toHaveAttribute("href", `/tenants/${ID}`);
    // El email solo aparece en la confirmación: el formulario ya no está.
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("muestra el 422 datos_invalidos del nombre del owner", async () => {
    instalarBackend({
      ...SESION,
      "POST /tenants": [
        {
          status: 422,
          cuerpo: { detail: { codigo: "datos_invalidos", mensaje: "owner_nombre no puede superar 120 caracteres" } },
        },
      ],
    });
    const usuario = userEvent.setup();
    montarEn("/tenants/nuevo");
    await completar(usuario);
    expect(await screen.findByRole("alert")).toHaveTextContent("Revisá el nombre del dueño");
  });

  it("un 422 con formato viejo (lista) muestra un mensaje genérico y no rompe el formulario", async () => {
    instalarBackend({
      ...SESION,
      "POST /tenants": [{ status: 422, cuerpo: { detail: [{ loc: ["body", "slug"], msg: "inválido" }] } }],
    });
    const usuario = userEvent.setup();
    montarEn("/tenants/nuevo");
    await completar(usuario);
    expect(await screen.findByRole("alert")).toHaveTextContent("Revisá los datos ingresados");
    expect(screen.getByRole("button", { name: "Dar de alta e invitar" })).toBeEnabled();
  });

  it("si el email ya tiene cuenta, la confirmación explica que se le sumó el negocio sin invitación nueva", async () => {
    instalarBackend({
      ...SESION,
      "POST /tenants": [{ status: 201, cuerpo: { tenant_id: ID, estado_invitacion: "ok", cuenta_existente: true } }],
    });
    montarEn("/tenants/nuevo");
    const usuario = userEvent.setup();
    await usuario.type(await screen.findByLabelText("Nombre del negocio"), "Peluquería Ana");
    await usuario.type(screen.getByLabelText(/^Dirección web/), "peluqueria-ana");
    await usuario.type(screen.getByLabelText("Nombre del dueño"), "Ana Gómez");
    await usuario.type(screen.getByLabelText(/^Email del dueño/), "ana@example.com");
    await usuario.click(screen.getByRole("button", { name: "Dar de alta e invitar" }));
    const estado = await screen.findByRole("status");
    expect(estado).toHaveTextContent("ya tenía cuenta: se le sumó este negocio, sin invitación nueva");
    expect(estado).not.toHaveTextContent("Le mandamos la invitación");
  });

  it("avisa si la invitación quedó pendiente", async () => {
    instalarBackend({
      ...SESION,
      "POST /tenants": [{ status: 201, cuerpo: { tenant_id: ID, estado_invitacion: "invite_pendiente" } }],
    });
    const usuario = userEvent.setup();
    montarEn("/tenants/nuevo");
    await completar(usuario);
    expect(await screen.findByRole("alert")).toHaveTextContent("reenviá la invitación desde la ficha");
  });

  it("muestra el 409 de slug repetido y deja corregir", async () => {
    instalarBackend({
      ...SESION,
      "POST /tenants": [error(409, "slug_en_uso", "Ya existe un tenant con ese slug")],
    });
    const usuario = userEvent.setup();
    montarEn("/tenants/nuevo");
    await completar(usuario);
    expect(await screen.findByRole("alert")).toHaveTextContent("Esa dirección ya está en uso.");
    expect(screen.getByRole("button", { name: "Dar de alta e invitar" })).toBeEnabled();
  });

  // Administración no manda `Idempotency-Key`: lo que impide el segundo alta es que la dirección web es única.
  it("un alta dudosa, frenada por el tope y reintentada manda siempre lo mismo y no duplica el negocio", async () => {
    const backend = instalarBackend({
      ...SESION,
      "POST /tenants": [
        error(503, "no_disponible", "No disponible"),
        error(429, "demasiados_pedidos", "Demasiados pedidos"),
        error(409, "slug_en_uso", "Ya existe un tenant con ese slug"),
      ],
    });
    const usuario = userEvent.setup();
    montarEn("/tenants/nuevo");
    await completar(usuario);
    const enviar = () => screen.getByRole("button", { name: "Dar de alta e invitar" });
    for (const envios of [2, 3]) {
      await screen.findByRole("alert");
      await waitFor(() => expect(enviar()).toBeEnabled());
      await usuario.click(enviar());
      await waitFor(() => expect(backend.cuantas("POST /tenants")).toBe(envios));
    }

    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Esa dirección ya está en uso."));
    const cuerpos = backend.llamadas.filter((l) => l.clave === "POST /tenants").map((l) => l.cuerpo);
    expect(cuerpos).toHaveLength(3);
    expect(cuerpos[1]).toEqual(cuerpos[0]);
    expect(cuerpos[2]).toEqual(cuerpos[0]);
    expect(screen.queryByRole("heading", { name: "Negocio creado" })).not.toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});

describe("alta de tenant: errores pegados al campo", () => {
  async function completar(usuario: ReturnType<typeof userEvent.setup>, email = "ana@example.com") {
    await usuario.type(await screen.findByLabelText("Nombre del negocio"), "Peluquería Ana");
    await usuario.type(screen.getByLabelText("Dirección web"), "peluqueria-ana");
    await usuario.type(screen.getByLabelText("Nombre del dueño"), "Ana Gómez");
    await usuario.type(screen.getByLabelText("Email del dueño"), email);
    await usuario.click(screen.getByRole("button", { name: "Dar de alta e invitar" }));
  }

  async function quedaEnElCampo(usuario: ReturnType<typeof userEvent.setup>, etiqueta: string, texto: string) {
    expect(await screen.findByRole("alert")).toHaveTextContent(texto);
    const campo = screen.getByLabelText(etiqueta);
    expect(campo).toHaveAttribute("aria-invalid", "true");
    expect(campo).toHaveAccessibleDescription(expect.stringContaining(texto));
    expect(campo).toHaveFocus();
    await usuario.type(campo, "a");
    expect(campo).not.toHaveAttribute("aria-invalid");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  }

  it.each([
    [409, "slug_en_uso", "x", "Dirección web", "Esa dirección ya está en uso."],
    [409, "slug_reservado", "x", "Dirección web", "Esa dirección web está reservada por la plataforma"],
    [422, "slug_invalido", "x", "Dirección web", "La dirección web no es válida"],
    [422, "datos_invalidos", "owner_email no es un email válido", "Email del dueño", "Revisá el email."],
  ])("rechazo del servidor %i %s", async (status, codigo, mensaje, etiqueta, texto) => {
    instalarBackend({ ...SESION, "POST /tenants": [error(status, codigo, mensaje)] });
    const usuario = userEvent.setup();
    montarEn("/tenants/nuevo");
    await completar(usuario);
    await quedaEnElCampo(usuario, etiqueta, texto);
  });

  it("un email mal escrito se avisa en el campo, sin el globo del navegador y sin llamar al backend", async () => {
    const backend = instalarBackend(SESION);
    const usuario = userEvent.setup();
    montarEn("/tenants/nuevo");
    const email = await screen.findByLabelText("Email del dueño");
    // El navegador no muestra su globo cuando se cancela el evento `invalid`.
    let cancelado = false;
    document.addEventListener("invalid", (e) => queueMicrotask(() => (cancelado = e.defaultPrevented)), { capture: true, once: true });
    await completar(usuario, "ana.example.com");
    expect(email).toHaveValue("ana.example.com");
    expect(cancelado).toBe(true);
    await quedaEnElCampo(usuario, "Email del dueño", "Revisá el email.");
    expect(backend.cuantas("POST /tenants")).toBe(0);
  });
});

describe("ficha: ciclo de vida", () => {
  function ficha(t: Tenant, extra: Record<string, unknown[]> = {}) {
    return instalarBackend({
      ...SESION,
      ...FACTURACION,
      [`GET /tenants/${ID}`]: [{ cuerpo: t }],
      ...extra,
    } as Parameters<typeof instalarBackend>[0]);
  }

  it.each([
    ["active", ["Suspender negocio", "Dar de baja"], ["Reactivar negocio"]],
    ["suspended", ["Reactivar negocio", "Dar de baja"], ["Suspender negocio"]],
    ["inactive", ["Reactivar negocio"], ["Suspender negocio", "Dar de baja"]],
    ["purging", [], ["Suspender negocio", "Dar de baja", "Reactivar negocio"]],
    ["purged", [], ["Suspender negocio", "Dar de baja", "Reactivar negocio"]],
  ] as const)("en estado %s ofrece solo las acciones válidas", async (status, si, no) => {
    ficha(tenant({ status }));
    montarEn(`/tenants/${ID}`);
    await screen.findByRole("heading", { name: "Peluquería Ana" });
    for (const nombre of si) expect(screen.getByRole("button", { name: nombre })).toBeInTheDocument();
    for (const nombre of no) expect(screen.queryByRole("button", { name: nombre })).not.toBeInTheDocument();
    if (status === "purged") {
      expect(screen.getByText(/fue purgado/)).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: /Consulta de soporte/ })).not.toBeInTheDocument();
    }
  });

  it("en purga en curso muestra el badge y explica que no admite acciones", async () => {
    ficha(tenant({ status: "purging" }));
    montarEn(`/tenants/${ID}`);
    await screen.findByRole("heading", { name: "Peluquería Ana" });
    expect(screen.getAllByText("Purgando").length).toBeGreaterThan(0);
    expect(screen.getByText(/purga de este negocio está en curso/)).toBeInTheDocument();
  });

  it("el listado muestra el badge Purgando para un tenant en purging", async () => {
    instalarBackend({
      ...SESION,
      "GET /tenants": [{ cuerpo: [tenant({ status: "purging" })] }],
    });
    montarEn("/tenants");
    const fila = (await screen.findByRole("link", { name: "Peluquería Ana" })).closest("tr")!;
    expect(within(fila).getByText("Purgando")).toBeInTheDocument();
  });

  it("si el backend responde purga_en_curso lo muestra con un mensaje claro", async () => {
    ficha(tenant(), {
      [`POST /tenants/${ID}/suspender`]: [error(409, "purga_en_curso", "x")],
    });
    const usuario = userEvent.setup();
    montarEn(`/tenants/${ID}`);
    await usuario.click(await screen.findByRole("button", { name: "Suspender negocio" }));
    await usuario.click(screen.getByRole("button", { name: "Sí, suspender" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/purga de este negocio está en curso/);
  });

  it("suspende y recarga la ficha con el estado nuevo", async () => {
    const backend = ficha(tenant(), {
      [`GET /tenants/${ID}`]: [{ cuerpo: tenant() }, { cuerpo: tenant({ status: "suspended" }) }],
      [`POST /tenants/${ID}/suspender`]: [{ status: 204 }],
    });
    const usuario = userEvent.setup();
    montarEn(`/tenants/${ID}`);
    await usuario.click(await screen.findByRole("button", { name: "Suspender negocio" }));
    await usuario.click(screen.getByRole("button", { name: "Sí, suspender" }));

    expect(await screen.findByRole("button", { name: "Reactivar negocio" })).toBeInTheDocument();
    expect(screen.getByText("Negocio suspendido.")).toBeInTheDocument();
    expect(backend.cuantas(`POST /tenants/${ID}/suspender`)).toBe(1);
  });

  it("una transición inválida (409) muestra el error y refresca el estado real", async () => {
    ficha(tenant(), {
      [`GET /tenants/${ID}`]: [{ cuerpo: tenant() }, { cuerpo: tenant({ status: "inactive" }) }],
      [`POST /tenants/${ID}/suspender`]: [error(409, "transicion_invalida", "No se puede suspender un tenant en estado 'inactive'")],
    });
    const usuario = userEvent.setup();
    montarEn(`/tenants/${ID}`);
    await usuario.click(await screen.findByRole("button", { name: "Suspender negocio" }));
    await usuario.click(screen.getByRole("button", { name: "Sí, suspender" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("No se puede suspender un negocio en estado «de baja».");
    expect(await screen.findByRole("button", { name: "Reactivar negocio" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Suspender negocio" })).not.toBeInTheDocument();
  });

  it("dar de baja exige explicar el período de gracia y escribir el slug", async () => {
    const backend = ficha(tenant(), {
      "GET /settings": [{ cuerpo: { tenant_deletion_grace_period_days: 90 } }],
      [`GET /tenants/${ID}`]: [{ cuerpo: tenant() }, { cuerpo: tenant({ status: "inactive", deactivated_at: "2026-10-05T15:00:00Z" }) }],
      [`POST /tenants/${ID}/dar-de-baja`]: [{ status: 204 }],
    });
    const usuario = userEvent.setup();
    montarEn(`/tenants/${ID}`);
    await usuario.click(await screen.findByRole("button", { name: "Dar de baja" }));

    const dialogo = await screen.findByRole("alertdialog");
    expect(await within(dialogo).findByText(/período de gracia de 90 días/)).toBeInTheDocument();
    expect(within(dialogo).getByText(/el borrado es definitivo/)).toBeInTheDocument();
    const confirmar = within(dialogo).getByRole("button", { name: "Dar de baja" });
    expect(confirmar).toBeDisabled();
    expect(backend.cuantas(`POST /tenants/${ID}/dar-de-baja`)).toBe(0);

    await usuario.type(within(dialogo).getByLabelText(/Escribí peluqueria-ana para confirmar/), "otro-slug");
    expect(confirmar).toBeDisabled();
    await usuario.clear(within(dialogo).getByLabelText(/Escribí peluqueria-ana para confirmar/));
    await usuario.type(within(dialogo).getByLabelText(/Escribí peluqueria-ana para confirmar/), "peluqueria-ana");
    await usuario.click(confirmar);

    expect(await screen.findByText("Negocio dado de baja.")).toBeInTheDocument();
    expect(backend.cuantas(`POST /tenants/${ID}/dar-de-baja`)).toBe(1);
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(await screen.findByRole("button", { name: "Reactivar negocio" })).toBeInTheDocument();
  });

  it("cancelar la confirmación no da de baja", async () => {
    const backend = ficha(tenant());
    const usuario = userEvent.setup();
    montarEn(`/tenants/${ID}`);
    await usuario.click(await screen.findByRole("button", { name: "Dar de baja" }));
    await usuario.click(await screen.findByRole("button", { name: "Volver" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(backend.cuantas(`POST /tenants/${ID}/dar-de-baja`)).toBe(0);
  });
});

describe("ficha: invitación pendiente", () => {
  it("reenvía sin volver a pedir el email y deja de mostrarse como pendiente", async () => {
    const backend = instalarBackend({
      ...SESION,
      ...FACTURACION,
      [`GET /tenants/${ID}`]: [
        { cuerpo: tenant({ invitacion_pendiente: true }) },
        { cuerpo: tenant({ invitacion_pendiente: false }) },
      ],
      [`POST /tenants/${ID}/reenviar-invitacion`]: [{ cuerpo: { tenant_id: ID, estado_invitacion: "ok" } }],
    });
    const usuario = userEvent.setup();
    montarEn(`/tenants/${ID}`);
    await usuario.click(await screen.findByRole("button", { name: "Reenviar invitación" }));

    expect(await screen.findByText("Invitación enviada.")).toBeInTheDocument();
    expect(backend.llamadas.find((l) => l.clave === `POST /tenants/${ID}/reenviar-invitacion`)?.cuerpo).toBeUndefined();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Reenviar invitación" })).not.toBeInTheDocument());
  });

  it("si el email ya tiene cuenta, el reenvío lo explica en vez de decir que envió la invitación", async () => {
    instalarBackend({
      ...SESION,
      [`GET /tenants/${ID}`]: [
        { cuerpo: tenant({ invitacion_pendiente: true }) },
        { cuerpo: tenant({ invitacion_pendiente: false }) },
      ],
      [`GET /tenants/${ID}/facturacion`]: [{ cuerpo: { tenant_id: ID, paid_until: null, billing_notes: null } }],
      [`POST /tenants/${ID}/reenviar-invitacion`]: [{ cuerpo: { tenant_id: ID, estado_invitacion: "ok", cuenta_existente: true } }],
    });
    montarEn(`/tenants/${ID}`);
    const usuario = userEvent.setup();
    await usuario.click(await screen.findByRole("button", { name: "Reenviar invitación" }));
    expect(await screen.findByText(/ya tenía cuenta: se le sumó este negocio, sin invitación nueva/)).toBeInTheDocument();
    expect(screen.queryByText("Invitación enviada.")).not.toBeInTheDocument();
  });

  it("permite corregir el email y muestra el 409 si ya no hay invitación pendiente", async () => {
    const backend = instalarBackend({
      ...SESION,
      ...FACTURACION,
      [`GET /tenants/${ID}`]: [{ cuerpo: tenant({ invitacion_pendiente: true }) }],
      [`POST /tenants/${ID}/reenviar-invitacion`]: [
        error(409, "invitacion_no_pendiente", "El tenant no tiene una invitación pendiente"),
      ],
    });
    const usuario = userEvent.setup();
    montarEn(`/tenants/${ID}`);
    await usuario.type(await screen.findByLabelText(/Corregir el nombre/), "Ana Nueva");
    await usuario.type(screen.getByLabelText(/Corregir el email/), "nuevo@example.com");
    await usuario.click(screen.getByRole("button", { name: "Reenviar invitación" }));

    expect(await screen.findByText("El dueño ya tiene cuenta: no hay ninguna invitación pendiente.")).toBeInTheDocument();
    expect(backend.llamadas.find((l) => l.clave === `POST /tenants/${ID}/reenviar-invitacion`)?.cuerpo).toEqual({
      owner_email: "nuevo@example.com",
      owner_nombre: "Ana Nueva",
    });
  });

  it("reenvía solo con el nombre corregido", async () => {
    const backend = instalarBackend({
      ...SESION,
      ...FACTURACION,
      [`GET /tenants/${ID}`]: [{ cuerpo: tenant({ invitacion_pendiente: true }) }],
      [`POST /tenants/${ID}/reenviar-invitacion`]: [{ cuerpo: { tenant_id: ID, estado_invitacion: "ok" } }],
    });
    const usuario = userEvent.setup();
    montarEn(`/tenants/${ID}`);
    await usuario.type(await screen.findByLabelText(/Corregir el nombre/), "Solo Nombre");
    await usuario.click(screen.getByRole("button", { name: "Reenviar invitación" }));
    expect(await screen.findByText("Invitación enviada.")).toBeInTheDocument();
    expect(backend.llamadas.find((l) => l.clave === `POST /tenants/${ID}/reenviar-invitacion`)?.cuerpo).toEqual({
      owner_nombre: "Solo Nombre",
    });
  });

  it("sin invitación pendiente no ofrece reenviar", async () => {
    instalarBackend({ ...SESION, ...FACTURACION, [`GET /tenants/${ID}`]: [{ cuerpo: tenant() }] });
    montarEn(`/tenants/${ID}`);
    await screen.findByRole("heading", { name: "Peluquería Ana" });
    expect(screen.queryByRole("button", { name: "Reenviar invitación" })).not.toBeInTheDocument();
  });
});

describe("ficha: facturación", () => {
  it("carga el estado de pago y guarda los dos campos; vaciar uno manda null", async () => {
    const backend = instalarBackend({
      ...SESION,
      [`GET /tenants/${ID}`]: [{ cuerpo: tenant() }],
      [`GET /tenants/${ID}/facturacion`]: [
        { cuerpo: { tenant_id: ID, paid_until: "2026-11-15", billing_notes: "Transferencia de octubre" } },
      ],
      [`PUT /tenants/${ID}/facturacion`]: [{ cuerpo: { tenant_id: ID, paid_until: "2026-12-15", billing_notes: null } }],
    });
    const usuario = userEvent.setup();
    montarEn(`/tenants/${ID}`);
    const fecha = await screen.findByLabelText("Pagado hasta");
    expect(fecha).toHaveValue("2026-11-15");
    expect(screen.getByLabelText("Notas de facturación")).toHaveValue("Transferencia de octubre");

    await usuario.clear(fecha);
    await usuario.type(fecha, "2026-12-15");
    await usuario.clear(screen.getByLabelText("Notas de facturación"));
    await usuario.click(screen.getByRole("button", { name: "Guardar facturación" }));

    expect(await screen.findByText("Facturación guardada.")).toBeInTheDocument();
    expect(backend.llamadas.find((l) => l.clave === `PUT /tenants/${ID}/facturacion`)?.cuerpo).toEqual({
      paid_until: "2026-12-15",
      billing_notes: null,
    });
  });
});

describe("ficha: credencial de Telegram", () => {
  const RESPUESTA_PUT = {
    cuerpo: {
      integration_id: "i-1",
      tenant_id: ID,
      integration_type: "telegram_bot",
      webhook_key: "11111111-2222-3333-4444-555555555555",
    },
  };
  const CLAVE_PUT = `PUT /tenants/${ID}/integraciones/telegram_bot`;

  function montarFicha(respuestas: object[]) {
    const backend = instalarBackend({
      ...SESION,
      ...FACTURACION,
      [`GET /tenants/${ID}`]: [{ cuerpo: tenant() }],
      [CLAVE_PUT]: respuestas,
    });
    return { backend, ...montarEn(`/tenants/${ID}`) };
  }

  it("manda el JSON {bot_token, webhook_secret}, muestra una vez el secreto y vacía los campos", async () => {
    const { backend, container } = montarFicha([RESPUESTA_PUT]);
    const usuario = userEvent.setup();
    const campo = await screen.findByLabelText(/Token del bot/);
    expect(campo).toHaveAttribute("type", "password");
    await usuario.type(campo, "123456:ABC-super-secreto");
    await usuario.type(screen.getByLabelText(/Secreto del webhook/), "mi_secreto-1_largo-suficiente-xyz0123-aaaaaaaaaaaaaaaaaaaaaaaaaaa");
    await usuario.click(screen.getByRole("button", { name: "Guardar credencial" }));

    expect(await screen.findByText(/Credencial guardada/)).toBeInTheDocument();
    expect(screen.getByText("11111111-2222-3333-4444-555555555555")).toBeInTheDocument();
    expect(screen.getByText("mi_secreto-1_largo-suficiente-xyz0123-aaaaaaaaaaaaaaaaaaaaaaaaaaa")).toBeInTheDocument();
    expect(screen.getByText(/Copialo ahora/)).toBeInTheDocument();
    const cuerpo = backend.llamadas.find((l) => l.clave === CLAVE_PUT)?.cuerpo as { secret: string };
    expect(JSON.parse(cuerpo.secret)).toEqual({ bot_token: "123456:ABC-super-secreto", webhook_secret: "mi_secreto-1_largo-suficiente-xyz0123-aaaaaaaaaaaaaaaaaaaaaaaaaaa" });
    expect(screen.getByLabelText(/Token del bot/)).toHaveValue("");
    expect(screen.getByLabelText(/Secreto del webhook/)).toHaveValue("");
    expect(container.innerHTML).not.toContain("super-secreto");
    expect(screen.getByRole("button", { name: "Guardar credencial" })).toBeDisabled();
  });

  it("genera un secreto aleatorio de 64+ caracteres válidos cuando el campo queda vacío", async () => {
    const { backend } = montarFicha([RESPUESTA_PUT]);
    const usuario = userEvent.setup();
    await usuario.type(await screen.findByLabelText(/Token del bot/), "123456:ABCdef");
    await usuario.click(screen.getByRole("button", { name: "Guardar credencial" }));

    await screen.findByText(/Credencial guardada/);
    const cuerpo = backend.llamadas.find((l) => l.clave === CLAVE_PUT)?.cuerpo as { secret: string };
    const { webhook_secret } = JSON.parse(cuerpo.secret) as { webhook_secret: string };
    expect(webhook_secret).toMatch(/^[A-Za-z0-9_-]{64,}$/);
    expect(screen.getByText(webhook_secret)).toBeInTheDocument();
  });

  it("valida el borde del secreto del webhook: 63 caracteres se rechazan y 64 se envían", async () => {
    const { backend } = montarFicha([RESPUESTA_PUT]);
    const usuario = userEvent.setup();
    await usuario.type(await screen.findByLabelText(/Token del bot/), "123456:ABCdef");
    await usuario.type(screen.getByLabelText(/Secreto del webhook/), "a".repeat(63));
    await usuario.click(screen.getByRole("button", { name: "Guardar credencial" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/entre 64 y 256/);
    expect(backend.llamadas.some((l) => l.clave === CLAVE_PUT)).toBe(false);

    await usuario.type(screen.getByLabelText(/Secreto del webhook/), "a");
    await usuario.click(screen.getByRole("button", { name: "Guardar credencial" }));
    await screen.findByText(/Credencial guardada/);
    const cuerpo = backend.llamadas.find((l) => l.clave === CLAVE_PUT)?.cuerpo as { secret: string };
    expect((JSON.parse(cuerpo.secret) as { webhook_secret: string }).webhook_secret).toHaveLength(64);
  });

  it("rechaza un token mal formado sin llamar al backend", async () => {
    const { backend } = montarFicha([RESPUESTA_PUT]);
    const usuario = userEvent.setup();
    await usuario.type(await screen.findByLabelText(/Token del bot/), "esto-no-es-un-token");
    await usuario.click(screen.getByRole("button", { name: "Guardar credencial" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/formato/);
    expect(backend.llamadas.some((l) => l.clave === CLAVE_PUT)).toBe(false);
  });

  it("si el backend rechaza, muestra un mensaje propio y no deja nada en pantalla", async () => {
    const { container } = montarFicha([error(422, "datos_invalidos", "El secret no es válido")]);
    const usuario = userEvent.setup();
    await usuario.type(await screen.findByLabelText(/Token del bot/), "123456:valor-secreto-x");
    await usuario.click(screen.getByRole("button", { name: "Guardar credencial" }));

    expect(await screen.findByText("Revisá el token del bot y el secreto del webhook: no tienen el formato esperado.")).toBeInTheDocument();
    expect(screen.getByLabelText(/Token del bot/)).toHaveValue("");
    expect(container.innerHTML).not.toContain("valor-secreto-x");
  });
});

describe("foco de las filas de la lista", () => {
  it("un solo contorno: lo dibuja la fila y el enlace no pone otro", () => {
    const hoja = readFileSync(join(import.meta.dirname, "lista.css"), "utf8");
    expect(hoja).toMatch(/tr:has\(\.negocio-nombre:focus-visible\)\s*\{\s*outline: 3px solid var\(--ui-foco\)/);
    expect(hoja).toMatch(/\.negocio-nombre:focus-visible\s*\{\s*outline: none;/);
    expect(hoja).not.toContain("box-shadow: inset");
  });
});
