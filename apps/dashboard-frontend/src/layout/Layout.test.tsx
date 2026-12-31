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
  { ruta: "/", etiqueta: "Hoy", enBarra: true },
  { ruta: "/turnos", etiqueta: "Agenda", permiso: "view_bookings", enBarra: true },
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

const PESTANAS = ["Hoy", "Agenda", "Clientes"];
const EN_MAS = [
  "Servicios",
  "Packs",
  "Profesionales",
  "Disponibilidad",
  "Equipo",
  "Datos del local",
  "Apariencia",
  "Avisos",
  "Cancelar por email",
  "Mi cuenta",
];

function montarReal(ruta = "/") {
  return render(
    <MemoryRouter initialEntries={[ruta]}>
      <ProveedorSesion>
        <Routes>
          <Route element={<Layout />}>
            <Route path="*" element={<p>contenido</p>} />
          </Route>
        </Routes>
      </ProveedorSesion>
    </MemoryRouter>,
  );
}

const pestanas = () => within(screen.getByRole("navigation")).getAllByRole("link").map((l) => l.textContent);

async function abrirMas(usuario: ReturnType<typeof userEvent.setup>) {
  await usuario.click(await screen.findByRole("button", { name: "Más" }));
  return screen.getByRole("dialog", { name: "Más" });
}

describe("Layout", () => {
  it("oculta las secciones para las que el usuario no tiene permiso", async () => {
    instalarBackend({ "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings"] })] });
    const usuario = userEvent.setup();
    montar();
    expect(await screen.findByRole("link", { name: "Agenda" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Hoy" })).toBeInTheDocument();
    const mas = await abrirMas(usuario);
    expect(within(mas).queryByRole("link", { name: "Horarios" })).not.toBeInTheDocument();
    expect(within(mas).queryByRole("link", { name: "Equipo" })).not.toBeInTheDocument();
  });

  it("un usuario sin permisos asignados solo ve las secciones abiertas", async () => {
    instalarBackend({ "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1" })] });
    montarReal();
    await screen.findByRole("navigation");
    expect(pestanas()).toEqual(["Hoy"]);
    const mas = await abrirMas(userEvent.setup());
    expect(within(mas).getAllByRole("link").map((l) => l.textContent)).toEqual([
      "Servicios",
      "Profesionales",
      "Disponibilidad",
      "Datos del local",
      "Mi cuenta",
    ]);
  });

  it("el owner ve las tres pestañas y el resto en Más, sin perder ni repetir ninguna", async () => {
    instalarBackend({ "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2" })] });
    montarReal();
    await screen.findByRole("navigation");
    expect(pestanas()).toEqual(PESTANAS);
    expect(screen.getByRole("banner")).toContainElement(screen.getByRole("link", { name: "Agendemos" }));
    const mas = await abrirMas(userEvent.setup());
    expect(within(mas).getAllByRole("link").map((l) => l.textContent)).toEqual(EN_MAS);
    expect(PESTANAS.length + EN_MAS.length).toBe(REALES.length);
  });

  it.each([
    ["/", "Hoy"],
    ["/turnos", "Agenda"],
    ["/clientes", "Clientes"],
  ])("en %s está marcada la pestaña %s", async (ruta, etiqueta) => {
    instalarBackend({ "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2" })] });
    montarReal(ruta);
    const actual = await screen.findByRole("link", { name: etiqueta });
    expect(actual).toHaveAttribute("aria-current", "page");
    expect(actual).toHaveAttribute("href", ruta);
    expect(screen.getByRole("button", { name: "Más" })).toHaveAttribute("data-activa", "false");
  });

  it('en una sección de "Más" queda marcado el botón', async () => {
    instalarBackend({ "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2" })] });
    montarReal("/servicios");
    expect(await screen.findByRole("button", { name: "Más" })).toHaveAttribute("data-activa", "true");
  });

  it("cerrar sesión llama al backend y deja de mostrar el marco", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2" })],
      "POST /auth/logout": [{ status: 204 }],
    });
    const usuario = userEvent.setup();
    montar();
    await abrirMas(usuario);
    await usuario.click(screen.getByRole("button", { name: "Cerrar sesión" }));
    await waitFor(() => expect(screen.queryByRole("navigation")).not.toBeInTheDocument());
    expect(backend.cuantas("POST /auth/logout")).toBe(1);
  });
});

