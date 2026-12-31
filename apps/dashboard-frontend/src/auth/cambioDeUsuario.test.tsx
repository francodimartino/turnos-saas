/**
 * En una computadora compartida, nada de quien estaba antes pasa a quien ingresa después: ni lo guardado, ni los
 * pedidos que quedaron en el aire.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cerrarSesion, login } from "../api/auth";
import { registrarAlPerderNegocio, registrarAlPerderSesion, solicitar } from "../api/cliente";
import { crearConClave } from "../api/idempotencia";
import { fijarNegocio, negocioActivo } from "../api/negocioActivo";
import { instalarBackend, retenida, sesionDe, SIN_SESION } from "../test/falsoBackend";
import { invitacionPendiente, recordarInvitacion } from "./invitacionPendiente";
import { ProveedorSesion, useSesion } from "./SesionContext";

const ID = "cccccccc-0000-4000-8000-000000000003";
const LOGIN_OK = { cuerpo: { siguiente_paso: "listo", expira_en: 3600 } };
const NEGOCIO = { id: "t-1", nombre: "Peluquería", is_owner: false };
const BASE = {
  "POST /auth/login": [LOGIN_OK],
  "POST /auth/logout": [{ status: 204 }],
  "GET /auth/negocios": [{ cuerpo: { negocios: [NEGOCIO] } }],
  "POST /auth/refrescar": [SIN_SESION],
  "GET /vencida": [SIN_SESION],
};

afterEach(() => vi.unstubAllGlobals());

function Sonda() {
  const { estado, recargar, salir } = useSesion();
  return (
    <div>
      <p data-testid="estado">{estado.estado}</p>
      <button onClick={() => void recargar()}>recargar</button>
      <button onClick={() => void salir()}>salir</button>
    </div>
  );
}

async function montar(estado: string) {
  const vista = render(
    <ProveedorSesion>
      <Sonda />
    </ProveedorSesion>,
  );
  await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent(estado));
  return vista;
}

async function vencer() {
  await act(async () => {
    await solicitar("/vencida").catch(() => undefined);
  });
}

describe("sesión vencida: limpia lo mismo que Salir", () => {
  it("el alta que quedó sin respuesta no le presta su clave a quien ingresa después", async () => {
    const backend = instalarBackend({
      ...BASE,
      "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1" })],
      "POST /altas": [{ status: 500 }],
    });
    await montar("activa");
    await crearConClave("/altas", { nombre: "Ana" }).catch(() => undefined);
    await vencer();
    await login("b@n.com", "clave");
    await crearConClave("/altas", { nombre: "Ana" }).catch(() => undefined);

    const [deA, deB] = backend.llamadas.filter((l) => l.clave === "POST /altas").map((l) => l.claveIdempotencia);
    expect(deB).not.toBe(deA);
  });

  it("olvida el negocio de la pestaña", async () => {
    instalarBackend({ ...BASE, "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1" })] });
    await montar("activa");
    expect(negocioActivo()).toBe("t-1");
    await vencer();
    expect(negocioActivo()).toBeNull();
  });

  it("la invitación a medias de una sesión abierta no se manda como de quien ingresa después", async () => {
    recordarInvitacion(ID);
    instalarBackend({ ...BASE, "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1" })] });
    await montar("activa");
    await vencer();
    expect(invitacionPendiente()).toBeNull();
  });

  it("tampoco si venció con la página cerrada y se vuelve a cargar", async () => {
    recordarInvitacion(ID);
    instalarBackend({ ...BASE, "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1" }), SIN_SESION] });
    const antes = await montar("activa");
    antes.unmount();
    await montar("anonima");
    expect(invitacionPendiente()).toBeNull();
  });

  it("la anotada sin haber ingresado sigue ahí al volver a cargar (recuperar la contraseña, primer ingreso)", async () => {
    recordarInvitacion(ID);
    const backend = instalarBackend({ ...BASE, "GET /auth/sesion": [SIN_SESION] });
    const antes = await montar("anonima");
    antes.unmount();
    await montar("anonima");
    expect(backend.cuantas("POST /auth/refrescar")).toBeGreaterThan(0);
    expect(invitacionPendiente()).toBe(ID);
  });
});

describe("pedidos de una sesión anterior", () => {
  async function ingresaOtro() {
    await cerrarSesion();
    await login("b@n.com", "clave");
  }

  it("un 401 que llega con otra persona ingresada no renueva ni se reenvía", async () => {
    const lenta = retenida();
    const backend = instalarBackend({ ...BASE, "POST /turnos": lenta.manejador, "POST /auth/refrescar": [{}] });
    const perdida = vi.fn();
    registrarAlPerderSesion(perdida);
    const pedido = solicitar("/turnos", { metodo: "POST", cuerpo: {} }).catch((e: unknown) => e);
    await ingresaOtro();
    await lenta.responder(SIN_SESION);

    expect(await pedido).toMatchObject({ estado: 401 });
    expect(backend.cuantas("POST /turnos")).toBe(1);
    expect(backend.cuantas("POST /auth/refrescar")).toBe(0);
    expect(perdida).not.toHaveBeenCalled();
  });

  it("tampoco si el ingreso fue sin salir antes", async () => {
    const lenta = retenida();
    const backend = instalarBackend({ ...BASE, "GET /turnos": lenta.manejador, "POST /auth/refrescar": [{}] });
    const pedido = solicitar("/turnos").catch((e: unknown) => e);
    await login("b@n.com", "clave");
    await lenta.responder(SIN_SESION);

    await pedido;
    expect(backend.cuantas("GET /turnos")).toBe(1);
    expect(backend.cuantas("POST /auth/refrescar")).toBe(0);
  });

  it("su respuesta no se entrega ni avisa que se perdió el negocio", async () => {
    const buena = retenida();
    const rechazada = retenida();
    instalarBackend({ ...BASE, "GET /turnos": buena.manejador, "GET /clientes": rechazada.manejador });
    const perdido = vi.fn();
    registrarAlPerderNegocio(perdido);
    const entregada = solicitar("/turnos").then(
      () => "entregada",
      () => "descartada",
    );
    const otra = solicitar("/clientes").catch((e: unknown) => e);
    await ingresaOtro();
    await buena.responder({ cuerpo: { turnos: [] } });
    await rechazada.responder({ status: 403, cuerpo: { detail: { codigo: "negocio_no_disponible" } } });

    expect(await entregada).toBe("descartada");
    expect(await otra).toMatchObject({ codigo: "sesion_cambiada" });
    expect(perdido).not.toHaveBeenCalled();
  });

  it("ingresar espera al refresco en curso, para que sus cookies no pisen las nuevas", async () => {
    const refresco = retenida();
    const backend = instalarBackend({ ...BASE, "GET /turnos": [SIN_SESION], "POST /auth/refrescar": refresco.manejador });
    const pedido = solicitar("/turnos").catch((e: unknown) => e);
    await waitFor(() => expect(backend.cuantas("POST /auth/refrescar")).toBe(1));
    const ingreso = login("b@n.com", "clave");
    await Promise.resolve();
    expect(backend.cuantas("POST /auth/login")).toBe(0);

    await refresco.responder({});
    await ingreso;
    await pedido;
  });

  it("la sesión que se estaba averiguando no reemplaza a la que se cerró", async () => {
    const lenta = retenida();
    let cargas = 0;
    instalarBackend({
      ...BASE,
      "GET /auth/sesion": () =>
        ++cargas === 1 ? sesionDe({ is_owner: false, aal: "aal1" }) : lenta.manejador(),
    });
    await montar("activa");
    const usuario = userEvent.setup();
    await usuario.click(screen.getByRole("button", { name: "recargar" }));
    await usuario.click(screen.getByRole("button", { name: "salir" }));
    await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("anonima"));
    fijarNegocio("t-de-b");
    await lenta.responder(sesionDe({ is_owner: false, aal: "aal1" }));

    expect(screen.getByTestId("estado")).toHaveTextContent("anonima");
    expect(negocioActivo()).toBe("t-de-b");
  });
});
