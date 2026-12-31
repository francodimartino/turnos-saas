/**
 * En una computadora compartida, nada de quien estaba antes pasa a quien ingresa después: ni el paso de segundo factor,
 * ni los pedidos que quedaron en el aire.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cerrarSesion, login, obtenerSesion } from "../api/auth";
import { ErrorApi, registrarAlCambiarDePersona, registrarAlPerderSesion, solicitar } from "../api/cliente";
import { mensajeDeError } from "../compartido/mensajesDeError";
import { AccionCancelada, ProveedorReautenticacion, useReautenticar } from "./Reautenticacion";
import { RutaProtegida } from "./RutaProtegida";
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
  const { estado, pasoMfa, definirPasoMfa, factorMfaId, recargar, salir } = useSesion();
  const reautenticar = useReautenticar();
  return (
    <div>
      <p data-testid="estado">{estado.estado}</p>
      <p data-testid="paso">{pasoMfa?.paso ?? "ninguno"}</p>
      <p data-testid="factor">{factorMfaId ?? "ninguno"}</p>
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
  it("la sesión vencida olvida también el factor de verificación", async () => {
    backend();
    await montar();
    expect(screen.getByTestId("factor")).toHaveTextContent("factor-1");
    await act(async () => {
      await solicitar("/vencida").catch(() => undefined);
    });
    expect(screen.getByTestId("factor")).toHaveTextContent("ninguno");
  });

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

describe("acción crítica de A con B ya ingresado y el diálogo abierto", () => {
  const pideCodigo = () => new ErrorApi(403, "reautenticacion_requerida", "Hace falta un código");

  it("verificar el código no la repite", async () => {
    backend({ "POST /auth/mfa/verificar": () => ({}) });
    const accion = vi.fn(() => Promise.reject(pideCodigo()));
    await montar(accion);
    const usuario = userEvent.setup();
    await usuario.click(screen.getByRole("button", { name: "accion" }));
    await screen.findByRole("dialog");
    await act(async () => {
      await login("b@n.com", "clave");
    });
    await usuario.type(screen.getByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));

    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "cancelada"));
    expect(accion).toHaveBeenCalledTimes(1);
  });

  it("si el pedido del código llega después, ni se abre el diálogo", async () => {
    backend();
    let fallar: (e: unknown) => void = () => undefined;
    await montar(() => new Promise((_, rechazar) => (fallar = rechazar)));
    await userEvent.setup().click(screen.getByRole("button", { name: "accion" }));
    await act(async () => {
      await login("b@n.com", "clave");
      fallar(pideCodigo());
    });

    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "cancelada"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("mientras se ingresa o se sale, ningún 401 renueva", () => {
  it.each([
    ["POST /auth/logout", () => cerrarSesion()],
    ["POST /auth/login", () => login("b@n.com", "clave")],
  ])("con %s en el aire", async (clave, cambiar) => {
    const lenta = retenida();
    const api = backend({ [clave]: lenta.manejador, "GET /tenants": () => SIN_SESION });
    // Cómo termine no importa acá: se atiende desde el principio para que no quede un rechazo suelto.
    const cambio = cambiar().then(
      () => undefined,
      () => undefined,
    );
    await waitFor(() => expect(api.cuantas(clave)).toBe(1));
    await expect(solicitar("/tenants")).rejects.toMatchObject({ estado: 401 });
    expect(api.cuantas("POST /auth/refrescar")).toBe(0);
    await lenta.responder(clave === "POST /auth/logout" ? { status: 204 } : { cuerpo: {} });
    await cambio;
  });
});

describe("otra persona ingresó en otra pestaña", () => {
  const de = (userId: string) => ({ cuerpo: { user_id: userId, aal: "aal2" } });
  /** El pedido da 401 la primera vez; la sesión renovada es de `despues`. */
  function otraPestana(despues: string) {
    let pedidos = 0;
    let cargas = 0;
    return backend({
      "POST /auth/refrescar": () => ({}),
      "GET /auth/sesion": () => de(++cargas === 1 ? "u-1" : despues),
      "POST /critica": () => (++pedidos === 1 ? SIN_SESION : {}),
    });
  }

  it("lo pendiente no se reenvía con su sesión y la pestaña se entera", async () => {
    const api = otraPestana("u-2");
    await obtenerSesion();
    const cambio = vi.fn();
    registrarAlCambiarDePersona(cambio);
    await expect(solicitar("/critica", { metodo: "POST" })).rejects.toMatchObject({ estado: 401 });
    expect(api.cuantas("POST /critica")).toBe(1);
    expect(cambio).toHaveBeenCalledTimes(1);
  });

  it("si es la misma persona, se reenvía", async () => {
    const api = otraPestana("u-1");
    await obtenerSesion();
    await solicitar("/critica", { metodo: "POST" });
    expect(api.cuantas("POST /critica")).toBe(2);
  });

  it("el diálogo de código de la anterior se cierra y su acción se cancela", async () => {
    // La recarga queda en el aire: la pantalla está «cargando», sin pasar por «anonima».
    let cargas = 0;
    backend({
      "POST /auth/refrescar": () => ({}),
      "GET /auth/sesion": () => (++cargas === 1 ? de("u-1") : cargas === 2 ? de("u-2") : new Promise(() => undefined)),
      "GET /otra": () => SIN_SESION,
    });
    await montar(() => Promise.reject(new ErrorApi(403, "reautenticacion_requerida", "Hace falta un código")));
    await userEvent.setup().click(screen.getByRole("button", { name: "accion" }));
    await screen.findByRole("dialog");
    await act(async () => {
      await solicitar("/otra").catch(() => undefined);
    });

    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "cancelada"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("la pantalla pasa a la sesión nueva sin el paso de la anterior", async () => {
    const api = otraPestana("u-2");
    await montar();
    await userEvent.setup().click(screen.getByRole("button", { name: "enrolar" }));
    await act(async () => {
      await solicitar("/critica", { metodo: "POST" }).catch(() => undefined);
    });
    await waitFor(() => expect(api.cuantas("GET /auth/sesion")).toBe(3));
    await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("activa"));
    expect(screen.getByTestId("paso")).toHaveTextContent("ninguno");
  });
});

