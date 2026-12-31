import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import { ProveedorReautenticacion } from "../../auth/Reautenticacion";
import { ProveedorSesion, useSesion } from "../../auth/SesionContext";
import { instalarBackend, SIN_SESION, sesionDe, type RespuestaFalsa } from "../../test/falsoBackend";
import { montarConSesion } from "../../test/montar";
import { PaginaHoy } from "./PaginaHoy";

// Al vencer la sesión o cambiar de persona no queda a la vista, ni llega tarde, nada de lo anterior.

afterEach(() => vi.unstubAllGlobals());

const resumen = (linea1: string, cliente: string | null) => ({
  dia: "2030-03-06",
  ahora: "2030-03-06T09:10:00-03:00",
  zona_horaria: "America/Argentina/Buenos_Aires",
  cerrado: false,
  apertura: null,
  cierre: null,
  titular: { situacion: "parejo", linea1, linea2: "Vas bien.", hora: null, turnos: 1 },
  onda: [],
  hueco: null,
  tareas:
    cliente === null
      ? []
      : [
          {
            tipo: "recuperar",
            cantidad: 1,
            destinatarios: [{ end_customer_id: "c-1", customer_name: cliente, ultima_visita: "2030-01-09", dias_desde_ultima: 56, intervalo_dias: 35, enviado: false, enviado_at: null }],
          },
        ],
});

function retenida() {
  let soltar!: (r: RespuestaFalsa) => void;
  const promesa = new Promise<RespuestaFalsa>((si) => (soltar = si));
  return { manejador: () => promesa, soltar: (r: RespuestaFalsa) => act(async () => soltar(r)) };
}

const BORRADOR = { customer_phone: "+5491155500101", texto: "Hola de la anterior." };

describe("Hoy cuando cambia quién está adentro", () => {
  it("si vence la sesión con la hoja abierta no queda nada, y lo que llega tarde no aparece cuando entra otra persona", async () => {
    const borrador = retenida();
    const hoyDeLaOtra = retenida();
    let pedidosDeHoy = 0;
    const usuario = userEvent.setup();
    instalarBackend({
      "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings", "approve_bookings"] })],
      "GET /auth/negocios": [{ cuerpo: { negocios: [{ id: "t-1", nombre: "Barbería Inventada", is_owner: false }] } }],
      "GET /local/settings": [{ cuerpo: { settings: {}, logo_url: null } }, SIN_SESION, { cuerpo: { settings: {}, logo_url: null } }],
      "GET /hoy": () => (pedidosDeHoy++ === 0 ? { cuerpo: resumen("Titular anterior.", "Clienta Anterior") } : hoyDeLaOtra.manejador()),
      "POST /mensajes/borradores/recuperacion": borrador.manejador,
      "POST /auth/refrescar": [SIN_SESION],
      "POST /auth/login": [{ cuerpo: { siguiente_paso: "listo", expira_en: 3600 } }],
    });
    let perder!: () => Promise<unknown>;
    function Sonda() {
      const { estado } = useSesion();
      // Cualquier pedido del panel que encuentre la sesión vencida.
      perder = () => import("../../api/catalogo").then((m) => m.leerSettings()).catch(() => estado);
      return null;
    }
    render(
      <MemoryRouter>
        <ProveedorSesion>
          <Sonda />
          <ProveedorReautenticacion>
            <App />
          </ProveedorReautenticacion>
        </ProveedorSesion>
      </MemoryRouter>,
    );
    await usuario.click(await screen.findByRole("button", { name: "Escribirle" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("Clienta Anterior");

    await act(async () => void (await perder()));
    expect(await screen.findByRole("heading", { name: "Hola de nuevo." })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(/Anterior/);

    await usuario.type(screen.getByLabelText("Email"), "otra@ejemplo.test");
    await usuario.type(screen.getByLabelText("Contraseña"), "secreta123");
    await usuario.click(screen.getByRole("button", { name: "Ingresar" }));
    expect(await screen.findByRole("region", { name: "Hoy" })).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(/Anterior/);
    await borrador.soltar({ cuerpo: BORRADOR });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(/anterior/i);
    await hoyDeLaOtra.soltar({ cuerpo: resumen("Titular nuevo.", null) });
    expect(await screen.findByRole("heading", { name: "Titular nuevo. Vas bien." })).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(/anterior/i);
  });

  it("si la sesión pasa a ser de otra persona sin salir de la pantalla, se vuelve a pedir y no queda lo anterior", async () => {
    const segunda = retenida();
    const permisos = { permisos: ["view_bookings", "approve_bookings"], is_owner: false, aal: "aal1", tenant_id: "t-1" };
    const usuario = userEvent.setup();
    let pedidosDeHoy = 0;
    function Recargar() {
      const { recargar } = useSesion();
      return <button onClick={() => void recargar()}>Recargar la sesión</button>;
    }
    instalarBackend({
      "GET /auth/sesion": [{ cuerpo: { user_id: "u-1", ...permisos } }, { cuerpo: { user_id: "u-2", ...permisos } }],
      "GET /auth/negocios": [{ cuerpo: { negocios: [{ id: "t-1", nombre: "Barbería Inventada", is_owner: false }] } }],
      "GET /hoy": () => (pedidosDeHoy++ === 0 ? { cuerpo: resumen("Titular anterior.", "Clienta Anterior") } : segunda.manejador()),
    });
    montarConSesion(
      <>
        <Recargar />
        <PaginaHoy />
      </>,
    );
    const pantalla = await screen.findByRole("region", { name: "Hoy" });
    expect(await within(pantalla).findByRole("article")).toBeInTheDocument();
    await usuario.click(screen.getByRole("button", { name: "Recargar la sesión" }));
    await screen.findByText("Cargando…");
    expect(document.body).not.toHaveTextContent(/Anterior|anterior/);
    await segunda.soltar({ cuerpo: resumen("Titular nuevo.", null) });
    expect(await screen.findByRole("heading", { name: "Titular nuevo. Vas bien." })).toBeInTheDocument();
  });
});
