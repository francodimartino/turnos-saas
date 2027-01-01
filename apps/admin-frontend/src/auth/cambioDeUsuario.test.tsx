/**
 * En una computadora compartida, nada de quien estaba antes pasa a quien ingresa después: ni el paso de segundo factor,
 * ni los pedidos que quedaron en el aire.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cerrarSesion, login, obtenerSesion } from "../api/auth";
import {
  ErrorApi,
  registrarAlCambiarDePersona,
  registrarAlPerderSesion,
  solicitar,
  cambiarDeSesion,
  cambiandoDeSesion,
  contarSesiones,
} from "../api/cliente";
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

describe("cada protección de la comprobación de la persona", () => {
  const R = (status: number, cuerpo: unknown = {}) => new Response(JSON.stringify(cuerpo), { status });
  const de = (userId: string) => R(200, { user_id: userId, aal: "aal2" });
  const caida = (): Response => {
    throw new TypeError("Failed to fetch");
  };
  type Respuesta_ = () => Response | Promise<Response>;

  /** La pestaña es de `u-1` y su acceso venció; `s` dice qué contesta el servidor de ahí en más. */
  async function pestana() {
    const llamadas: string[] = [];
    const s: { sesion: Respuesta_; refresco: Respuesta_; vencido: boolean } = {
      sesion: () => de("u-1"),
      refresco: () => R(200),
      vencido: false,
    };
    vi.stubGlobal("fetch", async (entrada: RequestInfo | URL, init?: RequestInit) => {
      const clave = `${init?.method ?? "GET"} ${new URL(String(entrada), "http://localhost").pathname}`;
      llamadas.push(clave);
      if (clave === "GET /auth/sesion") return s.sesion();
      if (clave === "POST /auth/refrescar") {
        const r = await s.refresco();
        if (r.ok) s.vencido = false;
        return r;
      }
      if (clave.startsWith("POST /auth/")) return R(200);
      return s.vencido ? R(401, { detail: { codigo: "no_autenticado" } }) : R(200);
    });
    await obtenerSesion();
    s.vencido = true;
    const cambio = vi.fn();
    const perdida = vi.fn();
    registrarAlCambiarDePersona(cambio);
    registrarAlPerderSesion(perdida);
    return { s, cambio, perdida, cuantas: (clave: string) => llamadas.filter((l) => l === clave).length };
  }
  const guardar = () => solicitar("/turnos", { metodo: "POST", cuerpo: {} });
  /** Refresco bien y `/auth/sesion` caído: queda sin saberse de quién son las cookies. */
  async function pendiente() {
    const p = await pestana();
    p.s.sesion = () => R(503);
    await expect(guardar()).rejects.toMatchObject({ estado: 503 });
    return p;
  }
  function suelta() {
    let responder: (r: Response) => void = () => undefined;
    const promesa = new Promise<Response>((ok) => (responder = ok));
    return { manejador: () => promesa, responder: (r: Response) => responder(r) };
  }

  it("un pedido nuevo con el refresco de un 401 en el aire espera a saber de quién es", async () => {
    const p = await pestana();
    const refresco = suelta();
    p.s.refresco = refresco.manejador;
    p.s.sesion = () => de("u-2");
    const primero = guardar().catch((e: unknown) => e);
    await waitFor(() => expect(p.cuantas("POST /auth/refrescar")).toBe(1));
    const nuevo = solicitar("/clientes").catch((e: unknown) => e);
    expect(p.cuantas("GET /clientes")).toBe(0);
    refresco.responder(R(200));
    await Promise.all([primero, nuevo]);
    expect(p.cuantas("GET /clientes")).toBe(0);
    expect(p.cuantas("POST /turnos")).toBe(1);
  });

  it("verificar el segundo factor espera la comprobación pendiente", async () => {
    const p = await pendiente();
    const verificar = () => solicitar("/auth/mfa/verificar", { metodo: "POST", cuerpo: {} });
    await expect(verificar()).rejects.toMatchObject({ estado: 503 });
    expect(p.cuantas("POST /auth/mfa/verificar")).toBe(0);
    p.s.sesion = () => de("u-1");
    await verificar();
    expect(p.cuantas("POST /auth/mfa/verificar")).toBe(1);
  });

  it("un 403 al comprobar: no se reenvía y la pestaña cambia", async () => {
    const p = await pestana();
    p.s.sesion = () => R(403, { detail: { codigo: "sin_acceso_admin" } });
    await expect(guardar()).rejects.toMatchObject({ estado: 401 });
    expect(p.cuantas("POST /turnos")).toBe(1);
    expect(p.cambio).toHaveBeenCalledTimes(1);
    // La pestaña ya es otra: no queda nada por comprobar contra la persona anterior.
    const preguntas = p.cuantas("GET /auth/sesion");
    p.s.vencido = false;
    await solicitar("/clientes");
    expect(p.cuantas("GET /auth/sesion")).toBe(preguntas);
  });

  it("un 401 con la comprobación pendiente renueva una vez y vuelve a preguntar", async () => {
    const p = await pendiente();
    let preguntas = 0;
    p.s.sesion = () => (++preguntas === 1 ? R(401) : de("u-1"));
    await guardar();
    expect(p.cuantas("POST /auth/refrescar")).toBe(2);
    expect(p.cambio).not.toHaveBeenCalled();
  });

  it("si sigue en 401 tras renovar, no renueva otra vez y la pestaña cambia", async () => {
    const p = await pendiente();
    let veces = 0;
    // Un tope, para que un bucle de refrescos haga fallar la prueba en vez de colgarla.
    p.s.sesion = () => (++veces < 5 ? R(401) : de("u-1"));
    await expect(guardar()).rejects.toMatchObject({ codigo: "sesion_cambiada" });
    expect(p.cuantas("POST /auth/refrescar")).toBe(2);
    expect(p.cambio).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["un 429", () => R(429)],
    ["un 503", () => R(503)],
    ["la red caída", caida],
  ])("si ese refresco da %s, sigue pendiente y no se pierde la sesión", async (_n, falla) => {
    const p = await pendiente();
    p.s.sesion = () => R(401);
    p.s.refresco = falla;
    await expect(guardar()).rejects.toBeInstanceOf(ErrorApi);
    await expect(guardar()).rejects.toBeInstanceOf(ErrorApi);
    expect(p.cuantas("POST /turnos")).toBe(1);
    expect(p.perdida).not.toHaveBeenCalled();
    p.s.sesion = () => de("u-1");
    await guardar();
  });

  it("si ese refresco da 401, la sesión se da por perdida", async () => {
    const p = await pendiente();
    p.s.sesion = () => R(401);
    p.s.refresco = () => R(401);
    await expect(guardar()).rejects.toBeInstanceOf(ErrorApi);
    expect(p.perdida).toHaveBeenCalledTimes(1);
    expect(p.cambio).not.toHaveBeenCalled();
    // Ya no hay nada pendiente: lo siguiente sale sin volver a preguntar.
    const preguntas = p.cuantas("GET /auth/sesion");
    p.s.refresco = () => R(200);
    p.s.sesion = () => de("u-2");
    p.s.vencido = false;
    await solicitar("/clientes");
    p.s.vencido = true;
    await solicitar("/clientes");
    expect(p.cuantas("GET /auth/sesion")).toBe(preguntas);
    await obtenerSesion();
    await solicitar("/clientes");
    expect(p.cuantas("GET /auth/sesion")).toBe(preguntas + 1);
  });

  it("si la sesión cambia mientras se renueva, no se pregunta ni se avisa", async () => {
    const p = await pestana();
    const refresco = suelta();
    p.s.refresco = refresco.manejador;
    const pedido = guardar().catch((e: unknown) => e);
    await waitFor(() => expect(p.cuantas("POST /auth/refrescar")).toBe(1));
    cambiarDeSesion();
    refresco.responder(R(401));
    await pedido;
    expect(p.perdida).not.toHaveBeenCalled();
    expect(p.cuantas("GET /auth/sesion")).toBe(1);
  });

  it.each([
    ["otra persona", () => de("u-2")],
    ["un 503", () => R(503)],
    ["un 401", () => R(401)],
  ])("si la sesión cambia mientras se comprueba, %s ya no cuenta", async (_n, respuesta) => {
    const p = await pestana();
    const sesion = suelta();
    p.s.sesion = sesion.manejador;
    const pedido = guardar().catch((e: unknown) => e);
    await waitFor(() => expect(p.cuantas("GET /auth/sesion")).toBe(2));
    cambiarDeSesion();
    sesion.responder(respuesta());
    expect(await pedido).toMatchObject({ estado: 401 });
    expect(p.cambio).not.toHaveBeenCalled();
    expect(p.cuantas("POST /auth/refrescar")).toBe(1);
  });

  it("si la sesión cambia mientras llega el cuerpo de la comprobación, no cuenta", async () => {
    const p = await pestana();
    p.s.sesion = () => {
      const r = de("u-2");
      const leer = r.json.bind(r);
      r.json = async () => {
        cambiarDeSesion();
        return leer();
      };
      return r;
    };
    await expect(guardar()).rejects.toMatchObject({ estado: 401 });
    expect(p.cambio).not.toHaveBeenCalled();
  });

  it("si la sesión cambia en el segundo refresco, no se da por perdida la nueva", async () => {
    const p = await pendiente();
    const refresco = suelta();
    p.s.sesion = () => R(401);
    p.s.refresco = refresco.manejador;
    const pedido = guardar().catch((e: unknown) => e);
    await waitFor(() => expect(p.cuantas("POST /auth/refrescar")).toBe(2));
    cambiarDeSesion();
    refresco.responder(R(401));
    await pedido;
    expect(p.perdida).not.toHaveBeenCalled();
  });

  it("al salir o ingresar no queda nada de la sesión anterior contra qué comparar", async () => {
    const p = await pendiente();
    await cerrarSesion();
    const preguntas = p.cuantas("GET /auth/sesion");
    p.s.sesion = () => de("u-2");
    p.s.vencido = true;
    await solicitar("/clientes");
    expect(p.cambio).not.toHaveBeenCalled();
    expect(p.cuantas("GET /auth/sesion")).toBe(preguntas);
    await obtenerSesion();
    await solicitar("/clientes");
    expect(p.cuantas("GET /auth/sesion")).toBe(preguntas + 1);
  });

  it("al cambiar de sesión no queda enganchado el refresco de la anterior", async () => {
    const p = await pestana();
    const refresco = suelta();
    p.s.refresco = refresco.manejador;
    const viejo = guardar().catch((e: unknown) => e);
    await waitFor(() => expect(p.cuantas("POST /auth/refrescar")).toBe(1));
    cambiarDeSesion();
    p.s.refresco = () => R(200);
    await solicitar("/clientes");
    expect(p.cuantas("POST /auth/refrescar")).toBe(2);
    refresco.responder(R(200));
    await viejo;
  });

  it("el refresco viejo que termina tarde no suelta al de la sesión nueva", async () => {
    const p = await pestana();
    const viejo = suelta();
    const nuevo = suelta();
    p.s.refresco = viejo.manejador;
    const primero = guardar().catch((e: unknown) => e);
    await waitFor(() => expect(p.cuantas("POST /auth/refrescar")).toBe(1));
    cambiarDeSesion();
    p.s.refresco = nuevo.manejador;
    const segundo = guardar().catch((e: unknown) => e);
    await waitFor(() => expect(p.cuantas("POST /auth/refrescar")).toBe(2));
    viejo.responder(R(401));
    await primero;
    const tercero = guardar().catch((e: unknown) => e);
    await new Promise((ok) => setTimeout(ok, 0));
    expect(p.cuantas("POST /auth/refrescar")).toBe(2);
    nuevo.responder(R(200));
    await Promise.all([segundo, tercero]);
  });

  it("sin persona leída no hay con quién comparar: el pedido no se retiene", async () => {
    const p = await pestana();
    cambiarDeSesion();
    const refresco = suelta();
    p.s.refresco = refresco.manejador;
    const primero = guardar().catch((e: unknown) => e);
    await waitFor(() => expect(p.cuantas("POST /auth/refrescar")).toBe(1));
    const segundo = solicitar("/clientes").catch((e: unknown) => e);
    expect(p.cuantas("GET /clientes")).toBe(1);
    refresco.responder(R(200));
    await Promise.all([primero, segundo]);
  });

  it("con la comprobación pendiente, lo que no usa la sesión sale igual", async () => {
    const p = await pendiente();
    await solicitar("/auth/login", { metodo: "POST", cuerpo: {} });
    expect(p.cuantas("POST /auth/login")).toBe(1);
  });

  it("si la sesión cambia justo al terminar de renovar, no se reenvía", async () => {
    const p = await pestana();
    cambiarDeSesion();
    let lecturas = 0;
    p.s.refresco = () => {
      const r = R(200);
      Object.defineProperty(r, "ok", {
        get: () => {
          // La primera lectura es la del doble; la segunda, la del cliente.
          if (++lecturas === 2) queueMicrotask(cambiarDeSesion);
          return true;
        },
      });
      return r;
    };
    await expect(solicitar("/clientes")).rejects.toMatchObject({ estado: 401 });
    expect(p.cuantas("GET /clientes")).toBe(1);
  });

  it("sin saber de quién es la pestaña, tras renovar se repite una lectura pero no lo que escribe", async () => {
    const p = await pestana();
    cambiarDeSesion();
    await expect(guardar()).rejects.toMatchObject({ codigo: "sesion_cambiada" });
    expect(p.cuantas("POST /turnos")).toBe(1);
    p.s.vencido = true;
    await solicitar("/clientes");
    expect(p.cuantas("GET /clientes")).toBe(2);
  });

  it("con un ingreso en curso, lo pendiente ni se comprueba ni sale", async () => {
    const p = await pendiente();
    const preguntas = p.cuantas("GET /auth/sesion");
    const ingreso = cambiandoDeSesion(() => new Promise((ok) => setTimeout(ok, 20)));
    await expect(solicitar("/clientes")).rejects.toMatchObject({ codigo: "sesion_cambiada" });
    expect(p.cuantas("GET /auth/sesion")).toBe(preguntas);
    expect(p.cuantas("GET /clientes")).toBe(0);
    await ingreso;
  });
});