describe("tope de pedidos (429)", () => {
  const TOPE: Respuesta = { status: 429, cuerpo: { detail: { codigo: "demasiados_pedidos" } } };
  const panel = () =>
    render(
      <MemoryRouter>
        <ProveedorSesion>
          <Routes>
            <Route path="/login" element={<p>Ingreso</p>} />
            <Route element={<RutaProtegida />}>
              <Route index element={<p>Panel</p>} />
            </Route>
          </Routes>
        </ProveedorSesion>
      </MemoryRouter>,
    );

  it("al cargar la sesión avisa y deja reintentar, sin mandar al ingreso", async () => {
    let cargas = 0;
    backend({ "GET /auth/sesion": () => (++cargas === 1 ? TOPE : SESION) });
    panel();

    expect(await screen.findByRole("alert")).toHaveTextContent("demasiados pedidos");
    expect(screen.queryByText("Ingreso")).not.toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByText("Panel")).toBeInTheDocument();
  });

  it("al volver a cargarla con el panel abierto no lo cierra", async () => {
    let cargas = 0;
    const api = backend({ "GET /auth/sesion": () => (++cargas === 1 ? SESION : TOPE) });
    await montar();
    await userEvent.setup().click(screen.getByRole("button", { name: "recargar" }));
    await waitFor(() => expect(api.cuantas("GET /auth/sesion")).toBe(2));
    expect(screen.getByTestId("estado")).toHaveTextContent("activa");
  });

  it("en el refresco no da la sesión por perdida", async () => {
    backend({ "GET /tenants": () => SIN_SESION, "POST /auth/refrescar": () => TOPE });
    const perdida = vi.fn();
    registrarAlPerderSesion(perdida);
    const error = await solicitar("/tenants").catch((e: unknown) => e);
    expect(error).toMatchObject({ estado: 429, codigo: "demasiados_pedidos" });
    expect(mensajeDeError(error)).toContain("demasiados pedidos");
    expect(perdida).not.toHaveBeenCalled();
  });
});

describe("renovar sin poder confirmar de quién es la sesión", () => {
  const de = (userId: string) => ({ cuerpo: { user_id: userId, aal: "aal2" } });

  function con(cargaTrasRenovar: Respuesta) {
    let cargas = 0;
    let pedidos = 0;
    return backend({
      "POST /auth/refrescar": () => ({}),
      "GET /auth/sesion": () => (++cargas === 1 ? de("u-1") : cargaTrasRenovar),
      "POST /critica": () => (++pedidos === 1 ? SIN_SESION : {}),
    });
  }

  it("sin persona conocida en la pestaña, lo pendiente se reenvía sin preguntar", async () => {
    // Tras salir no queda persona anotada: no hay contra quién comparar.
    let pedidos = 0;
    const api = backend({
      "POST /auth/logout": () => ({ status: 204 }),
      "POST /auth/refrescar": () => ({}),
      "POST /critica": () => (++pedidos === 1 ? SIN_SESION : {}),
    });
    await cerrarSesion();
    await solicitar("/critica", { metodo: "POST" });
    expect(api.cuantas("POST /critica")).toBe(2);
    expect(api.cuantas("GET /auth/sesion")).toBe(0);
  });

  it.each([401, 403])("si la sesión renovada contesta %i, no se reenvía y la pestaña se entera", async (status) => {
    const api = con({ status, cuerpo: { detail: { codigo: "no_autenticado" } } });
    await obtenerSesion();
    const cambio = vi.fn();
    registrarAlCambiarDePersona(cambio);
    await expect(solicitar("/critica", { metodo: "POST" })).rejects.toMatchObject({ estado: 401 });
    expect(api.cuantas("POST /critica")).toBe(1);
    expect(api.cuantas("POST /auth/refrescar")).toBe(status === 401 ? 2 : 1);
    expect(cambio).toHaveBeenCalledTimes(1);
  });
});

