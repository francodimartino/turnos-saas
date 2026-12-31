/**
 * En una computadora compartida, nada de quien estaba antes pasa a quien ingresa después: ni el paso de segundo factor,
 * ni los pedidos que quedaron en el aire.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cerrarSesion, login } from "../api/auth";
import { registrarAlPerderSesion, solicitar } from "../api/cliente";
import { AccionCancelada, ProveedorReautenticacion, useReautenticar } from "./Reautenticacion";
import { ProveedorSesion, useSesion } from "./SesionContext";

interface Respuesta {
  status?: number;
  cuerpo?: unknown;
}

const SIN_SESION: Respuesta = { status: 401, cuerpo: { detail: { codigo: "no_autenticado" } } };
const SESION: Respuesta = { cuerpo: { user_id: "u-1", aal: "aal2", factor_mfa_id: "factor-1" } };
const BASE: Record<string, () => Respuesta | Promise<Respuesta>> = {
  "POST /auth/login": () => ({ cuerpo: { siguiente_paso: "listo" } }),
  "POST /auth/logout": () => ({ status: 204 }),
  "POST /auth/refrescar": () => SIN_SESION,
  "GET /auth/sesion": () => SESION,
  "GET /vencida": () => SIN_SESION,
};

function backend(rutas: Record<string, () => Respuesta | Promise<Respuesta>> = {}) {
  const llamadas: string[] = [];
  vi.stubGlobal("fetch", async (entrada: RequestInfo | URL, init?: RequestInit) => {
    const clave = `${init?.method ?? "GET"} ${new URL(String(entrada), "http://localhost").pathname}`;
    llamadas.push(clave);
    const r = await ({ ...BASE, ...rutas }[clave]?.() ?? { status: 404 });
    const status = r.status ?? 200;
    return new Response(status === 204 ? null : JSON.stringify(r.cuerpo ?? {}), { status });
  });
  return { cuantas: (clave: string) => llamadas.filter((l) => l === clave).length };
}

/** Una respuesta que se suelta a mano, ya llegado el pedido. */
function retenida() {
  let soltar: ((r: Respuesta) => void) | undefined;
  return {
    manejador: () => new Promise<Respuesta>((ok) => (soltar = ok)),
    async responder(r: Respuesta) {
      await waitFor(() => expect(soltar).toBeDefined());
      await act(async () => soltar?.(r));
    },
  };
}

afterEach(() => vi.unstubAllGlobals());

async function ingresaOtro() {
  await cerrarSesion();
  await login("b@n.com", "clave");
}

function Sonda({ accion }: { accion?: () => Promise<unknown> }) {
  const { estado, pasoMfa, definirPasoMfa, recargar, salir } = useSesion();
  const reautenticar = useReautenticar();
  return (
    <div>
      <p data-testid="estado">{estado.estado}</p>
      <p data-testid="paso">{pasoMfa?.paso ?? "ninguno"}</p>
      <button onClick={() => definirPasoMfa({ paso: "enrolar" })}>enrolar</button>
      <button onClick={() => void recargar()}>recargar</button>
      <button onClick={() => void salir()}>salir</button>
      <button
        onClick={() =>
          void reautenticar(accion ?? (() => Promise.resolve())).catch((e: unknown) =>
            document.body.setAttribute("data-resultado", e instanceof AccionCancelada ? "cancelada" : "error"),
          )
        }
      >
        accion
      </button>
    </div>
  );
}

async function montar(accion?: () => Promise<unknown>) {
  document.body.removeAttribute("data-resultado");
  render(
    <ProveedorSesion>
      <ProveedorReautenticacion>
        <Sonda accion={accion} />
      </ProveedorReautenticacion>
    </ProveedorSesion>,
  );
  await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("activa"));
}

describe("cambio de usuario en el panel de administración", () => {
  it("la sesión vencida limpia también el paso de segundo factor, como Salir", async () => {
    backend();
    await montar();
    await userEvent.setup().click(screen.getByRole("button", { name: "enrolar" }));
    await act(async () => {
      await solicitar("/vencida").catch(() => undefined);
    });
    expect(screen.getByTestId("paso")).toHaveTextContent("ninguno");
  });

  it("el 403 de una acción de A que llega con B ingresado no le pide el código ni se repite", async () => {
    const lenta = retenida();
    const api = backend({ "POST /critica": lenta.manejador });
    await montar(() => solicitar("/critica", { metodo: "POST" }));
    await userEvent.setup().click(screen.getByRole("button", { name: "accion" }));
    // B ingresa sin que la pantalla haya pasado por «sin sesión».
    await act(async () => {
      await login("b@n.com", "clave");
    });
    await lenta.responder({ status: 403, cuerpo: { detail: { codigo: "reautenticacion_requerida" } } });

    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(api.cuantas("POST /critica")).toBe(1);
  });

  it("un 401 que llega con otra persona ingresada no renueva ni se reenvía", async () => {
    const lenta = retenida();
    const api = backend({ "POST /critica": lenta.manejador, "POST /auth/refrescar": () => ({}) });
    const perdida = vi.fn();
    registrarAlPerderSesion(perdida);
    const pedido = solicitar("/critica", { metodo: "POST" }).catch((e: unknown) => e);
    await ingresaOtro();
    await lenta.responder(SIN_SESION);

    expect(await pedido).toMatchObject({ estado: 401 });
    expect(api.cuantas("POST /critica")).toBe(1);
    expect(api.cuantas("POST /auth/refrescar")).toBe(0);
    expect(perdida).not.toHaveBeenCalled();
  });

  it("su respuesta no se entrega", async () => {
    const lenta = retenida();
    backend({ "GET /tenants": lenta.manejador });
    const pedido = solicitar("/tenants").then(
      () => "entregada",
      () => "descartada",
    );
    await ingresaOtro();
    await lenta.responder({ cuerpo: [] });
    expect(await pedido).toBe("descartada");
  });

  it("ingresar espera al refresco en curso, para que sus cookies no pisen las nuevas", async () => {
    const refresco = retenida();
    const api = backend({ "GET /tenants": () => SIN_SESION, "POST /auth/refrescar": refresco.manejador });
    const pedido = solicitar("/tenants").catch((e: unknown) => e);
    await waitFor(() => expect(api.cuantas("POST /auth/refrescar")).toBe(1));
    const ingreso = login("b@n.com", "clave");
    await Promise.resolve();
    expect(api.cuantas("POST /auth/login")).toBe(0);
    await refresco.responder({});
    await ingreso;
    await pedido;
  });

  it("la sesión que se estaba averiguando no reemplaza a la que se cerró", async () => {
    const lenta = retenida();
    let cargas = 0;
    backend({ "GET /auth/sesion": () => (++cargas === 1 ? SESION : lenta.manejador()) });
    await montar();
    const usuario = userEvent.setup();
    await usuario.click(screen.getByRole("button", { name: "recargar" }));
    await usuario.click(screen.getByRole("button", { name: "salir" }));
    await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("anonima"));
    await lenta.responder(SESION);
    expect(screen.getByTestId("estado")).toHaveTextContent("anonima");
  });
});
