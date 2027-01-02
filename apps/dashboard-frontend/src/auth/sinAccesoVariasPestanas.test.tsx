/**
 * Con la pantalla «Sin acceso» a la vista, otra pestaña ingresa o sale: se vuelve a leer la sesión y su «Cerrar
 * sesión» no puede cerrar la de otra persona.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { entregar, instalarCanal, vaciarCanal } from "../test/canalFalso";
import { instalarBackend, retenida, SIN_SESION, type ManejadorFalso, type RespuestaFalsa } from "../test/falsoBackend";
import { invitacionPendiente, recordarInvitacion } from "./invitacionPendiente";
import { ProveedorReautenticacion } from "./Reautenticacion";
import { ProveedorSesion } from "./SesionContext";

instalarCanal();

const MFA: RespuestaFalsa = { status: 403, cuerpo: { detail: { codigo: "mfa_requerida" } } };
const BAJA: RespuestaFalsa = { status: 403, cuerpo: { detail: { codigo: "negocio_no_disponible" } } };
const FALLA: RespuestaFalsa = { status: 500, cuerpo: { detail: { codigo: "error_interno" } } };
const NEGOCIOS_DE_BERTA = [
  { id: "t-1", nombre: "Peluquería", is_owner: false },
  { id: "t-2", nombre: "Estética", is_owner: false },
];

/** Los caminos que terminan en «Sin acceso», según lo que el servidor contesta a la cuenta de ana. */
const CAMINOS = [
  ["sin ningún negocio", { bajaDeNegocio: false, cuentaFalla: false }],
  ["con el negocio dado de baja", { bajaDeNegocio: true, cuentaFalla: false }],
  ["con el negocio dado de baja y sin poder saber qué cuenta es", { bajaDeNegocio: true, cuentaFalla: true }],
] as const;
type Camino = (typeof CAMINOS)[number][1];

/** De quién son las cookies del navegador, y si le falta el segundo factor. */
let quien: string | null;
let faltaMfa: boolean;

beforeEach(() => {
  quien = "ana";
  faltaMfa = false;
  vaciarCanal();
  window.localStorage.clear();
  window.sessionStorage.clear();
});
afterEach(() => {
  vi.unstubAllGlobals();
  mostrar("visible");
});

function mostrar(estado: DocumentVisibilityState) {
  Object.defineProperty(document, "visibilityState", { value: estado, configurable: true });
  document.dispatchEvent(new Event("visibilitychange"));
}

const AVISOS: [string, () => Promise<unknown>][] = [
  ["el canal", () => act(async () => entregar())],
  ["el almacenamiento", () => act(async () => void window.dispatchEvent(new StorageEvent("storage", { key: "marca-de-sesion" })))],
  ["la vuelta a la pestaña", () => act(async () => (mostrar("hidden"), mostrar("visible")))],
];

function servidor(
  { bajaDeNegocio, cuentaFalla }: Camino,
  segundoFactorPendiente = false,
  otras: Record<string, ManejadorFalso> = {},
) {
  const conCuenta = (r: () => RespuestaFalsa) => () => (quien === null ? SIN_SESION : r());
  return instalarBackend({
    "GET /auth/sesion": conCuenta(() => {
      if (faltaMfa) return MFA;
      if (quien === "ana" && bajaDeNegocio) return BAJA;
      return { cuerpo: { user_id: quien, tenant_id: "", is_owner: false, aal: "aal1", permisos: [] } };
    }),
    "GET /auth/cuenta": conCuenta(() => (quien === "ana" && cuentaFalla ? FALLA : { cuerpo: { user_id: quien } })),
    "GET /auth/negocios": conCuenta(() => ({ cuerpo: { negocios: quien === "ana" ? [] : NEGOCIOS_DE_BERTA } })),
    "GET /auth/invitaciones": conCuenta(() => (faltaMfa ? MFA : { cuerpo: { invitaciones: [] } })),
    "POST /auth/refrescar": conCuenta(() => ({ status: 204 })),
    "POST /auth/login": () => {
      quien = "berta";
      faltaMfa = segundoFactorPendiente;
      return { cuerpo: { siguiente_paso: "listo" } };
    },
    "POST /auth/logout": () => {
      quien = null;
      return { status: 204 };
    },
    ...otras,
  });
}

