import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, sesionDe } from "../test/falsoBackend";
import { montarEn } from "../test/montar";

afterEach(() => {
  vi.unstubAllGlobals();
});

const ID = "aaaaaaaa-0000-0000-0000-000000000001";
const SESION = { "GET /auth/sesion": [sesionDe({ aal: "aal2" })] };

function negocio(id: string, name: string, slug: string) {
  return { id, name, slug, plan: "pilot", status: "active", invitacion_pendiente: false, created_at: "2026-10-05T14:30:00Z" };
}

describe("barra de administración", () => {
  it.each(["/tenants", `/tenants/${ID}`, `/tenants/${ID}/auditoria`, `/tenants/${ID}/impersonar`])(
    "en %s marca Negocios, con las tres secciones y el cierre de sesión",
    async (ruta) => {
      instalarBackend(SESION);
      montarEn(ruta);
      const nav = await screen.findByRole("navigation", { name: "Secciones" });
      expect(within(nav).getAllByRole("link").map((e) => e.textContent)).toEqual(["Negocios", "Avisos con fallas", "Configuración"]);
      expect(within(nav).getByRole("link", { name: "Negocios" })).toHaveAttribute("aria-current", "page");
      expect(screen.getByRole("button", { name: "Cerrar sesión" })).toBeInTheDocument();
      expect(screen.getByRole("link", { name: /Agendemos\s*ADMIN/ })).toHaveAttribute("href", "/");
    },
  );

  it("una dirección que no existe lo dice y ofrece ir al inicio", async () => {
    instalarBackend(SESION);
    montarEn("/no-existe");
    expect(await screen.findByRole("heading", { name: "Acá no hay nada." })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ir al inicio" })).toHaveAttribute("href", "/");
  });
});

describe("buscador de negocios", () => {
  it("filtra por nombre o dirección web, sin distinguir mayúsculas ni tildes", async () => {
    instalarBackend({
      ...SESION,
      "GET /tenants": [{ cuerpo: [negocio("a", "Peluquería Ana", "ana"), negocio("b", "Gym Sur", "gimnasio-sur")] }],
    });
    const usuario = userEvent.setup();
    montarEn("/tenants");
    const buscador = await screen.findByRole("searchbox", { name: "Buscar por nombre o dirección web" });
    await screen.findByRole("link", { name: "Gym Sur" });

    await usuario.type(buscador, "PELUQUERIA");
    expect(screen.getByRole("link", { name: "Peluquería Ana" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Gym Sur" })).not.toBeInTheDocument();

    await usuario.clear(buscador);
    await usuario.type(buscador, "gimnasio");
    expect(screen.getByRole("link", { name: "Gym Sur" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Peluquería Ana" })).not.toBeInTheDocument();

    await usuario.type(buscador, "xyz");
    expect(screen.getByText("No encontramos a «gimnasioxyz».")).toBeInTheDocument();
  });
});
