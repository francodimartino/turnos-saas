import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import { ProveedorReautenticacion } from "../../auth/Reautenticacion";
import { ProveedorSesion } from "../../auth/SesionContext";
import { instalarBackend, SIN_SESION, type ManejadorFalso } from "../../test/falsoBackend";

const ID = "cccccccc-0000-4000-8000-000000000003";
const NORTE = { id: "aaaaaaaa-0000-4000-8000-000000000001", nombre: "Peluquería Norte", is_owner: false };
const SUR = { id: "aaaaaaaa-0000-4000-8000-000000000002", nombre: "Barbería Sur", is_owner: false };
const PENDIENTES = { cuerpo: { invitaciones: [{ id: ID, nombre: "Estética Centro" }] } };
// Lo que responde `/auth/sesion` a una cuenta sin ningún negocio, igual que sin sesión.

afterEach(() => {
  vi.unstubAllGlobals();
});

function montar(ruta: string, backend: Record<string, ManejadorFalso>) {
  instalarBackend(backend);
  render(
    <MemoryRouter initialEntries={[ruta]}>
      <ProveedorSesion>
        <ProveedorReautenticacion>
          <App />
        </ProveedorReautenticacion>
      </ProveedorSesion>
    </MemoryRouter>,
  );
}

const sesion = (tenant: string) => () => ({
  cuerpo: { user_id: "u-1", tenant_id: tenant, is_owner: false, aal: "aal1", permisos: [] },
});

/** Una cuenta que confirmó sin que se aceptara ninguna invitación: tiene que poder llegar a aceptarlas. */
describe("Invitaciones pendientes sin el enlace del email", () => {
  it("sin ningún negocio, ofrece cada una y lleva a la pantalla de aceptación", async () => {
    const usuario = userEvent.setup();
    montar("/", {
      "GET /auth/sesion": () => SIN_SESION,
      "GET /auth/negocios": () => ({ cuerpo: { negocios: [] } }),
      "GET /auth/invitaciones": () => PENDIENTES,
    });
    await usuario.click(await screen.findByRole("link", { name: "Estética Centro" }));
    expect(await screen.findByRole("button", { name: "Aceptar invitación" })).toBeInTheDocument();
  });

  it("sin sesión ni invitaciones que mostrar, pide ingresar", async () => {
    montar("/", { "GET /auth/sesion": () => SIN_SESION, "GET /auth/invitaciones": () => SIN_SESION });
    expect(await screen.findByRole("button", { name: "Ingresar" })).toBeInTheDocument();
  });

  it("al ingresar sin ningún enlace, una cuenta sin negocios llega a sus invitaciones y no vuelve al ingreso", async () => {
    const usuario = userEvent.setup();
    let ingresada = false;
    montar("/login", {
      "GET /auth/sesion": () => SIN_SESION,
      "GET /auth/invitaciones": () => (ingresada ? PENDIENTES : SIN_SESION),
      "POST /auth/login": () => ((ingresada = true), { cuerpo: { siguiente_paso: "listo", expira_en: 3600 } }),
    });
    await usuario.type(await screen.findByLabelText("Email"), "ana@ejemplo.test");
    await usuario.type(screen.getByLabelText("Contraseña"), "x".repeat(12));
    await usuario.click(screen.getByRole("button", { name: "Ingresar" }));
    expect(await screen.findByRole("link", { name: "Estética Centro" })).toBeInTheDocument();
  });

  it("al elegir negocio también las muestra", async () => {
    montar("/elegir-negocio", {
      "GET /auth/sesion": sesion(""),
      "GET /auth/negocios": () => ({ cuerpo: { negocios: [NORTE, SUR] } }),
      "GET /auth/invitaciones": () => PENDIENTES,
    });
    expect(await screen.findByRole("link", { name: "Estética Centro" })).toBeInTheDocument();
  });

  it("con un solo negocio las encuentra en Mi cuenta", async () => {
    montar("/cuenta", {
      "GET /auth/sesion": sesion(NORTE.id),
      "GET /auth/negocios": () => ({ cuerpo: { negocios: [NORTE] } }),
      "GET /auth/invitaciones": () => PENDIENTES,
    });
    expect(await screen.findByRole("link", { name: "Estética Centro" })).toBeInTheDocument();
  });
});
