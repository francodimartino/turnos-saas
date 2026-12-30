import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, sesionDe } from "../../test/falsoBackend";
import { montarEn } from "../../test/montar";
import { largoDelMotivo, validarMotivo } from "../../compartido/motivo";

const ID = "aaaaaaaa-0000-0000-0000-000000000001";
const BASE = `/tenants/${ID}/impersonar`;

const TENANT = {
  cuerpo: {
    id: ID,
    name: "Peluquería Ana",
    slug: "peluqueria-ana",
    plan: "pilot",
    status: "active",
    deactivated_at: null,
    paid_until: null,
    created_at: "2026-10-01T00:00:00Z",
    invitacion_pendiente: false,
  },
};

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("validarMotivo", () => {
  it("rechaza vacío y solo espacios", () => {
    expect(validarMotivo("").error).toMatch(/Escribí el motivo/);
    expect(validarMotivo("   \n ").error).toMatch(/Escribí el motivo/);
  });

  it("acepta 500 caracteres y rechaza 501", () => {
    expect(validarMotivo("a".repeat(500))).toEqual({ motivo: "a".repeat(500), error: null });
    expect(validarMotivo("a".repeat(501)).error).toMatch(/hasta 500/);
  });

  it("recorta los espacios de los bordes antes de contar y de devolver", () => {
    expect(validarMotivo(`  ${"a".repeat(500)}  `).motivo).toBe("a".repeat(500));
  });

  it("cuenta puntos de código, no unidades UTF-16", () => {
    expect(largoDelMotivo("😀".repeat(500))).toBe(500);
    expect(validarMotivo("😀".repeat(500)).error).toBeNull();
    expect(validarMotivo("😀".repeat(501)).error).not.toBeNull();
  });
});