describe("tras renovar, no se puede averiguar de quién es la sesión", () => {
  const json = (status: number, cuerpo: unknown) => new Response(JSON.stringify(cuerpo), { status });
  const de = (userId: string) => json(200, { user_id: userId, aal: "aal2" });
  const FALLAS: [string, () => Response][] = [
    ["un 429", () => json(429, { detail: { codigo: "demasiados_pedidos" } })],
    ["un 503", () => json(503, { detail: { codigo: "error_interno" } })],
    [
      "la red caída",
      () => {
        throw new TypeError("Failed to fetch");
      },
    ],
    ["una respuesta ilegible", () => new Response("<html>", { status: 200 })],
    ["una respuesta sin usuario", () => json(200, {})],
  ];

  /** El acceso de A venció; `/auth/sesion` responde primero por A, falla mientras `rota` y después es de `quien`. */
  function conFalla(falla: () => Response, quien: string) {
    const llamadas: string[] = [];
    const estado = { rota: true, vencido: true };
    let cargas = 0;
    vi.stubGlobal("fetch", async (entrada: RequestInfo | URL, init?: RequestInit) => {
      const clave = `${init?.method ?? "GET"} ${new URL(String(entrada), "http://localhost").pathname}`;
      llamadas.push(clave);
      if (clave === "POST /auth/refrescar") {
        estado.vencido = false;
        return json(200, {});
      }
      if (clave === "GET /auth/sesion") {
        if (++cargas === 1) return de("u-1");
        return estado.rota ? falla() : de(quien);
      }
      return estado.vencido ? json(401, { detail: { codigo: "no_autenticado" } }) : json(200, {});
    });
    return { estado, cuantas: (clave: string) => llamadas.filter((l) => l === clave).length };
  }

  const guardar = () => solicitar("/turnos", { metodo: "POST", cuerpo: {} });

  describe.each(FALLAS)("%s", (_nombre, falla) => {
    it("con otra persona: ni el pedido ni el reintento salen antes de que la pestaña cambie", async () => {
      const api = conFalla(falla, "u-2");
      await obtenerSesion();
      const cambio = vi.fn(() => expect(api.cuantas("POST /turnos")).toBe(1));
      const perdida = vi.fn();
      registrarAlCambiarDePersona(cambio);
      registrarAlPerderSesion(perdida);

      await expect(guardar()).rejects.toBeInstanceOf(ErrorApi);
      await expect(guardar()).rejects.toBeInstanceOf(ErrorApi);
      await expect(solicitar("/clientes")).rejects.toBeInstanceOf(ErrorApi);
      expect(api.cuantas("POST /turnos")).toBe(1);
      expect(api.cuantas("GET /clientes")).toBe(0);
      expect(cambio).not.toHaveBeenCalled();

      api.estado.rota = false;
      await expect(guardar()).rejects.toMatchObject({ codigo: "sesion_cambiada" });
      expect(cambio).toHaveBeenCalledTimes(1);
      expect(api.cuantas("POST /turnos")).toBe(1);
      expect(perdida).not.toHaveBeenCalled();
    });

    it("con la misma persona: al recuperarse sigue, sin perder la sesión ni recargar la pantalla", async () => {
      const api = conFalla(falla, "u-1");
      await obtenerSesion();
      const cambio = vi.fn();
      const perdida = vi.fn();
      registrarAlCambiarDePersona(cambio);
      registrarAlPerderSesion(perdida);
      await expect(guardar()).rejects.toBeInstanceOf(ErrorApi);

      api.estado.rota = false;
      await guardar();
      expect(api.cuantas("POST /turnos")).toBe(2);
      expect(api.cuantas("POST /auth/refrescar")).toBe(1);
      expect(cambio).not.toHaveBeenCalled();
      expect(perdida).not.toHaveBeenCalled();
    });

    it("con pedidos simultáneos ninguno vuelve a salir y no se renueva de nuevo", async () => {
      const api = conFalla(falla, "u-2");
      await obtenerSesion();
      const juntos = await Promise.allSettled([guardar(), solicitar("/clientes"), solicitar("/agenda")]);
      expect(juntos.map((r) => r.status)).toEqual(["rejected", "rejected", "rejected"]);
      const despues = await Promise.allSettled([solicitar("/clientes"), solicitar("/agenda")]);
      expect(despues.map((r) => r.status)).toEqual(["rejected", "rejected"]);
      // Los tres primeros salieron juntos antes de saber nada; después no sale ninguno.
      expect(api.cuantas("GET /clientes") + api.cuantas("GET /agenda")).toBe(2);
      expect(api.cuantas("POST /auth/refrescar")).toBe(1);
    });
  });
});
