/** Con el segundo factor a medias, otra pestaña ingresa o sale: el paso se abandona solo, con el QR y la clave. */
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { enrolarMfa, login } from "../api/auth";
import { entregar, instalarCanal, vaciarCanal } from "../test/canalFalso";
import { instalarBackend, retenida, SIN_SESION, type ManejadorFalso, type RespuestaFalsa } from "../test/falsoBackend";
import { ProveedorReautenticacion } from "./Reautenticacion";
import { ProveedorSesion, useSesion } from "./SesionContext";

instalarCanal();

const CLAVE_TOTP = "CLAVE-DE-ANA";
const ALTA: RespuestaFalsa = { cuerpo: { factor_id: "factor-1", qr_code: "data:image/svg+xml;utf8,qr", secret: CLAVE_TOTP, uri: "" } };
const MFA: RespuestaFalsa = { status: 403, cuerpo: { detail: { codigo: "mfa_requerida" } } };
const NEGOCIOS = [
  { id: "t-1", nombre: "Peluquería", is_owner: false },
  { id: "t-2", nombre: "Estética", is_owner: true },
];

beforeEach(() => {
  vaciarCanal();
  window.localStorage.clear();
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

/** La otra pestaña: otra copia de los módulos, con las mismas cookies. */
async function otraPestana() {
  vi.resetModules();
  const auth = await import("../api/auth");
  return {
    ingresa: () => act(async () => void (await auth.login("berta@n.com", "clave"))),
    sale: () => act(() => auth.cerrarSesion()),
  };
}
const CAMBIOS: [string, (otra: Awaited<ReturnType<typeof otraPestana>>) => Promise<unknown>][] = [
  ["otra ingresa", (otra) => otra.ingresa()],
  ["otra sale", (otra) => otra.sale()],
];

function servidor(paso: "enrolar_mfa" | "verificar_mfa", rutas: Record<string, ManejadorFalso | RespuestaFalsa[]> = {}) {
  return instalarBackend({
    "GET /auth/sesion": [SIN_SESION],
    "GET /auth/cuenta": [SIN_SESION],
    "POST /auth/refrescar": [SIN_SESION],
    "POST /auth/login": [{ cuerpo: { siguiente_paso: paso, factor_id: "factor-1", expira_en: 3600 } }],
    "POST /auth/logout": [{ status: 204 }],
    "POST /auth/mfa/enrolar": [ALTA],
    ...rutas,
  });
}

/** El panel entero, ingresado hasta la pantalla del segundo factor. */
async function hastaElSegundoFactor() {
  render(
    <MemoryRouter initialEntries={["/login"]}>
      <ProveedorSesion>
        <ProveedorReautenticacion>
          <App />
        </ProveedorReautenticacion>
      </ProveedorSesion>
    </MemoryRouter>,
  );
  const usuario = userEvent.setup();
  await usuario.type(await screen.findByLabelText("Email"), "ana@n.com");
  await usuario.type(screen.getByLabelText("Contraseña"), "clave-de-ana");
  await usuario.click(screen.getByRole("button", { name: "Ingresar" }));
  await screen.findByLabelText("Código de 6 dígitos");
}

const enElIngreso = async () => {
  expect(await screen.findByRole("button", { name: "Ingresar" })).toBeInTheDocument();
  expect(screen.queryByLabelText("Código de 6 dígitos")).not.toBeInTheDocument();
};

describe.each(AVISOS)("el aviso llega por %s con el segundo factor propio a medias", (_via, avisar) => {
  it.each(CAMBIOS)("en el alta, si %s, el QR y la clave desaparecen sin tocar nada", async (_n, cambiar) => {
    servidor("enrolar_mfa");
    await hastaElSegundoFactor();
    expect(await screen.findByText(CLAVE_TOTP)).toBeInTheDocument();

    await cambiar(await otraPestana());
    await avisar();

    await enElIngreso();
    expect(document.body.innerHTML).not.toContain(CLAVE_TOTP);
    expect(screen.queryByRole("img", { name: "Código QR para la app autenticadora" })).not.toBeInTheDocument();
  });

  it.each(CAMBIOS)("al pedir el código, si %s, vuelve al ingreso", async (_n, cambiar) => {
    servidor("verificar_mfa");
    await hastaElSegundoFactor();

    await cambiar(await otraPestana());
    await avisar();

    await enElIngreso();
  });
});

describe("el segundo factor propio", () => {
  it("el ingreso de esta pestaña no lo descarta: ni al volver a verse ni con su propia marca", async () => {
    const api = servidor("enrolar_mfa");
    await hastaElSegundoFactor();
    await screen.findByText(CLAVE_TOTP);
    for (const [, avisar] of AVISOS) await avisar();
    await act(async () => void window.dispatchEvent(new Event("pageshow")));

    expect(screen.getByText(CLAVE_TOTP)).toBeInTheDocument();
    expect(api.cuantas("POST /auth/mfa/enrolar")).toBe(1);
  });

  it("un alta que responde después del aviso no entrega la clave", async () => {
    const lenta = retenida();
    servidor("enrolar_mfa", { "POST /auth/mfa/enrolar": lenta.manejador });
    await login("ana@n.com", "clave");
    const pedido = enrolarMfa().then(
      () => "entregada",
      (e: unknown) => (e as { codigo: string }).codigo,
    );
    await (await otraPestana()).ingresa();
    await lenta.responder(ALTA);

    expect(await pedido).toBe("sesion_cambiada");
  });
});

describe("el segundo factor al entrar a otro negocio (la persona ya está leída)", () => {
  function Sonda() {
    const { estado, pasoMfa, entrar } = useSesion();
    return (
      <div>
        <p data-testid="estado">{estado.estado}</p>
        <p data-testid="paso">{pasoMfa?.paso ?? "ninguno"}</p>
        <button onClick={() => void entrar("t-2")}>entrar</button>
      </div>
    );
  }

  /** `despues` es lo que contesta la sesión una vez que la otra pestaña ingresó. */
  async function conElPasoPendiente(despues: () => RespuestaFalsa) {
    let ingreso = false;
    const sesion = { cuerpo: { user_id: "ana", tenant_id: "t-1", is_owner: false, aal: "aal1", permisos: [] } };
    const api = servidor("enrolar_mfa", {
      "GET /auth/sesion": () => (ingreso ? despues() : sesion),
      "GET /auth/negocios": [{ cuerpo: { negocios: NEGOCIOS } }],
      "POST /auth/negocios/t-2/entrar": [MFA],
      "POST /auth/login": () => ((ingreso = true), { cuerpo: { siguiente_paso: "listo" } }),
    });
    window.sessionStorage.setItem("negocio-activo", "t-1");
    render(
      <ProveedorSesion>
        <Sonda />
      </ProveedorSesion>,
    );
    await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("activa"));
    await userEvent.setup().click(screen.getByRole("button", { name: "entrar" }));
    await waitFor(() => expect(screen.getByTestId("paso")).toHaveTextContent("enrolar"));
    await (await otraPestana()).ingresa();
    await act(async () => entregar());
    return api;
  }

  it("si no se puede confirmar que es la misma persona, suelta el paso", async () => {
    await conElPasoPendiente(() => MFA);

    await waitFor(() => expect(screen.getByTestId("paso")).toHaveTextContent("ninguno"));
  });

  it("si es la misma persona, el paso sigue", async () => {
    const api = await conElPasoPendiente(() => ({
      cuerpo: { user_id: "ana", tenant_id: "t-1", is_owner: false, aal: "aal1", permisos: [] },
    }));
    await waitFor(() => expect(api.cuantas("GET /auth/sesion")).toBeGreaterThan(2));
    await act(async () => {});

    expect(screen.getByTestId("paso")).toHaveTextContent("enrolar");
  });
});

describe("el segundo factor al entrar a otro negocio, en la pantalla real", () => {
  const SESION = { user_id: "ana", tenant_id: "", is_owner: false, aal: "aal1", permisos: [] };

  /** El panel entero: ana elige un negocio que exige el segundo factor y queda en el alta, con el QR y la clave. */
  async function enElAlta(despues: () => RespuestaFalsa) {
    let cambio = false;
    servidor("enrolar_mfa", {
      "GET /auth/sesion": () => (cambio ? despues() : { cuerpo: SESION }),
      "POST /auth/refrescar": () => (cambio ? SIN_SESION : { status: 204 }),
      "GET /auth/negocios": [{ cuerpo: { negocios: NEGOCIOS } }],
      "POST /auth/negocios/t-2/entrar": [MFA],
      "POST /auth/login": () => ((cambio = true), { cuerpo: { siguiente_paso: "listo" } }),
      "POST /auth/logout": () => ((cambio = true), { status: 204 }),
    });
    render(
      <MemoryRouter initialEntries={["/elegir-negocio"]}>
        <ProveedorSesion>
          <ProveedorReautenticacion>
            <App />
          </ProveedorReautenticacion>
        </ProveedorSesion>
      </MemoryRouter>,
    );
    await userEvent.setup().click(await screen.findByRole("button", { name: /Estética/ }));
    expect(await screen.findByText(CLAVE_TOTP)).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Código QR para la app autenticadora" })).toBeInTheDocument();
    expect(screen.getByLabelText("Código de 6 dígitos")).toBeInTheDocument();
  }

  const desaparecen = async () => {
    await waitFor(() => expect(screen.queryByLabelText("Código de 6 dígitos")).not.toBeInTheDocument());
    expect(screen.queryByRole("img", { name: "Código QR para la app autenticadora" })).not.toBeInTheDocument();
    expect(document.body.innerHTML).not.toContain(CLAVE_TOTP);
  };

  const DESPUES: [string, (otra: Awaited<ReturnType<typeof otraPestana>>) => Promise<unknown>, RespuestaFalsa][] = [
    ["otra ingresa", (otra) => otra.ingresa(), { cuerpo: { ...SESION, user_id: "berta" } }],
    ["otra ingresa y le falta su segundo factor", (otra) => otra.ingresa(), MFA],
    ["otra sale", (otra) => otra.sale(), SIN_SESION],
  ];

  describe.each(AVISOS)("el aviso llega por %s", (_via, avisar) => {
    it.each(DESPUES)("si %s, el QR, la clave y el formulario desaparecen", async (_n, cambiar, sesion) => {
      await enElAlta(() => sesion);

      await cambiar(await otraPestana());
      await avisar();

      await desaparecen();
    });
  });
});