/** El panel entero, entrando en `/`. */
function montarPanel() {
  render(
    <MemoryRouter initialEntries={["/"]}>
      <ProveedorSesion>
        <ProveedorReautenticacion>
          <App />
        </ProveedorReautenticacion>
      </ProveedorSesion>
    </MemoryRouter>,
  );
}

/** Otra copia de los módulos, con las mismas cookies. */
async function otraPestana() {
  vi.resetModules();
  const auth = await import("../api/auth");
  return {
    ingresa: () => act(async () => void (await auth.login("berta@n.com", "clave"))),
    sale: () => act(() => auth.cerrarSesion()),
  };
}

/** El panel entero, en «Sin acceso». Devuelve la otra pestaña. */
async function sinAcceso() {
  montarPanel();
  await screen.findByRole("heading", { name: "Sin acceso" });
  await screen.findByText(/no tiene acceso a ningún negocio/);
  return otraPestana();
}

const yaNoEstaSinAcceso = () =>
  waitFor(() => expect(screen.queryByRole("heading", { name: "Sin acceso" })).not.toBeInTheDocument());

describe.each(CAMINOS)("en «Sin acceso» %s", (_camino, camino) => {
  describe.each(AVISOS)("el aviso llega por %s", (_via, avisar) => {
    it("si ingresa otra cuenta, pasa a su sesión sin cerrársela", async () => {
      const api = servidor(camino);
      const otra = await sinAcceso();
      await otra.ingresa();
      await avisar();

      expect(await screen.findByRole("button", { name: /Estética/ })).toBeInTheDocument();
      expect(screen.queryByRole("heading", { name: "Sin acceso" })).not.toBeInTheDocument();
      expect(api.cuantas("POST /auth/logout")).toBe(0);
      expect(quien).toBe("berta");
    });

    it("si a la otra cuenta le falta el segundo factor, no queda el botón que le cerraría la sesión", async () => {
      const api = servidor(camino, true);
      const otra = await sinAcceso();
      await otra.ingresa();
      await avisar();

      await yaNoEstaSinAcceso();
      expect(await screen.findByRole("button", { name: "Ingresar" })).toBeInTheDocument();
      expect(api.cuantas("POST /auth/logout")).toBe(0);
      expect(quien).toBe("berta");
    });

    it("si sale, vuelve al ingreso", async () => {
      servidor(camino);
      const otra = await sinAcceso();
      await otra.sale();
      await avisar();

      expect(await screen.findByRole("button", { name: "Ingresar" })).toBeInTheDocument();
      expect(screen.queryByRole("heading", { name: "Sin acceso" })).not.toBeInTheDocument();
    });
  });

  const ID = "11111111-2222-3333-4444-555555555555";

  it("la invitación que se anotó para quien ingresa en la otra pestaña se conserva", async () => {
    servidor(camino);
    const otra = await sinAcceso();
    recordarInvitacion(ID);
    await otra.ingresa();
    await act(async () => entregar());

    await screen.findByRole("button", { name: /Estética/ });
    expect(invitacionPendiente()).toBe(ID);
  });
});

/**
 * Lecturas de la carga que quedan en el aire mientras otra pestaña ingresa o sale: el pedido que se retiene, cómo llega
 * hasta él la carga de ana y lo que le contesta el servidor a ella.
 */
