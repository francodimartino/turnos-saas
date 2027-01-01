import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import { ProveedorReautenticacion } from "../../auth/Reautenticacion";
import { ProveedorSesion } from "../../auth/SesionContext";
import { instalarBackend, SIN_SESION, type ManejadorFalso, type RespuestaFalsa } from "../../test/falsoBackend";

const ID = "cccccccc-0000-4000-8000-000000000003";
const NORTE = { id: "aaaaaaaa-0000-4000-8000-000000000001", nombre: "Peluquería Norte", is_owner: false };
const SUR = { id: "aaaaaaaa-0000-4000-8000-000000000002", nombre: "Barbería Sur", is_owner: false };
const PENDIENTES = () => ({ cuerpo: { invitaciones: [{ id: ID, nombre: "Estética Centro" }] } });
// A una cuenta sin ningún negocio `/auth/sesion` le responde igual que sin sesión: la distingue que sí puede renovar
// sus cookies y decir quién es.
const CON_CUENTA = {
  "POST /auth/refrescar": () => ({ cuerpo: { expira_en: 3600 } }),
  "GET /auth/cuenta": () => ({ cuerpo: { user_id: "u-1" } }),
};

afterEach(() => {
  vi.unstubAllGlobals();
});

function montar(ruta: string, backend: Record<string, ManejadorFalso | RespuestaFalsa[]>) {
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
      ...CON_CUENTA,
      "GET /auth/sesion": () => SIN_SESION,
      "GET /auth/negocios": () => ({ cuerpo: { negocios: [] } }),
      "GET /auth/invitaciones": PENDIENTES,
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
      "GET /auth/invitaciones": () => (ingresada ? PENDIENTES() : SIN_SESION),
      "POST /auth/refrescar": () => (ingresada ? CON_CUENTA["POST /auth/refrescar"]() : SIN_SESION),
      "GET /auth/cuenta": () => (ingresada ? CON_CUENTA["GET /auth/cuenta"]() : SIN_SESION),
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
      "GET /auth/invitaciones": PENDIENTES,
    });
    expect(await screen.findByRole("link", { name: "Estética Centro" })).toBeInTheDocument();
  });

  it("con un solo negocio las encuentra en Mi cuenta", async () => {
    montar("/cuenta", {
      "GET /auth/sesion": sesion(NORTE.id),
      "GET /auth/negocios": () => ({ cuerpo: { negocios: [NORTE] } }),
      "GET /auth/invitaciones": PENDIENTES,
    });
    expect(await screen.findByRole("link", { name: "Estética Centro" })).toBeInTheDocument();
  });
});

const SIN_NEGOCIOS = {
  "GET /auth/sesion": sesion(NORTE.id),
  "GET /auth/negocios": () => ({ cuerpo: { negocios: [] } }),
};
const NO_CARGA: [string, ManejadorFalso, string][] = [
  [
    "429",
    () => ({ status: 429, cuerpo: { detail: { codigo: "demasiados_pedidos", mensaje: "Demasiados pedidos." } } }),
    "Demasiados pedidos.",
  ],
  ["502", () => ({ status: 502 }), "No se pudo completar la operación"],
  ["sin red", () => Promise.reject(new TypeError("Failed to fetch")), "No se pudo conectar con el servidor"],
];

