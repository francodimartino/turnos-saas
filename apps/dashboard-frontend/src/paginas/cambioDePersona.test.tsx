import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useEffect } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ProveedorReautenticacion } from "../auth/Reautenticacion";
import { ProveedorSesion, useSesion } from "../auth/SesionContext";
import { instalarBackend, SIN_SESION } from "../test/falsoBackend";
import { conAncho } from "../test/medios";

// Si la sesión pasa a ser de otra persona sin salir de la pantalla, no queda a la vista nada de la anterior.

afterEach(() => vi.unstubAllGlobals());

const permisos = { permisos: ["view_bookings", "approve_bookings"], is_owner: false, aal: "aal1", tenant_id: "t-1" };

function Recargar() {
  const { recargar } = useSesion();
  return <button onClick={() => void recargar()}>Recargar la sesión</button>;
}

/** La ficha abierta en Clientes, con las notas a medio escribir y el foco todavía en el campo. */
async function escribirNotas() {
  conAncho(1366);
  const fila = { id: "c-1", name: "Clienta Inventada", phone: "+5491155500101", email: null, canales: [], sin_cliente_identificable: false };
  const ficha = { cuerpo: { ...fila, visitas: 0, intervalo_dias: null, extra_data: {}, notas: "Lo guardado" } };
  const b = instalarBackend({
    "GET /auth/sesion": [
      { cuerpo: { user_id: "u-1", ...permisos, permisos: ["view_bookings", "manage_customers"] } },
      { cuerpo: { user_id: "u-2", ...permisos, permisos: ["view_bookings", "manage_customers"] } },
    ],
    "GET /auth/negocios": [{ cuerpo: { negocios: [{ id: "t-1", nombre: "Barbería Inventada", is_owner: false }] } }],
    "GET /local/settings": [{ cuerpo: { settings: {}, logo_url: null } }],
    "GET /clientes": [{ cuerpo: { clientes: [fila], limite: 50, offset: 0 } }],
    "GET /clientes/c-1": [ficha],
    "PATCH /clientes/c-1": [{ cuerpo: {} }],
    "GET /packs": [{ cuerpo: { packs: [] } }],
    "GET /servicios": [{ cuerpo: [] }],
    "GET /profesionales": [SIN_SESION],
    "POST /auth/refrescar": [SIN_SESION],
  });
  // Se recarga la sesión sin tocar nada: así el campo no pierde el foco y lo escrito sigue sin guardar.
  let recargar!: () => Promise<unknown>;
  function Sonda() {
    const sesion = useSesion();
    useEffect(() => {
      recargar = sesion.recargar;
    });
    return null;
  }
  const usuario = userEvent.setup();
  render(
    <MemoryRouter initialEntries={["/clientes"]}>
      <ProveedorSesion>
        <Sonda />
        <ProveedorReautenticacion>
          <App />
        </ProveedorReautenticacion>
      </ProveedorSesion>
    </MemoryRouter>,
  );
  await usuario.click(await screen.findByRole("button", { name: /Clienta Inventada/ }));
  await usuario.type(await screen.findByRole("textbox", { name: "Notas internas" }), " y lo que escribí");
  return { b, usuario, recargar: () => recargar() };
}

describe("notas a medio escribir cuando cambia quién está adentro", () => {
  it("con otra persona del mismo negocio se descartan sin mandar nada", async () => {
    const { b, recargar } = await escribirNotas();
    await act(async () => void (await recargar()));
    // La ficha se rehace para la otra persona, con lo guardado: lo escrito por la anterior no queda.
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Notas internas" })).toHaveValue("Lo guardado"));
    // La segunda lectura es la de la ficha nueva; no hay una tercera para guardar.
    expect(b.cuantas("GET /clientes/c-1")).toBe(2);
    expect(b.cuantas("PATCH /clientes/c-1")).toBe(0);
  });

  it("con la sesión vencida se descartan sin mandar nada", async () => {
    const { b } = await escribirNotas();
    // Cualquier pedido del panel que encuentre la sesión vencida.
    await act(async () => void (await import("../api/catalogo").then((m) => m.listarProfesionales()).catch(() => undefined)));
    expect(await screen.findByRole("heading", { name: "Hola de nuevo." })).toBeInTheDocument();
    expect(b.cuantas("GET /clientes/c-1")).toBe(1);
    expect(b.cuantas("PATCH /clientes/c-1")).toBe(0);
  });

  it("con la misma persona, salir de la ficha sigue guardando", async () => {
    const { b, usuario } = await escribirNotas();
    await usuario.click(screen.getByRole("button", { name: "‹ Clientes" }));
    await waitFor(() => expect(b.cuantas("PATCH /clientes/c-1")).toBe(1));
  });
});

describe("otra persona en la misma pantalla", () => {
  it("la lista de espera abierta en la Agenda se va con la anterior", async () => {
    let lecturas = 0;
    instalarBackend({
      "GET /auth/sesion": [{ cuerpo: { user_id: "u-1", ...permisos } }, { cuerpo: { user_id: "u-2", ...permisos } }],
      "GET /auth/negocios": [{ cuerpo: { negocios: [{ id: "t-1", nombre: "Barbería Inventada", is_owner: false }] } }],
      "GET /local/settings": [{ cuerpo: { settings: {}, logo_url: null } }],
      "GET /profesionales": [{ cuerpo: [] }],
      "GET /servicios": [{ cuerpo: [] }],
      "GET /clientes": [{ cuerpo: { clientes: [] } }],
      "GET /turnos": [{ cuerpo: { turnos: [], limite: 200, offset: 0 } }],
      "GET /reglas-disponibilidad": [{ cuerpo: [] }],
      "GET /bloqueos-disponibilidad": [{ cuerpo: [] }],
      "GET /packs": [{ cuerpo: { packs: [] } }],
      "GET /lista-espera": () => ({
        cuerpo: {
          pedidos:
            // La primera es la del número del botón y la segunda, la de la hoja.
            lecturas++ < 2
              ? [{ id: "w-1", customer_name: "Clienta Anterior", service_name: "Corte", dia: "2099-10-08", franja: "tarde" }]
              : [],
        },
      }),
    });
    const usuario = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/turnos"]}>
        <ProveedorSesion>
          <Recargar />
          <ProveedorReautenticacion>
            <App />
          </ProveedorReautenticacion>
        </ProveedorSesion>
      </MemoryRouter>,
    );
    await usuario.click(await screen.findByRole("button", { name: /^Lista de espera/ }));
    expect(await screen.findByText("Clienta Anterior")).toBeInTheDocument();
    // La hoja tapa la pantalla: se recarga la sesión como lo haría un pedido en segundo plano.
    screen.getByText("Recargar la sesión").click();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(document.body).not.toHaveTextContent("Clienta Anterior");
  });
});
