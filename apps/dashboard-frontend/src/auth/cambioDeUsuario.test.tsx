/**
 * En una computadora compartida, nada de quien estaba antes pasa a quien ingresa después: ni lo guardado, ni los
 * pedidos que quedaron en el aire.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cerrarSesion, login, obtenerSesion, refrescarSesion } from "../api/auth";
import {
  ErrorApi,
  registrarAlCambiarDePersona,
  registrarAlPerderNegocio,
  registrarAlPerderSesion,
  solicitar,
  cambiarDeSesion,
  cambiandoDeSesion,
  renovandoEnComun,
  reiniciarEstadoDeRefresh,
  contarSesiones,
} from "../api/cliente";
import { crearConClave } from "../api/idempotencia";
import { fijarNegocio, negocioActivo, olvidarNegocio } from "../api/negocioActivo";
import { personaActiva } from "../api/personaActiva";
import { instalarBackend, retenida, sesionDe, SIN_SESION } from "../test/falsoBackend";
import { atarInvitacionASesion, invitacionPendiente, recordarInvitacion } from "./invitacionPendiente";
import { AccionCancelada, ProveedorReautenticacion, useReautenticar } from "./Reautenticacion";
import { ProveedorSesion, useSesion } from "./SesionContext";
import { Login } from "../paginas/Login";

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

  it("la cuenta sin negocio y con invitaciones pendientes también es una sesión abierta: al vencer se olvida", async () => {
    recordarInvitacion(ID);
    instalarBackend({
      ...BASE,
      "GET /auth/sesion": [{ status: 403, cuerpo: { detail: { codigo: "sin_acceso" } } }],
      "GET /auth/invitaciones": [{ cuerpo: { invitaciones: [{ id: ID, nombre: "Peluquería" }] } }],
    });
    await montar("sin_acceso");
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

describe("acción crítica de A con B ya ingresado", () => {
  function Accion({ accion }: { accion: () => Promise<unknown> }) {
    const reautenticar = useReautenticar();
    return (
      <button
        onClick={() =>
          void reautenticar(accion).catch((e: unknown) =>
            document.body.setAttribute("data-resultado", e instanceof AccionCancelada ? "cancelada" : "error"),
          )
        }
      >
        accion
      </button>
    );
  }
  const pideCodigo = () => new ErrorApi(403, "reautenticacion_requerida", "Hace falta un código");

  async function montarAccion(accion: () => Promise<unknown>) {
    document.body.removeAttribute("data-resultado");
    instalarBackend({
      ...BASE,
      "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal2", factor_mfa_id: "factor-1" })],
      "POST /auth/mfa/verificar": [{}],
    });
    render(
      <ProveedorSesion>
        <ProveedorReautenticacion>
          <Sonda />
          <Accion accion={accion} />
        </ProveedorReautenticacion>
      </ProveedorSesion>,
    );
    await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("activa"));
    // Sin negocio fijado, lo único que cambia al ingresar es la sesión.
    olvidarNegocio();
  }

  it("con el diálogo ya abierto, verificar el código no la repite", async () => {
    const accion = vi.fn(() => Promise.reject(pideCodigo()));
    await montarAccion(accion);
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
    let fallar: (e: unknown) => void = () => undefined;
    await montarAccion(() => new Promise((_, rechazar) => (fallar = rechazar)));
    await userEvent.setup().click(screen.getByRole("button", { name: "accion" }));
    await act(async () => {
      await login("b@n.com", "clave");
      fallar(pideCodigo());
    });

    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "cancelada"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("salir con «entrar» en el aire", () => {
  function Entrar() {
    const { entrar, salir, pasoMfa } = useSesion();
    return (
      <div>
        <p data-testid="paso">{pasoMfa?.paso ?? "ninguno"}</p>
        <button onClick={() => void entrar("t-2").catch(() => undefined)}>entrar</button>
        <button onClick={() => void salir()}>irse</button>
      </div>
    );
  }
  async function montarEntrar(rutas: Parameters<typeof instalarBackend>[0]) {
    const backend = instalarBackend({ ...BASE, ...rutas });
    render(
      <ProveedorSesion>
        <Sonda />
        <Entrar />
      </ProveedorSesion>,
    );
    await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("activa"));
    return backend;
  }
  async function entrarYSalir(backend: ReturnType<typeof instalarBackend>, clave: string, veces: number) {
    const usuario = userEvent.setup();
    await usuario.click(screen.getByRole("button", { name: "entrar" }));
    await waitFor(() => expect(backend.cuantas(clave)).toBe(veces));
    await usuario.click(screen.getByRole("button", { name: "irse" }));
    await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("anonima"));
  }

  it("no fija el negocio si la entrada contesta tarde", async () => {
    const lenta = retenida();
    const backend = await montarEntrar({
      "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1" })],
      "POST /auth/negocios/t-2/entrar": lenta.manejador,
    });
    await entrarYSalir(backend, "POST /auth/negocios/t-2/entrar", 1);
    await lenta.responder({ cuerpo: { tenant_id: "t-2" } });

    expect(negocioActivo()).toBeNull();
    expect(screen.getByTestId("estado")).toHaveTextContent("anonima");
  });

  it("no deja un paso de segundo factor si lo que faltaba saber contesta tarde", async () => {
    const lenta = retenida();
    let cargas = 0;
    const backend = await montarEntrar({
      "GET /auth/sesion": () => (++cargas === 1 ? sesionDe({ is_owner: false, aal: "aal1" }) : lenta.manejador()),
      "POST /auth/negocios/t-2/entrar": [{ status: 403, cuerpo: { detail: { codigo: "mfa_requerida" } } }],
    });
    await entrarYSalir(backend, "GET /auth/sesion", 2);
    await lenta.responder(sesionDe({ is_owner: false, aal: "aal1" }));

    expect(screen.getByTestId("paso")).toHaveTextContent("ninguno");
  });
});

describe("mientras se ingresa o se sale, ningún 401 renueva", () => {
  it.each([
    ["POST /auth/logout", () => cerrarSesion()],
    ["POST /auth/login", () => login("b@n.com", "clave")],
  ])("con %s en el aire", async (clave, cambiar) => {
    const lenta = retenida();
    const backend = instalarBackend({ ...BASE, [clave]: lenta.manejador, "GET /turnos": [SIN_SESION] });
    // Cómo termine no importa acá: se atiende desde el principio para que no quede un rechazo suelto.
    const cambio = cambiar().then(
      () => undefined,
      () => undefined,
    );
    await waitFor(() => expect(backend.cuantas(clave)).toBe(1));
    await expect(solicitar("/turnos")).rejects.toMatchObject({ estado: 401 });
    expect(backend.cuantas("POST /auth/refrescar")).toBe(0);
    await lenta.responder(clave === "POST /auth/logout" ? { status: 204 } : { cuerpo: {} });
    await cambio;
  });
});

describe("el refresco pedido a propósito", () => {
  it("se espera antes de ingresar", async () => {
    const refresco = retenida();
    const backend = instalarBackend({ ...BASE, "POST /auth/refrescar": refresco.manejador });
    const renovando = refrescarSesion();
    const ingreso = login("b@n.com", "clave");
    await Promise.resolve();
    expect(backend.cuantas("POST /auth/login")).toBe(0);
    await refresco.responder({});
    await Promise.all([renovando, ingreso]);
  });
});

describe("otra persona ingresó en otra pestaña", () => {
  const de = (userId: string) => ({
    cuerpo: { user_id: userId, tenant_id: "t-1", is_owner: false, aal: "aal1" },
  });

  async function conSesionDeA(rutas: Parameters<typeof instalarBackend>[0]) {
    const backend = instalarBackend({ ...BASE, "POST /auth/refrescar": [{}], ...rutas });
    await obtenerSesion();
    return backend;
  }

  it("lo pendiente no se reenvía con su sesión y la pestaña se entera", async () => {
    const backend = await conSesionDeA({ "GET /auth/sesion": [de("u-1"), de("u-2")], "POST /turnos": [SIN_SESION, {}] });
    const cambio = vi.fn();
    registrarAlCambiarDePersona(cambio);

    await expect(solicitar("/turnos", { metodo: "POST", cuerpo: {} })).rejects.toMatchObject({ estado: 401 });
    expect(backend.cuantas("POST /turnos")).toBe(1);
    expect(cambio).toHaveBeenCalledTimes(1);
  });

  it("si es la misma persona, se reenvía", async () => {
    const backend = await conSesionDeA({ "GET /auth/sesion": [de("u-1")], "POST /turnos": [SIN_SESION, {}] });
    await solicitar("/turnos", { metodo: "POST", cuerpo: {} });
    expect(backend.cuantas("POST /turnos")).toBe(2);
  });

  it("tampoco si lo que renovó fue el refresco pedido a propósito", async () => {
    const refresco = retenida();
    const lenta = retenida();
    const backend = await conSesionDeA({
      "GET /auth/sesion": [de("u-1"), de("u-2")],
      "GET /turnos": lenta.manejador,
      "POST /auth/refrescar": refresco.manejador,
    });
    const pedido = solicitar("/turnos").catch((e: unknown) => e);
    const renovando = refrescarSesion();
    await lenta.responder(SIN_SESION);
    await refresco.responder({});

    expect(await pedido).toMatchObject({ estado: 401 });
    await renovando;
    expect(backend.cuantas("GET /turnos")).toBe(1);
  });

  it("lo pedido con el refresco en el aire espera a saber de quién es la sesión", async () => {
    const refresco = retenida();
    const backend = await conSesionDeA({
      "GET /auth/sesion": [de("u-1"), de("u-2")],
      "GET /turnos": [{}],
      "POST /auth/refrescar": refresco.manejador,
    });
    const renovando = refrescarSesion();
    const pedido = solicitar("/turnos").catch((e: unknown) => e);
    expect(backend.cuantas("GET /turnos")).toBe(0);
    await refresco.responder({});

    expect(await pedido).toMatchObject({ codigo: "sesion_cambiada" });
    await renovando;
    expect(backend.cuantas("GET /turnos")).toBe(0);
  });

  it("la pantalla pasa a la sesión nueva sin el negocio ni la invitación de la anterior", async () => {
    recordarInvitacion(ID);
    const backend = instalarBackend({
      ...BASE,
      "POST /auth/refrescar": [{}],
      "GET /auth/sesion": [de("u-1"), de("u-2")],
      "GET /turnos": [SIN_SESION],
    });
    await montar("activa");
    await act(async () => {
      await solicitar("/turnos").catch(() => undefined);
    });

    await waitFor(() => expect(backend.cuantas("GET /auth/sesion")).toBe(3));
    await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("activa"));
    expect(invitacionPendiente()).toBeNull();
  });
});

describe("la persona activa se suelta al terminar la sesión", () => {
  const de = (userId: string) => ({ cuerpo: { user_id: userId, tenant_id: "t-1", is_owner: false, aal: "aal1" } });

  it("al salir", async () => {
    instalarBackend({ ...BASE, "GET /auth/sesion": [de("u-1")] });
    await montar("activa");
    expect(personaActiva()).toBe("u-1|t-1");
    await userEvent.setup().click(screen.getByRole("button", { name: "salir" }));
    await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("anonima"));
    expect(personaActiva()).toBeNull();
  });

  it("al vencer", async () => {
    instalarBackend({ ...BASE, "GET /auth/sesion": [de("u-1")] });
    await montar("activa");
    await vencer();
    expect(personaActiva()).toBeNull();
  });

  it("al cambiar de persona, antes de saber quién es la nueva", async () => {
    let cargas = 0;
    instalarBackend({
      ...BASE,
      "POST /auth/refrescar": [{}],
      // La carga de la sesión nueva queda en el aire: en ese rato no hay nadie anotado.
      "GET /auth/sesion": () =>
        ++cargas === 1 ? de("u-1") : cargas === 2 ? de("u-2") : new Promise<never>(() => undefined),
      "GET /turnos": [SIN_SESION],
    });
    await montar("activa");
    await act(async () => {
      await solicitar("/turnos").catch(() => undefined);
    });
    expect(screen.getByTestId("estado")).toHaveTextContent("cargando");
    expect(personaActiva()).toBeNull();
  });
});

describe("otra persona ingresó en otra pestaña con el diálogo de código abierto", () => {
  it("el diálogo se cierra y la acción se cancela sin repetirse", async () => {
    let cargas = 0;
    const de = (userId: string) => ({
      cuerpo: { user_id: userId, tenant_id: "t-1", is_owner: false, aal: "aal2", factor_mfa_id: "factor-1" },
    });
    instalarBackend({
      ...BASE,
      "POST /auth/refrescar": [{}],
      "GET /auth/sesion": () =>
        ++cargas === 1 ? de("u-1") : cargas === 2 ? de("u-2") : new Promise<never>(() => undefined),
      "GET /turnos": [SIN_SESION],
    });
    const accion = vi.fn(() => Promise.reject(new ErrorApi(403, "reautenticacion_requerida", "Hace falta un código")));
    const resultado = vi.fn();
    function Accion() {
      const reautenticar = useReautenticar();
      return <button onClick={() => void reautenticar(accion).catch(resultado)}>accion</button>;
    }
    render(
      <ProveedorSesion>
        <ProveedorReautenticacion>
          <Sonda />
          <Accion />
        </ProveedorReautenticacion>
      </ProveedorSesion>,
    );
    await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("activa"));
    await userEvent.setup().click(screen.getByRole("button", { name: "accion" }));
    await screen.findByRole("dialog");
    await act(async () => {
      await solicitar("/turnos").catch(() => undefined);
    });

    await waitFor(() => expect(resultado).toHaveBeenCalledWith(expect.any(AccionCancelada)));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(accion).toHaveBeenCalledTimes(1);
  });
});

describe("tras renovar, no se puede averiguar de quién es la sesión", () => {
  const json = (status: number, cuerpo: unknown) => new Response(JSON.stringify(cuerpo), { status });
  const de = (userId: string) => json(200, { user_id: userId, tenant_id: "t-1", is_owner: false, aal: "aal1" });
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
  function backend(falla: () => Response, quien: string) {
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
      const api = backend(falla, "u-2");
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
      const api = backend(falla, "u-1");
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
      const api = backend(falla, "u-2");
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
  const de = (userId: string) => R(200, { user_id: userId, tenant_id: "t-1", is_owner: false, aal: "aal1" });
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

  it("el refresco a propósito viejo tampoco suelta al de la sesión nueva", async () => {
    const p = await pestana();
    const viejo = suelta();
    const nuevo = suelta();
    p.s.refresco = viejo.manejador;
    const primero = refrescarSesion().catch((e: unknown) => e);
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

  it("el refresco a propósito espera al que ya está en el aire", async () => {
    const p = await pestana();
    const refresco = suelta();
    p.s.refresco = refresco.manejador;
    const primero = guardar().catch((e: unknown) => e);
    await waitFor(() => expect(p.cuantas("POST /auth/refrescar")).toBe(1));
    const aProposito = refrescarSesion().catch((e: unknown) => e);
    await new Promise((ok) => setTimeout(ok, 0));
    expect(p.cuantas("POST /auth/refrescar")).toBe(1);
    refresco.responder(R(200));
    await Promise.all([primero, aProposito]);
  });

  it.each([
    ["bien", () => R(200)],
    ["mal", () => R(503)],
  ])("el refresco a propósito de una sesión anterior que termina %s no marca nada", async (_n, respuesta) => {
    const p = await pestana();
    const refresco = suelta();
    p.s.refresco = refresco.manejador;
    const viejo = refrescarSesion().catch((e: unknown) => e);
    cambiarDeSesion();
    await obtenerSesion();
    refresco.responder(respuesta());
    await viejo;
    p.s.vencido = false;
    await guardar();
    expect(p.cuantas("GET /auth/sesion")).toBe(2);
  });

  it("el refresco a propósito no termina antes de saber de quién es la sesión", async () => {
    const p = await pestana();
    const sesion = suelta();
    p.s.sesion = sesion.manejador;
    let termino = false;
    const aProposito = refrescarSesion().then(() => (termino = true));
    await waitFor(() => expect(p.cuantas("GET /auth/sesion")).toBe(2));
    await new Promise((ok) => setTimeout(ok, 0));
    expect(termino).toBe(false);
    sesion.responder(de("u-1"));
    await aProposito;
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

  it.each([
    ["la red caída", caida],
    ["un 503", () => R(503)],
    ["un cuerpo ilegible", () => new Response("<html>", { status: 200 })],
  ])("el refresco a propósito que falla por %s deja la comprobación pendiente", async (_n, falla) => {
    const p = await pestana();
    p.s.refresco = falla;
    p.s.sesion = () => de("u-2");
    await expect(refrescarSesion()).rejects.toBeTruthy();
    await expect(guardar()).rejects.toMatchObject({ codigo: "sesion_cambiada" });
    expect(p.cuantas("POST /turnos")).toBe(0);
    expect(p.cambio).toHaveBeenCalledTimes(1);
  });

  it("el refresco a propósito rechazado no cambió las cookies: no hay nada que comprobar", async () => {
    const p = await pestana();
    p.s.refresco = () => R(401);
    await expect(refrescarSesion()).rejects.toBeInstanceOf(ErrorApi);
    p.s.vencido = false;
    await guardar();
    expect(p.cuantas("GET /auth/sesion")).toBe(1);
  });

  it("su 429 llega también a quien lo estaba esperando", async () => {
    const p = await pestana();
    const refresco = suelta();
    p.s.refresco = refresco.manejador;
    const pedido = guardar().catch((e: unknown) => e);
    const lento = renovandoEnComun(() => solicitar("/auth/refrescar", { metodo: "POST" })).catch((e: unknown) => e);
    refresco.responder(R(429));
    expect(await lento).toMatchObject({ estado: 429 });
    expect(await pedido).toMatchObject({ estado: 429 });
    expect(p.perdida).not.toHaveBeenCalled();
    expect(p.cuantas("POST /auth/refrescar")).toBe(1);
  });

  it("con un ingreso en curso no se pide", async () => {
    const p = await pestana();
    const ingreso = cambiandoDeSesion(() => new Promise((ok) => setTimeout(ok, 20)));
    await expect(refrescarSesion()).rejects.toMatchObject({ codigo: "sesion_cambiada" });
    expect(p.cuantas("POST /auth/refrescar")).toBe(0);
    await ingreso;
  });
});

describe("lo que dispara un pedido automático", () => {
  it("el refresco y la comprobación de la persona tampoco cuentan como uso", async () => {
    const de = { cuerpo: { user_id: "u-1", tenant_id: "t-1", is_owner: false, aal: "aal1" } };
    const backend = instalarBackend({
      ...BASE,
      // La comprobación falla, queda pendiente y al repetirse encuentra el acceso vencido: pasa por los dos refrescos.
      "GET /auth/sesion": [de, { status: 503 }, SIN_SESION, de],
      "POST /auth/refrescar": [{}],
      "GET /hoy": [SIN_SESION, {}],
    });
    await obtenerSesion();
    const desde = backend.llamadas.length;
    const solo = () => solicitar("/hoy", { cabeceras: { "X-Pedido-Automatico": "1" } });

    await expect(solo()).rejects.toMatchObject({ estado: 503 });
    await solo();

    const siguientes = backend.llamadas.slice(desde);
    expect(siguientes.map((l) => l.clave)).toEqual([
      "GET /hoy",
      "POST /auth/refrescar",
      "GET /auth/sesion",
      "GET /auth/sesion",
      "POST /auth/refrescar",
      "GET /auth/sesion",
      "GET /hoy",
    ]);
    expect(siguientes.filter((l) => !l.cabeceras.has("X-Pedido-Automatico")).map((l) => l.clave)).toEqual([]);
  });
});

describe("la invitación de una cuenta ingresada que todavía no tiene negocio", () => {
  const SIN_NEGOCIO = { status: 403, cuerpo: { detail: { codigo: "negocio_no_disponible" } } };
  const CUENTA = { cuerpo: { user_id: "u-9" } };

  it.each([
    ["401", SIN_SESION],
    ["negocio_no_disponible", SIN_NEGOCIO],
  ])("vence con la página abierta (la sesión contesta %s) y se olvida", async (_n, rechazo) => {
    recordarInvitacion(ID);
    let vencida = false;
    instalarBackend({
      ...BASE,
      "GET /auth/sesion": [rechazo],
      "GET /auth/cuenta": () => (vencida ? SIN_SESION : CUENTA),
      "POST /auth/refrescar": () => (vencida ? SIN_SESION : { cuerpo: {} }),
    });
    await montar(rechazo === SIN_SESION ? "anonima" : "sin_acceso");
    expect(invitacionPendiente()).toBe(ID);
    vencida = true;
    await vencer();
    expect(invitacionPendiente()).toBeNull();
  });

  it.each([
    ["falta el segundo factor", [{ status: 403, cuerpo: { detail: { codigo: "mfa_requerida" } } }]],
    [
      "falla la segunda lectura de la sesión",
      [
        { cuerpo: { user_id: "u-9", tenant_id: "", aal: "aal1", permisos: [] } },
        { status: 403, cuerpo: { detail: { codigo: "mfa_requerida" } } },
      ],
    ],
  ])("con sesión pero sin panel porque %s: al vencer se olvida", async (_n, sesion) => {
    recordarInvitacion(ID);
    instalarBackend({ ...BASE, "GET /auth/sesion": sesion });
    await montar("anonima");
    await vencer();
    expect(invitacionPendiente()).toBeNull();
  });

  it("con sesión pero sin poder leer los negocios: al vencer se olvida", async () => {
    recordarInvitacion(ID);
    instalarBackend({
      ...BASE,
      "GET /auth/sesion": [{ cuerpo: { user_id: "u-9", tenant_id: "", aal: "aal1", permisos: [] } }],
      "GET /auth/negocios": [{ status: 429, cuerpo: { detail: { codigo: "demasiados_pedidos" } } }],
    });
    await montar("limitada");
    await vencer();
    expect(invitacionPendiente()).toBeNull();
  });

  it("vence y después se recarga la página: se olvida", async () => {
    recordarInvitacion(ID);
    let vencida = false;
    instalarBackend({
      ...BASE,
      "GET /auth/sesion": [SIN_SESION],
      "GET /auth/cuenta": () => (vencida ? SIN_SESION : CUENTA),
      "POST /auth/refrescar": () => (vencida ? SIN_SESION : { cuerpo: {} }),
    });
    const vista = await montar("anonima");
    vista.unmount();
    reiniciarEstadoDeRefresh();
    vencida = true;
    await montar("anonima");
    expect(invitacionPendiente()).toBeNull();
  });

  it("quien todavía no ingresó la conserva, también al recargar", async () => {
    recordarInvitacion(ID);
    const backend = instalarBackend({ ...BASE, "GET /auth/sesion": [SIN_SESION], "GET /auth/cuenta": [SIN_SESION] });
    const vista = await montar("anonima");
    // Otra consulta ya sin refresco de por medio (como la de la pantalla de ingreso): tampoco la marca.
    const preguntas = backend.cuantas("GET /auth/cuenta");
    await userEvent.setup().click(screen.getByRole("button", { name: "recargar" }));
    await waitFor(() => expect(backend.cuantas("GET /auth/cuenta")).toBeGreaterThan(preguntas));
    await act(async () => {});
    vista.unmount();
    reiniciarEstadoDeRefresh();
    await montar("anonima");
    expect(invitacionPendiente()).toBe(ID);
  });
});

describe("la sesión se vuelve a pedir y es de otra persona, sin ningún 401", () => {
  it("no queda la invitación de la anterior", async () => {
    let quien = "u-1";
    instalarBackend({
      ...BASE,
      "GET /auth/sesion": () => ({
        cuerpo: { user_id: quien, tenant_id: NEGOCIO.id, is_owner: false, aal: "aal1", permisos: [] },
      }),
    });
    await montar("activa");
    recordarInvitacion(ID);
    const cambio = contarSesiones();
    quien = "u-2";
    await userEvent.setup().click(screen.getByRole("button", { name: "recargar" }));
    await waitFor(() => expect(invitacionPendiente()).toBeNull());
    expect(contarSesiones()).toBeGreaterThan(cambio);
    await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("activa"));
  });
});

describe("ingresar encima de una sesión abierta, sin salir", () => {
  const INVITADA = "dddddddd-0000-4000-8000-000000000004";

  async function ingresarEncima(quien: string) {
    let actual = "u-1";
    instalarBackend({
      ...BASE,
      "GET /auth/sesion": () => ({
        cuerpo: { user_id: actual, tenant_id: NEGOCIO.id, is_owner: false, aal: "aal1", permisos: [] },
      }),
    });
    await montar("activa");
    // Anotada con la sesión abierta: es de quien la tiene.
    recordarInvitacion(ID);
    atarInvitacionASesion();
    actual = quien;
    await act(async () => {
      await login("b@n.com", "clave");
    });
    await userEvent.setup().click(screen.getByRole("button", { name: "recargar" }));
    await act(async () => {});
  }

  it("otra persona: no queda la invitación de la anterior", async () => {
    await ingresarEncima("u-2");
    await waitFor(() => expect(invitacionPendiente()).toBeNull());
  });

  it("la misma persona: se conserva", async () => {
    await ingresarEncima("u-1");
    expect(invitacionPendiente()).toBe(ID);
  });

  it("después de salir, la de quien ingresa ya no es de la anterior", async () => {
    let actual = "u-1";
    instalarBackend({
      ...BASE,
      "GET /auth/sesion": () => ({
        cuerpo: { user_id: actual, tenant_id: NEGOCIO.id, is_owner: false, aal: "aal1", permisos: [] },
      }),
    });
    await montar("activa");
    await userEvent.setup().click(screen.getByRole("button", { name: "salir" }));
    await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("anonima"));
    recordarInvitacion(INVITADA);
    actual = "u-2";
    await login("b@n.com", "clave");
    await userEvent.setup().click(screen.getByRole("button", { name: "recargar" }));
    await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("activa"));
    expect(invitacionPendiente()).toBe(INVITADA);
  });

  it("la sesión que se lee y vence antes de aplicarse también olvida la invitación", async () => {
    recordarInvitacion(ID);
    instalarBackend({
      ...BASE,
      "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1" })],
      "GET /auth/negocios": [SIN_SESION],
    });
    await montar("anonima");
    expect(invitacionPendiente()).toBeNull();
  });

  it.each([
    ["la que ya pasó por una sesión no viaja", true, undefined],
    ["la de quien todavía no había ingresado viaja como siempre", false, ID],
  ])("en el pedido de ingreso, %s", async (_n, conSesion, esperada) => {
    const leida = { cuerpo: { user_id: "u-1", tenant_id: NEGOCIO.id, is_owner: false, aal: "aal1", permisos: [] } };
    const backend = instalarBackend({ ...BASE, "GET /auth/sesion": [conSesion ? leida : SIN_SESION] });
    render(
      <MemoryRouter>
        <ProveedorSesion>
          <Login />
        </ProveedorSesion>
      </MemoryRouter>,
    );
    // Con la sesión abierta ya leída (si no hubiera ninguna, la marcada se olvida sola al cargar).
    await waitFor(() => expect(backend.cuantas(conSesion ? "GET /auth/negocios" : "GET /auth/sesion")).toBeGreaterThan(0));
    await act(async () => {});
    recordarInvitacion(ID);
    if (conSesion) atarInvitacionASesion();
    const usuario = userEvent.setup();
    await usuario.type(screen.getByLabelText("Email"), "b@n.com");
    await usuario.type(screen.getByLabelText("Contraseña"), "clave");
    await usuario.click(screen.getByRole("button", { name: "Ingresar" }));
    await waitFor(() => expect(backend.cuantas("POST /auth/login")).toBe(1));
    const cuerpo = backend.llamadas.find((l) => l.clave === "POST /auth/login")?.cuerpo as { tenant_user_id?: string };
    expect(cuerpo.tenant_user_id).toBe(esperada);
  });
});
