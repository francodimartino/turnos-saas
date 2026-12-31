import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ProveedorReautenticacion } from "../auth/Reautenticacion";
import { ProveedorSesion, useSesion } from "../auth/SesionContext";
import { instalarBackend } from "../test/falsoBackend";

// Si la sesión pasa a ser de otra persona sin salir de la pantalla, no queda a la vista nada de la anterior.

afterEach(() => vi.unstubAllGlobals());

const permisos = { permisos: ["view_bookings", "approve_bookings"], is_owner: false, aal: "aal1", tenant_id: "t-1" };

function Recargar() {
  const { recargar } = useSesion();
  return <button onClick={() => void recargar()}>Recargar la sesión</button>;
}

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
            lecturas++ === 0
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
    await usuario.click(await screen.findByRole("button", { name: "Lista de espera" }));
    expect(await screen.findByText("Clienta Anterior")).toBeInTheDocument();
    // La hoja tapa la pantalla: se recarga la sesión como lo haría un pedido en segundo plano.
    screen.getByText("Recargar la sesión").click();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(document.body).not.toHaveTextContent("Clienta Anterior");
  });
});