/** Un error al pedir la lista no es una lista vacía: se dice y se puede reintentar. */
describe("No se pudieron pedir las invitaciones", () => {
  it.each(NO_CARGA)("%s: avisa, no manda a pedir otra invitación y reintenta", async (_, falla, mensaje) => {
    const usuario = userEvent.setup();
    let fallando = true;
    montar("/", {
      ...SIN_NEGOCIOS,
      "GET /auth/invitaciones": (cuerpo, url) => (fallando ? falla(cuerpo, url) : PENDIENTES()),
    });
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(screen.queryByText(/pedí que te inviten de nuevo/)).not.toBeInTheDocument();

    fallando = false;
    await usuario.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("link", { name: "Estética Centro" })).toBeInTheDocument();
  });

  it("401 con el token vencido: renueva la sesión y las muestra", async () => {
    montar("/", {
      ...SIN_NEGOCIOS,
      "GET /auth/invitaciones": [SIN_SESION, PENDIENTES()],
      "POST /auth/refrescar": [{ cuerpo: { expira_en: 3600 } }],
    });
    expect(await screen.findByRole("link", { name: "Estética Centro" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("401 sin poder renovarla: lleva al ingreso, no dice que no tiene negocios", async () => {
    montar("/", { ...SIN_NEGOCIOS, "GET /auth/invitaciones": [SIN_SESION], "POST /auth/refrescar": [SIN_SESION] });
    expect(await screen.findByRole("button", { name: "Ingresar" })).toBeInTheDocument();
    expect(screen.queryByText(/pedí que te inviten de nuevo/)).not.toBeInTheDocument();
  });

  it.each(NO_CARGA)("al ingresar sin negocio, %s no la devuelve al ingreso como si nada", async (_, falla) => {
    const usuario = userEvent.setup();
    let ingresada = false;
    montar("/login", {
      "GET /auth/sesion": () => SIN_SESION,
      "POST /auth/refrescar": () => (ingresada ? { cuerpo: { expira_en: 3600 } } : SIN_SESION),
      "GET /auth/invitaciones": (cuerpo, url) => (ingresada ? falla(cuerpo, url) : SIN_SESION),
      "POST /auth/login": () => ((ingresada = true), { cuerpo: { siguiente_paso: "listo", expira_en: 3600 } }),
    });
    await usuario.type(await screen.findByLabelText("Email"), "ana@ejemplo.test");
    await usuario.type(screen.getByLabelText("Contraseña"), "x".repeat(12));
    await usuario.click(screen.getByRole("button", { name: "Ingresar" }));
    // Cada caso tiene su pantalla (límite, sin conexión o "Sin acceso" con el aviso), todas con reintento.
    expect(await screen.findByRole("button", { name: /Reintentar/ })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Ingresar" })).not.toBeInTheDocument(), {
      timeout: 3000,
    });
    expect(screen.queryByText(/pedí que te inviten de nuevo/)).not.toBeInTheDocument();
  });
});

const PRIMERA = { id: ID, nombre: NORTE.nombre };
const SEGUNDA = { id: "cccccccc-0000-4000-8000-000000000004", nombre: SUR.nombre };

/** El camino entero de quien no tiene el enlace del email: ingresa, elige, acepta y entra al panel. */
describe("Aceptar una invitación desde el ingreso, sin ningún enlace", () => {
  it.each([
    ["una invitación", [PRIMERA], false],
    ["dos, y la segunda sigue pendiente", [PRIMERA, SEGUNDA], false],
    ["la respuesta de aceptar perdida: mira cómo quedó y no acepta de nuevo", [PRIMERA, SEGUNDA], true],
  ])("con %s", async (_, invitaciones, seCorta) => {
    const usuario = userEvent.setup();
    let ingresada = false;
    let aceptada = false;
    let renovada = false;
    const orden: string[] = [];
    const quedan = () => (aceptada ? invitaciones.slice(1) : invitaciones);
    const backend = instalarBackend({
      "GET /auth/sesion": () => (renovada ? sesion(NORTE.id)() : SIN_SESION),
      "GET /auth/negocios": () => ({ cuerpo: { negocios: aceptada ? [NORTE] : [] } }),
      "GET /auth/invitaciones": () => (ingresada ? { cuerpo: { invitaciones: quedan() } } : SIN_SESION),
      "POST /auth/login": () => ((ingresada = true), { cuerpo: { siguiente_paso: "listo", expira_en: 3600 } }),
      [`POST /auth/invitaciones/${ID}/aceptar`]: () => {
        aceptada = true;
        orden.push("aceptar");
        return seCorta ? { status: 502 } : { cuerpo: { tenant_id: NORTE.id } };
      },
      "POST /auth/refrescar": () => {
        if (!ingresada) return SIN_SESION;
        if (aceptada && !renovada) {
          renovada = true;
          orden.push("refrescar");
        }
        return { cuerpo: { expira_en: 3600 } };
      },
      [`POST /auth/negocios/${NORTE.id}/entrar`]: () => {
        orden.push("entrar");
        return { cuerpo: { tenant_id: NORTE.id, is_owner: false, permisos: [] } };
      },
    });
    render(
      <MemoryRouter initialEntries={["/login"]}>
        <ProveedorSesion>
          <ProveedorReautenticacion>
            <App />
          </ProveedorReautenticacion>
        </ProveedorSesion>
      </MemoryRouter>,
    );

    await usuario.type(await screen.findByLabelText("Email"), "ana@ejemplo.test");
    await usuario.type(screen.getByLabelText("Contraseña"), "x".repeat(12));
    await usuario.click(screen.getByRole("button", { name: "Ingresar" }));
    await usuario.click(await screen.findByRole("link", { name: NORTE.nombre }));
    const aceptar = await screen.findByRole("button", { name: "Aceptar invitación" });
    await waitFor(() => expect(aceptar).toBeEnabled());
    await usuario.click(aceptar);
    if (seCorta) await usuario.click(await screen.findByRole("button", { name: "Ver cómo quedó" }));

    expect(await screen.findByRole("region", { name: "Hoy" })).toBeInTheDocument();
    expect(orden).toEqual(["aceptar", "refrescar", "entrar"]);
    const login = backend.llamadas.find((l) => l.clave === "POST /auth/login");
    expect(login?.cuerpo).not.toHaveProperty("tenant_user_id");

    await usuario.click(screen.getByRole("button", { name: "Más" }));
    await usuario.click(await screen.findByRole("link", { name: "Mi cuenta" }));
    expect(await screen.findByRole("heading", { name: /Mi cuenta/ })).toBeInTheDocument();
    if (invitaciones.length === 1) {
      expect(screen.queryByRole("heading", { name: "Invitaciones pendientes" })).not.toBeInTheDocument();
    } else {
      expect(await screen.findByRole("link", { name: SEGUNDA.nombre })).toHaveAttribute(
        "href",
        `/invitaciones/${SEGUNDA.id}`,
      );
    }
  });
});