const EN_EL_AIRE: [string, string, Record<string, RespuestaFalsa>, RespuestaFalsa][] = [
  ["qué cuenta es, con el negocio dado de baja", "GET /auth/cuenta", { "GET /auth/sesion": BAJA }, { cuerpo: { user_id: "ana" } }],
  ["qué cuenta es, y esa lectura falla", "GET /auth/cuenta", { "GET /auth/sesion": BAJA }, FALLA],
  ["las invitaciones, y esa lectura falla", "GET /auth/invitaciones", { "GET /auth/sesion": MFA }, FALLA],
  ["los negocios", "GET /auth/negocios", {}, { cuerpo: { negocios: [] } }],
];

describe.each(EN_EL_AIRE)("mientras la carga espera %s", (_nombre, retenidaClave, deAna, respuesta) => {
  /** Carga la pestaña de ana hasta el pedido retenido. */
  async function cargando() {
    const lenta = retenida();
    let pedidos = 0;
    const normales: Record<string, RespuestaFalsa> = {
      "GET /auth/sesion": { cuerpo: { user_id: "ana", tenant_id: "", is_owner: false, aal: "aal1", permisos: [] } },
      "GET /auth/cuenta": { cuerpo: { user_id: "ana" } },
      "GET /auth/invitaciones": { cuerpo: { invitaciones: [] } },
      "GET /auth/negocios": { cuerpo: { negocios: [] } },
      ...deAna,
    };
    const deQuienEste = (clave: string): RespuestaFalsa => {
      if (quien === "ana") return normales[clave] ?? {};
      if (quien === null) return SIN_SESION;
      if (clave === "GET /auth/sesion")
        return { cuerpo: { user_id: quien, tenant_id: "", is_owner: false, aal: "aal1", permisos: [] } };
      if (clave === "GET /auth/cuenta") return { cuerpo: { user_id: quien } };
      if (clave === "GET /auth/negocios") return { cuerpo: { negocios: NEGOCIOS_DE_BERTA } };
      return { cuerpo: { invitaciones: [] } };
    };
    const rutas = Object.fromEntries(
      Object.keys(normales).map((clave): [string, ManejadorFalso] => [
        clave,
        () => (clave === retenidaClave && ++pedidos === 1 ? lenta.manejador() : deQuienEste(clave)),
      ]),
    );
    const api = servidor({ bajaDeNegocio: false, cuentaFalla: false }, false, rutas);
    montarPanel();
    await waitFor(() => expect(api.cuantas(retenidaClave)).toBe(1));
    return { api, responder: () => lenta.responder(respuesta) };
  }

  describe.each(AVISOS)("el aviso llega por %s", (_via, avisar) => {
    it("si ingresa otra cuenta, se ve su sesión y no «Sin acceso»", async () => {
      const { api, responder } = await cargando();
      await (await otraPestana()).ingresa();
      await avisar();
      await responder();

      expect(await screen.findByRole("button", { name: /Estética/ })).toBeInTheDocument();
      expect(screen.queryByRole("heading", { name: "Sin acceso" })).not.toBeInTheDocument();
      expect(api.cuantas("POST /auth/logout")).toBe(0);
    });

    it("si sale, se ve el ingreso", async () => {
      const { responder } = await cargando();
      await (await otraPestana()).sale();
      await avisar();
      await responder();

      expect(await screen.findByRole("button", { name: "Ingresar" })).toBeInTheDocument();
      expect(screen.queryByRole("heading", { name: "Sin acceso" })).not.toBeInTheDocument();
    });
  });

  it("la invitación que se anotó para quien ingresa en la otra pestaña se conserva", async () => {
    const ID = "11111111-2222-3333-4444-555555555555";
    const { responder } = await cargando();
    recordarInvitacion(ID);
    await (await otraPestana()).ingresa();
    await act(async () => entregar());
    await responder();

    await screen.findByRole("button", { name: /Estética/ });
    expect(invitacionPendiente()).toBe(ID);
  });

  it("sin avisos no se vuelve a leer", async () => {
    const { api, responder } = await cargando();
    await responder();
    await act(async () => {});

    expect(api.cuantas("GET /auth/sesion")).toBe(1);
  });
});