describe("Más", () => {
  const OWNER = () => sesionDe({ is_owner: true, aal: "aal2" });

  async function abrir() {
    instalarBackend({ "GET /auth/sesion": [OWNER()] });
    const usuario = userEvent.setup();
    montarReal();
    const hoja = await abrirMas(usuario);
    return { usuario, hoja, boton: screen.getByRole("button", { name: "Más" }) };
  }

  it("al abrir enfoca la primera sección y atrapa el foco en las dos direcciones", async () => {
    const { usuario, hoja, boton } = await abrir();
    expect(boton).toHaveAttribute("aria-expanded", "true");
    expect(hoja).toHaveAttribute("aria-modal", "true");
    const primero = within(hoja).getByRole("link", { name: "Servicios" });
    const ultimo = within(hoja).getByRole("button", { name: "Cerrar" });
    expect(primero).toHaveFocus();
    await usuario.tab({ shift: true });
    expect(ultimo).toHaveFocus();
    await usuario.tab();
    expect(primero).toHaveFocus();
    for (let i = 0; i < EN_MAS.length + 3; i++) {
      await usuario.tab();
      expect(hoja).toContainElement(document.activeElement as HTMLElement);
    }
  });

  it('tiene un título para lectores de pantalla y un botón "Cerrar" que devuelve el foco', async () => {
    const { usuario, hoja, boton } = await abrir();
    expect(within(hoja).getByRole("heading", { name: "Más" })).toHaveClass("ui-solo-lectores");
    await usuario.click(within(hoja).getByRole("button", { name: "Cerrar" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(boton).toHaveFocus();
  });

  it("se cierra con Escape y devuelve el foco al botón", async () => {
    const { usuario, boton } = await abrir();
    await usuario.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(boton).toHaveAttribute("aria-expanded", "false");
    expect(boton).toHaveFocus();
  });

  it("se cierra al tocar afuera", async () => {
    const { usuario, boton } = await abrir();
    await usuario.click(document.querySelector(".marco-velo")!);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(boton).toHaveFocus();
  });

  it("al elegir una sección navega y se cierra", async () => {
    const { usuario } = await abrir();
    await usuario.click(screen.getByRole("link", { name: "Equipo" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Más" })).toHaveAttribute("data-activa", "true");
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

  const NEGOCIOS = { cuerpo: { negocios: [{ id: "t-1", nombre: "Barbería del Centro", is_owner: true }] } };

  it("con un solo negocio el encabezado muestra logo y nombre, sin desplegable ni dirección, y sin su color", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER()], "GET /auth/negocios": [NEGOCIOS], "GET /local/settings": [SETTINGS] });
    const { container } = montar();
    expect(await screen.findByRole("img", { name: "Logo del negocio" })).toHaveAttribute("src", SETTINGS.cuerpo.logo_url);
    const encabezado = screen.getByRole("banner");
    expect(encabezado).toHaveTextContent("Barbería del Centro");
    expect(encabezado).not.toHaveTextContent("Av. Siempre Viva 742");
    expect(encabezado).not.toHaveTextContent("▾");
    expect(screen.queryByRole("button", { name: /Cambiar de negocio/ })).not.toBeInTheDocument();
    expect(container.querySelector(".marco")).not.toHaveAttribute("style");
  });

  it("si no se puede leer la lista de negocios ni sus datos, el panel sigue con el encabezado genérico", async () => {
    instalarBackend({ "GET /auth/sesion": [OWNER()], "GET /local/settings": [{ status: 500 }] });
    montar();
    expect(await screen.findByRole("banner")).toHaveTextContent("Panel del negocio");
    expect(screen.queryByRole("img", { name: "Logo del negocio" })).not.toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveTextContent("contenido");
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
    expect(seccionesVisibles(SECCIONES, sesion).map((s) => s.etiqueta)).toEqual(["Hoy", "Horarios"]);
  });
});

