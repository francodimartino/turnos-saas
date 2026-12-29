import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProveedorSesion } from "../auth/SesionContext";
import { instalarBackend, sesionDe } from "../test/falsoBackend";
import { Layout } from "./Layout";
import { seccionesVisibles, type Seccion } from "./permisos";
import { SECCIONES as REALES } from "./secciones";

afterEach(() => {
  vi.unstubAllGlobals();
});

const SECCIONES: Seccion[] = [
  { ruta: "/", etiqueta: "Inicio" },
  { ruta: "/turnos", etiqueta: "Turnos", permiso: "view_bookings" },
  { ruta: "/horarios", etiqueta: "Horarios", permiso: "manage_schedule" },
  { ruta: "/equipo", etiqueta: "Equipo", permiso: "manage_staff" },
];

function montar() {
  return render(
    <MemoryRouter>
      <ProveedorSesion>
        <Routes>
          <Route element={<Layout secciones={SECCIONES} />}>
            <Route index element={<p>contenido</p>} />
          </Route>
        </Routes>
      </ProveedorSesion>
    </MemoryRouter>,
  );
}

describe("Layout", () => {
  it("oculta las secciones para las que el usuario no tiene permiso", async () => {
    instalarBackend({ "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings"] })] });
    montar();
    expect(await screen.findByRole("link", { name: "Turnos" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Inicio" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Horarios" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Equipo" })).not.toBeInTheDocument();
  });

  it("un usuario sin permisos asignados solo ve las secciones abiertas", async () => {
    instalarBackend({ "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1" })] });
    montar();
    expect(await screen.findByRole("link", { name: "Inicio" })).toBeInTheDocument();
    expect(screen.getAllByRole("link")).toHaveLength(1);
  });

  it("el owner ve todas las secciones", async () => {
    instalarBackend({ "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2" })] });
    montar();
    expect(await screen.findByRole("link", { name: "Equipo" })).toBeInTheDocument();
    expect(screen.getAllByRole("link")).toHaveLength(SECCIONES.length);
  });

  it("cerrar sesión llama al backend y deja de mostrar el marco", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2" })],
      "POST /auth/logout": [{ status: 204 }],
    });
    const usuario = userEvent.setup();
    montar();
    await usuario.click(await screen.findByRole("button", { name: "Cerrar sesión" }));
    await waitFor(() => expect(screen.queryByRole("navigation")).not.toBeInTheDocument());
    expect(backend.cuantas("POST /auth/logout")).toBe(1);
  });
});

describe("marco del panel", () => {
  const OWNER = () => sesionDe({ is_owner: true, aal: "aal2" });
  const SETTINGS = {
    cuerpo: {
      settings: { color_principal: "#7c3aed", local_direccion: "Av. Siempre Viva 742" },
      logo_url: "https://ejemplo.test/logo.png",
    },
  };

  it("el encabezado muestra el logo y la dirección del negocio, y el panel toma su color", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER()], "GET /local/settings": [SETTINGS] });
    const { container } = montar();
    expect(await screen.findByRole("img", { name: "Logo del negocio" })).toHaveAttribute("src", SETTINGS.cuerpo.logo_url);
    expect(screen.getByRole("banner")).toHaveTextContent("Av. Siempre Viva 742");
    expect(container.querySelector<HTMLElement>(".marco")?.style.getPropertyValue("--ui-marca")).toBe("#7C3AED");
  });

  it("si no se pueden leer los datos del negocio, el panel sigue con el encabezado genérico", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER()], "GET /local/settings": [{ status: 500 }] });
    montar();
    expect(await screen.findByRole("banner")).toHaveTextContent("Panel del negocio");
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveTextContent("contenido");
  });

  it('"Más" despliega el resto de las secciones y se cierra con Escape o al elegir una', async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER()] });
    const usuario = userEvent.setup();
    montar();
    const mas = await screen.findByRole("button", { name: "Más" });
    expect(mas).toHaveAttribute("aria-expanded", "false");
    await usuario.click(mas);
    expect(mas).toHaveAttribute("aria-expanded", "true");
    await usuario.keyboard("{Escape}");
    expect(mas).toHaveAttribute("aria-expanded", "false");
    expect(mas).toHaveFocus();
    await usuario.click(mas);
    await usuario.click(screen.getByRole("link", { name: "Equipo" }));
    expect(mas).toHaveAttribute("aria-expanded", "false");
  });

  it("agrupa las secciones reales sin perder ni repetir ninguna", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER()] });
    render(
      <MemoryRouter>
        <ProveedorSesion>
          <Layout />
        </ProveedorSesion>
      </MemoryRouter>,
    );
    const local = await screen.findByRole("list", { name: "Local" });
    expect(within(local).getAllByRole("link").map((l) => l.textContent)).toEqual([
      "Datos del local",
      "Apariencia",
      "Avisos",
      "Equipo",
    ]);
    expect(screen.getAllByRole("link")).toHaveLength(REALES.length);
  });

  it('"Saltar al contenido" lleva el foco al contenido', async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER()] });
    const usuario = userEvent.setup();
    montar();
    await usuario.click(await screen.findByRole("button", { name: "Saltar al contenido" }));
    expect(screen.getByRole("main")).toHaveFocus();
  });
});

describe("seccionesVisibles", () => {
  it("filtra por permission_key", () => {
    const sesion = { userId: "u", tenantId: "t", isOwner: false, aal: "aal1" as const, factorMfaId: null, permisos: ["manage_schedule"] };
    expect(seccionesVisibles(SECCIONES, sesion).map((s) => s.etiqueta)).toEqual(["Inicio", "Horarios"]);
  });
});