describe("la sesión se vuelve a pedir y es de otra persona, sin ningún 401", () => {
  it("es otra sesión y se avisa", async () => {
    let cuerpo: Record<string, unknown> = { user_id: "u-1", aal: "aal2", factor_mfa_id: "factor-1" };
    backend({ "GET /auth/sesion": () => ({ cuerpo }) });
    render(
      <MemoryRouter>
        <ProveedorSesion>
          <ProveedorReautenticacion>
            <Sonda />
          </ProveedorReautenticacion>
        </ProveedorSesion>
      </MemoryRouter>,
    );
    await waitFor(() => expect(screen.getByTestId("factor")).toHaveTextContent("factor-1"));
    const cambio = vi.fn();
    registrarAlCambiarDePersona(cambio);
    const antes = contarSesiones();
    cuerpo = { user_id: "u-2", aal: "aal1", factor_mfa_id: null };
    await act(async () => {
      await obtenerSesion();
    });
    // Es otra sesión: lo que estaba en el aire con la anterior ya no vale.
    expect(contarSesiones()).toBeGreaterThan(antes);
    expect(cambio).toHaveBeenCalledTimes(1);
  });

  it("al recargar, el factor anterior se olvida", async () => {
    let cuerpo: Record<string, unknown> = { user_id: "u-1", aal: "aal2", factor_mfa_id: "factor-1" };
    backend({ "GET /auth/sesion": () => ({ cuerpo }) });
    render(
      <MemoryRouter>
        <ProveedorSesion>
          <ProveedorReautenticacion>
            <Sonda />
          </ProveedorReautenticacion>
        </ProveedorSesion>
      </MemoryRouter>,
    );
    await waitFor(() => expect(screen.getByTestId("factor")).toHaveTextContent("factor-1"));
    cuerpo = { user_id: "u-2", aal: "aal1", factor_mfa_id: null };
    await userEvent.setup().click(screen.getByRole("button", { name: "recargar" }));
    await waitFor(() => expect(screen.getByTestId("factor")).toHaveTextContent("ninguno"));
    expect(screen.getByTestId("estado")).toHaveTextContent("activa");
  });
});

describe("ingresar encima de una sesión abierta, sin salir", () => {
  it.each([
    ["otra persona: no queda el factor de la anterior", "u-2", "ninguno"],
    ["la misma persona: se conserva", "u-1", "factor-1"],
  ])("%s", async (_n, quien, factor) => {
    let cuerpo: Record<string, unknown> = { user_id: "u-1", aal: "aal2", factor_mfa_id: "factor-1" };
    backend({ "GET /auth/sesion": () => ({ cuerpo }) });
    render(
      <MemoryRouter>
        <ProveedorSesion>
          <ProveedorReautenticacion>
            <Sonda />
          </ProveedorReautenticacion>
        </ProveedorSesion>
      </MemoryRouter>,
    );
    await waitFor(() => expect(screen.getByTestId("factor")).toHaveTextContent("factor-1"));
    cuerpo = { user_id: quien, aal: "aal1", factor_mfa_id: null };
    await act(async () => {
      await login("b@n.com", "clave");
    });
    await userEvent.setup().click(screen.getByRole("button", { name: "recargar" }));
    await act(async () => {});
    await waitFor(() => expect(screen.getByTestId("factor")).toHaveTextContent(factor));
  });
});