describe("motivo antes de impersonar", () => {
  function backend(extra: Parameters<typeof instalarBackend>[0] = {}) {
    return instalarBackend({
      "GET /auth/sesion": [sesionDe({ aal: "aal2" })],
      [`GET /tenants/${ID}`]: [TENANT],
      [`POST ${BASE}/bookings`]: [{ cuerpo: [] }],
      ...extra,
    });
  }

  it("no pide ningún dato hasta que se confirma el motivo, y un motivo vacío no sale", async () => {
    const b = backend();
    const usuario = userEvent.setup();
    montarEn(BASE);
    await screen.findByLabelText("Motivo");
    await usuario.click(screen.getByRole("button", { name: "Ver datos" }));
    expect(b.llamadas.some((l) => l.url.includes("/impersonar/"))).toBe(false);
  });

  it("un motivo de solo espacios muestra el error y no consulta", async () => {
    const b = backend();
    const usuario = userEvent.setup();
    montarEn(BASE);
    await usuario.type(await screen.findByLabelText("Motivo"), "    ");
    await usuario.click(screen.getByRole("button", { name: "Ver datos" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Escribí el motivo");
    expect(b.llamadas.some((l) => l.url.includes("/impersonar/"))).toBe(false);
  });

  it("501 caracteres no sale; 500 sí y viaja en la query", async () => {
    const b = backend();
    const usuario = userEvent.setup();
    montarEn(BASE);
    const campo = await screen.findByLabelText("Motivo");
    await usuario.click(campo);
    await usuario.paste("a".repeat(501));
    await usuario.click(screen.getByRole("button", { name: "Ver datos" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("hasta 500");
    expect(b.llamadas.some((l) => l.url.includes("/impersonar/"))).toBe(false);

    await usuario.clear(campo);
    await usuario.click(campo);
    await usuario.paste("b".repeat(500));
    await usuario.click(screen.getByRole("button", { name: "Ver datos" }));
    await waitFor(() => expect(b.cuantas(`POST ${BASE}/bookings`)).toBe(1));
    const q = new URL(b.llamadas.find((l) => l.clave === `POST ${BASE}/bookings`)!.url, "http://x").searchParams;
    expect(q.get("motivo")).toBe("b".repeat(500));
  });

  it("codifica el motivo en la URL (caracteres especiales)", async () => {
    const b = backend();
    const usuario = userEvent.setup();
    montarEn(BASE);
    await usuario.type(await screen.findByLabelText("Motivo"), "Ticket #12 & más");
    await usuario.click(screen.getByRole("button", { name: "Ver datos" }));
    await waitFor(() => expect(b.cuantas(`POST ${BASE}/bookings`)).toBe(1));
    const llamada = b.llamadas.find((l) => l.clave === `POST ${BASE}/bookings`)!;
    expect(new URL(llamada.url, "http://x").searchParams.get("motivo")).toBe("Ticket #12 & más");
  });

  it("si el backend responde 422 motivo_invalido vuelve a pedir el motivo con el mensaje", async () => {
    const b = backend({
      [`POST ${BASE}/bookings`]: [
        {
          status: 422,
          cuerpo: { detail: { codigo: "motivo_invalido", mensaje: "motivo: es obligatorio y no puede estar vacío" } },
        },
        { cuerpo: [] },
      ],
    });
    const usuario = userEvent.setup();
    montarEn(BASE);
    await usuario.type(await screen.findByLabelText("Motivo"), "Soporte");
    // Todo lo que llega a anunciarse como error, aunque dure un solo render.
    const anunciados: string[] = [];
    const observador = new MutationObserver(() => {
      for (const alerta of document.querySelectorAll('[role="alert"]')) anunciados.push(alerta.textContent ?? "");
    });
    observador.observe(document.body, { childList: true, subtree: true, characterData: true });

    await usuario.click(screen.getByRole("button", { name: "Ver datos" }));
    expect(await screen.findByText(/El motivo no es válido/)).toHaveAttribute("role", "alert");
    observador.disconnect();
    expect(anunciados.filter((t) => !t.startsWith("El motivo no es válido"))).toEqual([]);
    expect(screen.getByLabelText("Motivo")).toHaveValue("Soporte");
    expect(screen.queryByRole("navigation", { name: "Datos del negocio" })).not.toBeInTheDocument();

    await usuario.click(screen.getByRole("button", { name: "Ver datos" }));
    await screen.findByRole("navigation", { name: "Datos del negocio" });
    expect(b.cuantas(`POST ${BASE}/bookings`)).toBe(2);
  });

  it("un error de red al consultar se muestra como error de carga, no como motivo inválido", async () => {
    backend();
    const base = globalThis.fetch;
    vi.stubGlobal("fetch", async (entrada: RequestInfo | URL, init?: RequestInit) => {
      if (String(entrada).includes("/impersonar/")) throw new TypeError("red caída");
      return base(entrada, init);
    });
    const usuario = userEvent.setup();
    montarEn(BASE);
    await usuario.type(await screen.findByLabelText("Motivo"), "Soporte");
    await usuario.click(screen.getByRole("button", { name: "Ver datos" }));
    expect(await screen.findByText("No pudimos cargar esta lista.")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Datos del negocio" })).toBeInTheDocument();
  });

  it("el motivo no se guarda en storage", async () => {
    backend();
    const usuario = userEvent.setup();
    montarEn(BASE);
    await usuario.type(await screen.findByLabelText("Motivo"), "Motivo secreto 123");
    await usuario.click(screen.getByRole("button", { name: "Ver datos" }));
    await screen.findByRole("navigation", { name: "Datos del negocio" });
    expect(JSON.stringify({ ...localStorage })).not.toContain("Motivo secreto");
    expect(JSON.stringify({ ...sessionStorage })).not.toContain("Motivo secreto");
  });

  it("se puede cambiar el motivo y las consultas siguientes usan el nuevo", async () => {
    const b = backend({ [`POST ${BASE}/clientes`]: [{ cuerpo: [] }] });
    const usuario = userEvent.setup();
    montarEn(BASE);
    await usuario.type(await screen.findByLabelText("Motivo"), "Primero");
    await usuario.click(screen.getByRole("button", { name: "Ver datos" }));
    await screen.findByRole("navigation", { name: "Datos del negocio" });
    await usuario.click(screen.getByRole("button", { name: "Cambiar el motivo" }));
    const campo = screen.getByLabelText("Motivo");
    await usuario.clear(campo);
    await usuario.type(campo, "Segundo");
    await usuario.click(screen.getByRole("button", { name: "Ver datos" }));
    await usuario.click(await screen.findByRole("button", { name: "Clientes" }));
    await waitFor(() => expect(b.cuantas(`POST ${BASE}/clientes`)).toBe(1));
    const llamada = b.llamadas.find((l) => l.clave === `POST ${BASE}/clientes`)!;
    expect(new URL(llamada.url, "http://x").searchParams.get("motivo")).toBe("Segundo");
  });
});
